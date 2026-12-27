"use strict";
const $ = (s) => document.querySelector(s);
const SIDOS = ["서울", "경기", "인천", "부산", "대구", "울산", "대전", "세종", "강원", "광주·전남", "전북", "충북", "충남", "경북", "경남", "제주", "전국"];
const KINDS = ["공공임대", "민간임대", "공공분양", "민간분양", "무순위"];
const SHARE = Boolean(window.localApi); // 공유용 사이트: 서버 없이 이 기기에서 계산하고 저장한다(local.js)
const HOME = Object.fromEntries(SIDOS.map((s) => [s, []]));
const saved = JSON.parse(localStorage.getItem("filters2") || "{}");
/** region: { 시·도: [시·군·구…] }. 빈 배열은 그 시·도 전체를 뜻한다. */
const F = { region: saved.region || structuredClone(HOME), kind: new Set(saved.kind || KINDS) };
const save = () => localStorage.setItem("filters2", JSON.stringify({ region: F.region, kind: [...F.kind] }));
let all = [], today = "", to = [], steps = [], useNaver = false, config = null, wasBusy = false;
const opened = new Set();

/** 요소 생성. 수집한 글자는 항상 textContent 로만 넣는다. */
function el(tag, props = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") e.className = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (v !== null && v !== undefined && v !== false) e.setAttribute(k, v === true ? "" : v);
  }
  e.append(...kids.flat(Infinity).filter((x) => x !== null && x !== undefined && x !== false && x !== ""));
  return e;
}
const link = (url, label) => /^https?:\/\//.test(url || "") ?
  el("a", { href: url, target: "_blank", rel: "noopener noreferrer" }, label) : null;

async function api(path, body) {
  if (SHARE) return window.localApi(path, body);
  const r = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
  const j = await r.json();
  if (r.status === 401) showLock();
  if (!r.ok) throw new Error(j.error || "요청에 실패했습니다");
  return j;
}

/* ---------- 표시 형식 ---------- */
function won(m) { // 만원 단위
  if (!m && m !== 0) return null;
  const e = Math.floor(m / 10000), r = Math.round(m % 10000);
  return (e ? `${e}억${r ? " " : ""}` : "") + (r || !e ? `${r.toLocaleString()}만` : "") + "원";
}
const monthly = (m) => m && m < 1000 && m % 1 ? `${Math.round(m * 10) / 10}만원` : won(m); // 월세는 천원 단위까지
function range(list, fmt) {
  const v = list.filter((x) => x);
  if (!v.length) return null;
  const a = Math.min(...v), b = Math.max(...v);
  return a === b ? fmt(a) : `${fmt(a)} ~ ${fmt(b)}`;
}
const md0 = (d) => { const [, m, x] = d.split("-"); return `${+m}/${+x}(${"일월화수목금토"[new Date(d + "T00:00").getDay()]})`; };
/** 반년 넘게 떨어진 날에는 해를 붙인다 */
const md = (d) => (today && Math.abs(daysTo(d)) > 180 ? `${d.slice(0, 4)}년 ` : "") + md0(d);
const pyeong = (m2) => Math.floor(m2 / 3.3058 + 0.01); // 84.9㎡도 흔히 부르는 25평으로
const areaText = (a) => `${Math.floor(a * 10) / 10}㎡`;
const hm = (m) => m < 60 ? `${m}분` : `${Math.floor(m / 60)}시간${m % 60 ? ` ${m % 60}분` : ""}`;
const daysTo = (d) => Math.round((new Date(d) - new Date(today)) / 864e5);

const ratio = (x) => `${x.toLocaleString()}:1`;
const percent = (x) => x < 0.01 ? "0.01% 미만" : `${x.toFixed(x < 1 ? 2 : x < 10 ? 1 : 0)}%`;
function priceText(n) {
  const buy = range(n.units.map((u) => u.price), won);
  if (buy) return (n.price_label === "임대보증금" ? "보증금 " : "") + buy;
  const dep = range(n.units.map((u) => u.deposit), won), rent = range(n.units.map((u) => u.rent), monthly);
  if (dep || rent) return [dep && `보증금 ${dep}`, rent && `월 ${rent}`].filter(Boolean).join(" / ");
  const m = /시세의?\s*([\d~∼\-\s]+%)/.exec(n.terms || "");
  return m ? `시세 ${m[1]} 수준` : null;
}
function placeText(n) {
  if (n.address) return n.address + (n.complexes.length > 1 ? ` 외 ${n.complexes.length - 1}곳` : "");
  if (n.areas.length) return `${n.sido} ${n.areas.slice(0, 5).join(", ")}${n.areas.length > 5 ? " 등" : ""}`;
  if (n.places.length) return `${n.sido} ${n.places.slice(0, 5).join(", ")}${n.places.length > 5 ? " 등" : ""}`;
  return `${n.sido} ${n.city || ""}`.trim() + (n.city || n.sido === "전국" ? "" : " (상세 지역은 원문 확인)");
}
/** 내 순위로 신청하는 날. 접수일이 같은 사람은 묶는다. [{ names, who, start, end }] */
function myDays(n) {
  const out = new Map(), only1 = n.people.filter((p) => p.name === n.mine?.who);
  const extra = (p) => { const r = p.level !== "no" && (n.schedule || []).find((x) => x.who === "특별공급"), sure = p.special?.some((x) => x.fit); return r && p.special && (sure || !p.special.length || p.special.some((x) => x.fit !== false)) ? [{ who: sure ? r.who : "특별공급(해당되면)", start: r.days.map((x) => x[1]).sort()[0], end: r.days.map((x) => x[2]).sort().pop() }] : []; };
  for (const p of only1.length ? only1 : n.people) for (const w of [...extra(p), p.when].filter(Boolean)) {
    const k = [w.who, w.start, w.end].join();
    out.has(k) ? out.get(k).names.push(p.name) : out.set(k, { ...w, names: [p.name] });
  }
  return [...out.values()].sort((a, b) => (a.start < b.start ? -1 : 1));
}
const spanText = (a, b) => (a === b || !b ? md(a) : `${md(a)} ~ ${md(b)}`);
/** 달력에 쓰는 날짜. 접수일은 내 순위의 날짜가 있으면 그것을 쓴다 */
function dateOf(n, k) {
  if (k === "submit") return n.submit?.[1] || null;
  if (k !== "start" && k !== "end") return n[k];
  const w = myDays(n);
  return !w.length ? n[k] : k === "start" ? w[0].start : w.map((x) => x.end).sort().pop();
}
const periodText = (n) => n.start && n.end ? `접수 ${spanText(n.start, n.end)}` : n.start ? `접수 ${md(n.start)}부터` : n.end ? `접수 ${md(n.end)}까지` : `공고 ${n.posted ? md(n.posted) : "-"}`;
/* ---------- 직장까지 이동 ---------- */
const MODE = { car: "자차", transit: "대중교통" };
/** to[i] 는 config.people[i] 의 직장. 직장을 적지 않은 사람은 lat 이 없다. */
const goers = () => to.map((w, i) => ({ ...w, i })).filter((w) => w.lat);
const wayName = (w) => `${w.who} 직장 ${MODE[w.mode]}`;
/** 여러 단지 공고는 그 사람 직장에서 가장 가까운 단지를 대표로 쓴다. */
function near(n, i) {
  let best = null;
  for (const x of n.sites.list) if (x.t[i] && (!best || x.t[i].min < best.t.min)) best = { t: x.t[i], site: x };
  return best;
}
const minutes = (n, i) => to[i]?.lat ? near(n, i)?.t.min ?? null : null;
const spots = (n) => n.sites.list.length + n.sites.lost + n.sites.wait;
let tripOn = false; // 공유용: 이 브라우저가 이동 시간을 계산하는 중인지
const going = () => (SHARE && !tripOn ? "계산하지 못함" : "계산 중");
const noTrip = (n) => n.sites.list.length ? going() : n.sites.wait ? (SHARE ? "위치 확인 전" : "계산 중") : n.sites.lost ? "위치 확인 안 됨" : "주소 미공개";
const trip = (t) => t ? `${t.km}km · ${t.est ? "약 " : ""}${hm(t.min)}${t.est ? " (추정)" : ""}` : "계산 불가";

/* ---------- 상세 조건 ---------- */
const BLANK = { buy: "", dep: "", rent: "", amin: "", amax: "", t0: "", t1: "", mine: "", end: "", posted: "", zone: "", who: "", money: "", status: "open",
  type: [], agency: [], rank: [], tier: [], target: [], unknown: true };
const D = { ...structuredClone(BLANK), ...JSON.parse(localStorage.getItem("detail1") || "{}") };
const TYPES = ["미리내집", "장기전세", "행복주택", "국민임대", "영구임대", "통합공공임대", "전세임대", "매입임대", "안심주택", "오피스텔", "재공급"];
function typeOf(n) {
  const t = `${n.sub || ""} ${n.title}`;
  if (/선착순/.test(t)) return "선착순";
  return TYPES.find((x) => t.includes(x)) || (/국민\(매입\)/.test(t) ? "국민임대" : n.kind === "무순위" ? "무순위·잔여세대" : /분양/.test(n.kind) ? "아파트" : "기타 임대");
}
const TARGETS = ["청년", "신혼·신생아", "고령자", "장애인·주거약자", "대상 구분 없음"];
function targetsOf(n) {
  const t = `${n.sub || ""} ${n.title}`, happy = /행복주택/.test(t), out = [];
  if (happy || /청년|대학생|안심주택/.test(t)) out.push(TARGETS[0]);
  if (happy || /신혼|신생아|미리내|안심주택/.test(t)) out.push(TARGETS[1]);
  if (happy || /고령자/.test(t)) out.push(TARGETS[2]);
  if (/장애인|주거약자/.test(t)) out.push(TARGETS[3]);
  return out.length ? out : [TARGETS[4]];
}
const RANKS = ["1순위", "2순위", "추첨·선착순", "공고문 확인", "정보 필요"], TIERS = ["높음", "보통", "낮음", "매우 낮음", "자료 없음"];
const rankOf = (p) => p.level === "need" ? RANKS[4] : /^1순위/.test(p.rank) ? RANKS[0] : /^2순위/.test(p.rank) ? RANKS[1] : /^순위 없음/.test(p.rank) ? RANKS[2] : p.level === "no" ? "" : RANKS[3];
const hot = (n) => /투기과열|청약과열/.test(n.flags);

/** 아래 판정은 true / false / null(자료가 없어 모름) 을 돌려준다. */
const upTo = (v, max) => max === "" ? true : v === null || v === undefined ? null : v <= +max;
const all3 = (list) => list.includes(false) ? false : list.includes(null) ? null : true;
function unitFit(n) { // 면적과 금액을 한 주택형이 함께 만족해야 한다
  const rental = /임대$/.test(n.kind), tests = [];
  if (D.amin !== "") tests.push((u) => u.area ? u.area >= +D.amin : null);
  if (D.amax !== "") tests.push((u) => u.area ? Math.floor(u.area) <= +D.amax : null);
  if (!rental && D.buy !== "") tests.push((u) => upTo(u.price, D.buy * 10000));
  if (rental && D.dep !== "") tests.push((u) => upTo(u.deposit ?? (n.price_label === "임대보증금" ? u.price : null), D.dep));
  if (rental && D.rent !== "") tests.push((u) => upTo(u.rent, D.rent));
  if (!tests.length) return true;
  const got = n.units.map((u) => all3(tests.map((f) => f(u))));
  return got.includes(true) ? true : got.includes(null) || !got.length ? null : false;
}
const fit = (n) => all3([unitFit(n), ...[0, 1].map((i) => to[i]?.lat ? upTo(minutes(n, i), D["t" + i]) : true),
  D.end === "" || D.status === "closed" ? true : n.end ? daysTo(n.end) <= +D.end : null]);
function peopleFit(n) {
  if (D.status === "closed" || (D.who === "" && D.money === "" && !D.rank.length && !D.tier.length)) return true;
  const who = D.who === "" || D.who === "any" ? n.people : [n.people[+D.who]].filter(Boolean);
  const state = (p) => p.money?.state, purse = (p) => D.money !== "ok" || !/임대$/.test(n.kind) || state(p) === "ok";
  if (D.money === "safe" && who.some((p) => state(p) === "over") && !who.some((p) => ["ok", "part"].includes(state(p)))) return false; // 정보를 안 넣은 사람 때문에 남기지 않는다
  return who.some((p) => (D.who === "" || p.level !== "no") && purse(p) && (!D.rank.length || D.rank.includes(rankOf(p))) && (!D.tier.length || D.tier.includes(p.outlook.tier)));
}

/* ---------- 목록 ---------- */
const smallest = (n, pick) => Math.min(...n.units.map(pick).filter(Boolean), Infinity);
const SORT = {
  end: (n) => n.end || (n.start > today ? n.start : "9999"),
  posted: (n) => n.posted || "",
  price: (n) => { const p = smallest(n, (u) => u.price); return p < Infinity ? p : smallest(n, (u) => u.deposit); },
  t0: (n) => minutes(n, 0) ?? Infinity,
  t1: (n) => minutes(n, 1) ?? Infinity,
};
/* 시·군·구 이름표(서버의 regions.py). 이름은 '수원시' 또는 '수원시 장안구' 꼴이다. */
let TREE = {}, GU = {};
const cityOf = (p) => p.split(" ")[0];
/** want: 고른 이름들, at: 공고·기사의 이름들. 구를 고르지 않은 시는 그 시 전체, 구를 모르는 공고는 숨기지 않는다. */
function inCity(want, at) {
  return at.some((p) => {
    const c = cityOf(p), kids = want.filter((w) => w.startsWith(c + " "));
    return want.includes(c) && (!kids.length || p === c || kids.includes(p));
  });
}
/** 한 시·도의 시·군·구 단추 전부. 일반구가 있는 시를 고르면 그 아래에 구 단추가 이어진다. */
function cityChips(s, want, items, change) {
  const count = (test) => items.filter((at) => at.some(test)).length;
  const one = (name, label, n, next) => { const b = chip(label, want.includes(name), () => change(next), el("small", {}, n)); if (!n) b.classList.add("zero"); return b; };
  const has = (x) => want.includes(x), names = TREE[s] || [];
  return [
    el("div", { class: "chips" }, chip("전체", !want.length, () => change([])), names.map((c) =>
      one(c, c, count((p) => cityOf(p) === c), has(c) ? want.filter((x) => cityOf(x) !== c) : [...want, c]))),
    ...names.filter((c) => has(c) && GU[c]).map((c) => el("div", { class: "chips gu" }, el("b", {}, c), GU[c].map((g) => {
      const full = `${c} ${g}`;
      return one(full, g, count((p) => p === full), has(full) ? want.filter((x) => x !== full) : [...want, full]);
    })))];
}
/** 전에 저장한 선택 중 지금 없는 이름(옛 구 이름 등)을 뺀다. 다 빠지면 그 시·도 전체가 된다. */
function cleanRegion(region) {
  for (const s in region) if (TREE[s]) region[s] = region[s].filter((x) => TREE[s].includes(cityOf(x)));
}
function inRegion(n) {
  const want = F.region[n.sido];
  if (!want) return false;
  return !want.length || !n.places.length || inCity(want, n.places); // 시·군·구를 모르는 공고는 숨기지 않는다
}
const inStatus = (n) => D.status === "closed" ? n.status === "마감" : D.status === "now" ? n.status === "접수 중" : n.status !== "마감";
function visible() {
  const plain = (s) => s.toLowerCase().replace(/\s/g, ""), words = $("#f-text").value.trim().split(/\s+/).filter(Boolean).map(plain); // 띄어쓰기와 대소문자는 가리지 않는다
  // 내 기록을 고르면 지역·유형·마감 여부와 상관없이 기록한 공고를 모두 보여 준다
  const list = all.filter((n) => (D.mine !== "" ? n.mine && (D.mine === "any" || n.mine.step === D.mine) : inRegion(n) && F.kind.has(n.kind) && inStatus(n))
    && (!$("#f-star").checked || n.star)
    && (!words.length || words.every((w) => plain(n.title + placeText(n) + n.agency).includes(w)))
    && (!D.type.length || D.type.includes(typeOf(n)))
    && (!D.agency.length || D.agency.includes(n.agency))
    && (!D.target.length || targetsOf(n).some((t) => D.target.includes(t)))
    && (D.zone === "" || hot(n) === (D.zone === "only"))
    && (D.posted === "" || (n.posted && -daysTo(n.posted) <= +D.posted))
    && peopleFit(n) && (fit(n) ?? D.unknown));
  const key = SORT[$("#f-sort").value], rev = $("#f-sort").value === "posted" || D.status === "closed" ? -1 : 1;
  return list.sort((a, b) => { const x = key(a), y = key(b); return (x < y ? -1 : x > y ? 1 : 0) * rev; });
}

function dday(n) {
  if (n.status === "마감") return ["마감", n.end ? md(n.end) : "", "off"];
  if (n.status === "접수 예정" && n.start) { const d = daysTo(n.start); return [`${d}일 뒤`, "접수 시작", d <= 3 ? "soon" : ""]; }
  if (n.end) { const d = daysTo(n.end); return [d === 0 ? "오늘" : `D-${d}`, d === 0 ? "접수 마감" : n.status, d <= 3 ? "urgent" : ""]; }
  return ["일정", "원문 확인", "off"];
}
/** '059.0000A' -> '59A' */
const typeText = (t) => (t || "").replace(/^0+(?=\d)/, "").replace(/^(\d+)\.(\d*?)0*(?=\D*$)/, (_, a, b) => b ? `${a}.${b}` : a);
const stat = (label, value, note, empty = "원문 확인") => el("div", { class: "stat" }, el("span", { class: "label" }, label), value ? el("strong", {}, value) : el("span", { class: "none" }, empty), note && el("span", { class: "note" }, note));

/* ---------- 새 공고: 지난번에 본 뒤로 올라온 것 ---------- */
let cut = "", newOnly = false;
/** 이 기기에서 여섯 시간 넘게 쉬었다 다시 열면 그 사이 올라온 공고를 새 공고로 본다. 처음 연 기기에서는 최근 사흘 것 */
function visit() {
  const s = JSON.parse(localStorage.getItem("seen1") || "{}"), now = Date.now(), last = all.reduce((m, n) => (n.first > m ? n.first : m), s.last || "");
  if (s.last && now - s.at > 6 * 36e5) s.cut = s.last;
  cut = s.cut || "";
  localStorage.setItem("seen1", JSON.stringify({ cut, last, at: now }));
}
const isNew = (n) => n.status !== "마감" && Boolean(cut && n.first !== undefined ? n.first > cut : n.new);
$("#f-new").onclick = () => { newOnly = !newOnly; newOnly ? look("list") : render(); };

/* ---------- 공고 하나만 보는 링크 ---------- */
const PAGE = SHARE ? location.origin + location.pathname : "https://daepofather.github.io/myhomeget/"; // PC 주소는 다른 사람이 열 수 없다
const linkOf = (n) => `${PAGE}#n=${encodeURIComponent(n.id)}`;
let only = "";
function readLink() {
  const m = /^#n=(.+)$/.exec(location.hash);
  try { only = m ? decodeURIComponent(m[1]) : ""; } catch { only = ""; }
  if (only) opened.add(only);
}
function leaveLink() { only = ""; history.replaceState(null, "", location.pathname + location.search); render(); }
async function send(n, e) {
  const b = e.currentTarget, url = linkOf(n), was = b.textContent;
  try {
    if (navigator.share) { await navigator.share({ title: n.title, text: `${n.title} (${periodText(n)})`, url }); return; }
    await navigator.clipboard.writeText(url); b.textContent = "링크를 복사했습니다";
  } catch (err) { if (err.name === "AbortError") return; prompt("이 링크를 복사해 보내 주세요", url); return; }
  setTimeout(() => { b.textContent = was; }, 3000);
}
/** 남은 일정이 있으면 캘린더 파일 링크. 아이폰 사파리는 누르면 바로 캘린더에 넣는 창을 연다. */
function toCalendar(n) {
  const many = (n.schedule || []).length > 1, days = many ? n.schedule.flatMap((r) => r.days.map((x) => x[2])).sort() : [];
  const left = [...(many ? [["", "구분별 접수일", days.pop()]] : [["start", "접수 시작", n.start], ["end", "접수 마감", n.end]]), ["paper", "서류 대상 발표", n.paper], ["submit", "서류 제출 마감", n.submit?.[1]], ["result", "당첨 발표", n.result]]
    .filter(([k, , d]) => d && d >= today && !(k === "start" && n.start === n.end));
  if (n.first === undefined || !left.length) return null;
  return el("p", {}, el("a", { class: "btn", href: SHARE ? `data/ics/${n.id.replace(/[^A-Za-z0-9._-]/g, "-")}.ics` : `/api/ics?id=${encodeURIComponent(n.id)}` }, "캘린더에 추가"),
    el("span", { class: "hint" }, ` ${left.map((x) => x[1]).join(" · ")}. 전날과 당일 오전 9시에 알림`));
}

function card(n) {
  const [d1, d2, tone] = dday(n), many = spots(n);
  const t = (b) => b ? [`${b.t.est ? "약 " : ""}${hm(b.t.min)}`, `${b.t.km}km${b.t.est ? " · 추정" : ""}${many > 1 ? ` · ${many}곳 중 가장 가까운 곳` : ""}`] : [null, null, noTrip(n)];
  const a = n.units.map((u) => u.area).filter(Boolean), lo = Math.min(...a), hi = Math.max(...a);
  const box = el("details", { class: "item", "data-id": n.id },
    el("summary", {},
      el("div", { class: "dday " + tone }, el("strong", {}, d1), el("span", {}, d2)),
      el("div", { class: "main" },
        el("div", { class: "kind" }, el("span", { class: "k k" + KINDS.indexOf(n.kind) }, n.kind), n.sub || n.agency, isNew(n) && el("em", {}, "새 공고")),
        el("h2", {}, n.star && el("span", { class: "star", title: "관심 공고" }, "★ "), n.title),
        el("p", { class: "place" }, placeText(n)),
        el("p", { class: "place" }, periodText(n), n.result && ` · 발표 ${md(n.result)}`),
        n.status !== "마감" && myDays(n).filter((w) => w.start !== n.start || w.end !== n.end).map((w) => el("p", { class: "place" }, el("b", {}, `${w.names.join("·")} ${w.who} 접수 ${spanText(w.start, w.end)}`))),
        n.mine && el("p", {}, el("span", { class: "tag" }, mineText(n.mine)))),
      el("div", { class: "stats" },
        stat("금액", priceText(n), budgetText(n)),
        a.length ? stat("전용면적", lo === hi ? areaText(lo) : `${areaText(lo)} ~ ${areaText(hi)}`, lo === hi ? `${pyeong(lo)}평` : `${pyeong(lo)} ~ ${pyeong(hi)}평`) : stat("전용면적"),
        n.status !== "마감" && goers().slice(0, 2).map((w) => stat(wayName(w), ...t(near(n, w.i))))),
      n.people.length > 0 && el("div", { class: "people" },
        n.people.map((p) => el("span", { class: "who " + p.level }, el("b", {}, p.name), p.rank, p.special?.some((x) => x.fit) && ` · 특별공급 ${p.special.filter((x) => x.fit).length}종 가능`, p.money && !["need", "over"].includes(p.money.state) && ` · ${p.money.label}`)),
        n.chance && el("span", { class: "rate" }, `${n.chance.where} 과거 경쟁률 ${ratio(n.chance.rate)}`))));
  if (opened.has(n.id)) { box.open = true; box.append(body(n)); }
  box.addEventListener("toggle", () => {
    if (box.open) { opened.add(n.id); if (!box.querySelector(".body")) box.append(body(n)); } else opened.delete(n.id);
  });
  return box;
}

function table(head, rows) {
  return el("div", { class: "scroll" }, el("table", {},
    el("thead", {}, el("tr", {}, head.map((h) => el("th", { scope: "col", class: /^(대상|단지|주소|지역)$/.test(h) ? "text" : "" }, h)))),
    el("tbody", {}, rows.map((r) => el("tr", {}, r.map((x) => x instanceof Node ? x : el("td", {}, x ?? "-")))))));
}
function unitTable(n) {
  if (!n.units.length) return el("p", { class: "hint" }, n.read_note ? `평형·금액을 자동으로 읽지 못했습니다(${n.read_note}). 아래 공고문에서 확인해 주세요.`
    : n.files.length ? "공고문에서 평형·금액 표를 찾지 못했습니다. 아래 공고문에서 확인해 주세요." : "이 기관은 평형·금액을 공고 원문에만 싣습니다. 원문에서 확인해 주세요.");
  const has = (k) => n.units.some((u) => u[k]);
  const cols = [["주택형", (u) => typeText(u.type)], ["전용", (u) => u.area ? `${u.about ? "약 " : ""}${areaText(u.area)} (${pyeong(u.area)}평)` : "-"]];
  if (has("who")) cols.push(["대상", (u) => el("td", { class: "text" }, u.who || "-")]);
  if (has("supply_area")) cols.push(["공급면적", (u) => u.supply_area ? `${areaText(u.supply_area)} (${pyeong(u.supply_area)}평)` : "-"]);
  if (has("count") || !n.units_from) cols.push(["세대", (u) => u.count ?? "-"]);
  if (has("general") || has("special")) cols.push(["일반/특별", (u) => `${u.general ?? 0}/${u.special ?? 0}`]);
  if (has("price")) {
    cols.push([n.price_label || "최고 분양가", (u) => won(u.price) || "-"]);
    if (has("supply_area")) cols.push(["공급 평당", (u) => u.price && u.supply_area ? won(Math.round(u.price / (u.supply_area / 3.3058))) : "-"]);
  }
  if (has("deposit") || n.kind === "공공임대") cols.push(["보증금", (u) => won(u.deposit) || "공고문"], ["월임대료", (u) => u.rent === 0 ? "없음" : monthly(u.rent) || "공고문"]);
  if (n.complexes.length > 1 || (n.units_from && has("address"))) cols.push([n.units_from === "주택목록" ? "주소" : "단지", (u) => el("td", { class: "text" }, u.address || "-")]);
  const make = (list) => table(cols.map((c) => c[0]), list.map((u) => cols.map((c) => c[1](u))));
  const MANY = 12, box = el("div", {}, make(n.units.slice(0, MANY)));
  if (n.units.length > MANY) {
    const more = el("button", { type: "button", onclick: () => box.replaceChildren(make(n.units)) }, `전체 ${n.units.length}줄 보기`);
    box.append(more);
  }
  return [box, n.about_price && el("p", { class: "hint" }, "보증금과 월세는 마이홈포털이 알린 단지 대표 금액입니다. 평형·계층·소득에 따라 다르니 공고문의 임대조건 표를 확인해 주세요."),
    n.agency.startsWith("LH") && n.kind === "공공임대" && !n.units.some((u) => u.deposit || u.rent) && el("p", { class: "hint" }, "금액은 집마다 달라 공고문의 주택 목록이나 임대조건 표에서 확인해야 합니다."),
    budgetNote(n), n.units_from && el("p", { class: "hint" }, `첨부 ${n.units_from}에서 자동으로 읽은 값입니다. 신청 전에 아래 원본 파일로 한 번 더 확인해 주세요.`)];
}
/** 이 사람이 살펴볼 특별공급과 해당하지 않는 것 */
function specialLines(p) {
  if (!p.special?.length) return null;
  const name = (x) => x.kind + (x.count ? `(${x.count}세대)` : ""), yes = p.special.filter((x) => x.fit), maybe = p.special.filter((x) => x.fit !== false && !x.fit), no = p.special.filter((x) => x.fit === false);
  return el("li", {}, el("b", {}, yes.length ? `신청해 볼 특별공급: ${yes.map(name).join(", ")}` : maybe.length ? "특별공급: 조건을 직접 확인해 주세요" : "특별공급: 지금 정보로는 해당 없음"), el("ul", {},
    yes.map((x) => el("li", {}, `${x.kind}: ${x.why}. 소득·자산 기준은 공고문에서 확인`)),
    maybe.length > 0 && el("li", {}, `직접 확인할 유형: ${maybe.map(name).join(", ")}`, el("ul", {}, maybe.map((x) => el("li", {}, `${x.kind}: ${x.why}`)))),
    no.length > 0 && el("li", {}, el("details", {}, el("summary", {}, `해당하지 않는 유형 ${no.length}개`), el("ul", {}, no.map((x) => el("li", {}, `${name(x)}: ${x.why}`)))))));
}
/** 접수 일정표. 지역마다 날짜가 같으면 한 줄로 묶는다 */
function scheduleTable(n) {
  const rows = n.schedule.flatMap((r) => {
    const by = new Map(); for (const [area, a, b] of r.days) { const k = `${a}|${b}`; by.has(k) ? by.get(k)[0].push(area) : by.set(k, [[area], a, b]); }
    return [...by.values()].map(([areas, a, b], i) => [i ? "" : r.who, by.size > 1 ? areas.filter(Boolean).join("·") : "", spanText(a, b), i ? [] : r.names || []]);
  }), area = rows.some((x) => x[1]), names = n.schedule.filter((r) => r.names?.length && r.names.join() !== r.who);
  return [table(["구분", ...(area ? ["지역"] : []), "접수일"], rows.map((x) => [x[0], ...(area ? [el("td", { class: "text" }, x[1] || "전체")] : []), x[2]])),
    names.map((r) => el("p", { class: "hint" }, `${r.who}: ${r.names.join(", ")}`)),
    n.apart && el("p", { class: "hint" }, "단지마다 접수일이 다릅니다. 신청할 단지의 날짜를 확인해 주세요.")];
}
function personBlock(p) {
  return el("div", {},
    el("h3", {}, `${p.name}: `, el("span", { class: p.level }, p.rank)),
    el("ul", {}, p.why.map((w) => el("li", {}, w)),
      p.money && el("li", {}, el("b", {}, p.money.label), el("ul", {}, p.money.lines.map((x) => el("li", {}, x)))),
      specialLines(p),
      p.when && el("li", {}, `${p.when.who} 접수일 `, el("b", {}, spanText(p.when.start, p.when.end))),
      p.score && el("li", {}, `예상 가점 ${p.score.total}점 (무주택 ${p.score.home} + 부양가족 ${p.score.family} + 통장 ${p.score.account})`)),
    el("p", {}, "당첨 전망(참고): ", el("b", {}, p.outlook.tier)),
    (p.outlook.notes || []).map((x) => el("p", { class: "sub" }, x)));
}
function chanceBlock(n) {
  const c = n.chance;
  if (!c) return el("p", { class: "hint" }, n.kind === "공공임대" ? "이 지역에서 같은 유형의 공개된 신청 결과를 찾지 못해 전망을 내지 않습니다." : "비교할 만한 최근 마감 공고가 부족합니다.");
  if (c.rent) return el("div", {},
    el("p", {}, `${c.where}의 지난 신청 결과 ${c.sites}건 경쟁률 중앙값 `, el("b", {}, ratio(c.rate)), c.rate > 1 ? ` → 모두 같은 확률이라면 약 ${percent(100 / c.rate)}` : " (미달 수준)"),
    table(["지난 신청 결과(기관 게시물)", "게시일", "경쟁률"], c.examples.map((x) => [el("td", { class: "text" }, link(x.url, x.title) || x.title), x.end || "-", ratio(x.rate)])),
    el("p", { class: "hint" }, "단지·주택형·순위에 따라 크게 다르고, 예비입주자 모집은 뽑혀도 순번을 기다려야 합니다."));
  return el("div", {},
    el("p", {}, `${c.where}의 비슷한 마감 공고 ${c.sites}곳 경쟁률 중앙값 `, el("b", {}, ratio(c.rate)),
      c.rate > 1 ? ` → 모두 같은 확률이라면 약 ${percent(100 / c.rate)}` : " (미달 수준)",
      c.min_score ? `, 최저 당첨가점 중앙값 ${c.min_score}점` : ""),
    table(["비교한 공고", "마감", "경쟁률"], c.examples.map((x) => [el("td", { class: "text" }, x.title), x.end || "-", ratio(x.rate)])));
}
const mineText = (m) => [m.step || "메모", m.who].filter(Boolean).join(" · ");
/** 신청 상태와 메모. 내 저장소에만 남는다. */
const fileLink = (f, label) => (SHARE ? link(f.url, label) : el("a", { href: `/api/file?id=${encodeURIComponent(f.id)}&k=${f.k}`, download: "" }, label));
const drafts = new Map(); // 아직 저장하지 않은 기록. 목록을 다시 그려도 지워지지 않게 한다
function mineBlock(n) {
  const m = n.mine || {}, draft = drafts.get(n.id) || m, pick = (label, list, v) => el("select", { "aria-label": label }, list.map(([x, l]) => el("option", { value: x, selected: x === v }, l)));
  const step = pick("진행 상태", [["", "기록 안 함"], ...steps.map((x) => [x, x])], draft.step || "");
  const people = config?.people.map((p) => p.name) || [], names = [...people, people.length > 1 && "함께", m.who].filter((x, i, a) => x && a.indexOf(x) === i);
  const who = pick("신청한 사람", [["", "선택 안 함"], ...names.map((x) => [x, x])], draft.who || "");
  const memo = el("textarea", { rows: 2, maxlength: 1000, placeholder: "예: 59A 신청, 접수번호, 준비할 서류" }), said = el("span", { role: "status" });
  memo.value = draft.memo || "";
  const keep = () => drafts.set(n.id, { step: step.value, who: who.value, memo: memo.value });
  const go = el("button", { type: "button", onclick: async () => {
    go.disabled = true;
    try {
      await api("/api/mine", { id: m.id || n.id, ids: n.ids, step: step.value, who: who.value, memo: memo.value });
      const kept = step.value || memo.value.trim();
      n.mine = kept ? { id: m.id || n.id, step: step.value, who: who.value, memo: memo.value.trim() } : null;
      drafts.delete(n.id);
      details(); render();
    } catch (e) { said.textContent = e.message; go.disabled = false; }
  } }, "기록 저장");
  return el("div", { class: "mine", oninput: keep, onchange: keep }, el("h3", {}, "내 신청 기록"),
    el("div", { class: "fields" }, el("label", {}, "진행 상태", step), el("label", {}, "신청한 사람", who)),
    el("label", {}, "메모", memo), el("p", {}, go, " ", said));
}
/** 네이버 지도 웹 길찾기는 좌표를 웹 메르카토르(m)로 받는다. */
const mercator = (p) => [p.lon * 20037508.34 / 180, Math.log(Math.tan((90 + p.lat) * Math.PI / 360)) / Math.PI * 20037508.34].map((x) => x.toFixed(1)).join(",");
function wayLinks(x, w) {
  const name = (t) => encodeURIComponent(t.replace(/[,/]/g, " ").slice(0, 40)), kakao = (o) => `${name(o.name)},${o.lat},${o.lon}`;
  return [link(`https://map.naver.com/p/directions/${mercator(x)},${name(x.name)},,/${mercator(w)},${name(w.name)},,/-/${w.mode}`, "네이버 길찾기"), " ",
    link(`https://map.kakao.com/link/by/${w.mode === "car" ? "car" : "traffic"}/${kakao(x)}/${kakao(w)}`, "카카오맵 길찾기")];
}
function moveBlock(n) {
  const list = n.sites.list, go = goers(), lost = n.sites.lost;
  if (n.status === "마감") return null;
  if (!go.length) return el("p", {}, "‘내 정보’에 직장 위치를 적으면 거리와 시간이 계산됩니다.");
  if (!list.length) return el("p", {}, n.sites.wait ? (SHARE ? "단지 위치를 아직 찾지 못했습니다. 다음 자료 수집 때 이어서 찾습니다." : "단지 위치를 찾는 중입니다. 잠시 뒤 채워집니다.") : lost ? "공고에 적힌 이름으로 지도에서 위치를 찾지 못했습니다." : "공고에 주소가 없어 이동 거리를 계산하지 못했습니다.");
  const out = go.map((w) => { const b = near(n, w.i); return [
    el("p", {}, `${wayName(w)} (${w.name}) `, el("b", {}, b ? trip(b.t) : going()), list.length > 1 && b ? ` · ${b.site.name}` : "", " ", b && wayLinks(b.site, w)),
    b?.t.via && el("p", { class: "hint" }, b.t.via)]; });
  if (list.length === 1) return [out, el("p", { class: "hint" }, `출발 위치: ${list[0].how}`), lost > 0 && el("p", { class: "hint" }, `위치를 찾지 못한 단지 ${lost}곳은 뺐습니다.`)];
  const score = (x) => Math.min(...go.map((w) => x.t[w.i]?.min ?? Infinity)), rows = [...list].sort((a, b) => score(a) - score(b)), MANY = 8;
  const make = (part) => table(["단지", ...go.map(wayName)], part.map((x) => [el("td", { class: "text" }, x.name), ...go.map((w) => trip(x.t[w.i]))]));
  const box = el("div", {}, make(rows.slice(0, MANY)));
  if (rows.length > MANY) box.append(el("button", { type: "button", onclick: () => box.replaceChildren(make(rows)) }, `${rows.length}곳 모두 보기`));
  return [out, el("h4", {}, `단지별 이동 시간 (가까운 순 ${rows.length}곳)`), box, lost > 0 && el("p", { class: "hint" }, `위치를 찾지 못한 ${lost}곳은 뺐습니다.`)];
}
function body(n) {
  const map = n.address && link("https://map.kakao.com/link/search/" + encodeURIComponent(n.address.replace(/\(.*$/, "").replace(/일원|일대/g, "").trim()), "지도에서 보기");
  return el("div", { class: "body" },
    el("h3", {}, "금액과 평형"), unitTable(n),
    n.total && el("p", {}, `공급규모: ${n.total}`),
    n.terms && el("p", {}, `임대조건: ${n.terms}`),
    el("div", { class: "cols" },
      el("div", {},
        el("h3", {}, "위치와 이동"),
        el("p", {}, placeText(n), " ", map),
        moveBlock(n)),
      el("div", {},
        el("h3", {}, "일정"),
        n.schedule.length ? scheduleTable(n) : el("p", {}, periodText(n)),
        el("p", {}, [n.posted && `공고 ${md(n.posted)}`, n.paper && `서류 대상자 발표 ${md(n.paper)}`, n.submit?.[1] && `서류 제출 ${spanText(n.submit[0] || n.submit[1], n.submit[1])}`, n.result && `당첨 발표 ${md(n.result)}`, n.move_in && `입주 ${n.move_in}`].filter(Boolean).join(" · ")),
        toCalendar(n),
        n.read_days && el("p", { class: "hint" }, "접수일이나 발표일 일부는 첨부 공고문에서 자동으로 읽었습니다. 신청 전에 원본으로 확인해 주세요."),
        n.flags && el("p", { class: "hint" }, n.flags))),
    n.people.length > 0 && el("div", { class: "cols" }, n.people.map(personBlock)),
    n.ranks.length > 0 && [el("h3", {}, "공고에 적힌 순위 기준"), table(["순위", "대상"], n.ranks.map((r) => [r[0], el("td", { class: "text" }, r[1])]))],
    n.status !== "마감" && [el("h3", {}, "당첨 가능성 참고"), chanceBlock(n)],
    n.comp && [el("h3", {}, "이 공고의 경쟁률"), table(["주택형", "세대", "접수", "경쟁률"], n.comp.map((u) => [typeText(u.type), u.count, u.applied.toLocaleString(), ratio(u.rate)]))],
    n.files.length > 0 && [el("h3", {}, "공고문 내려받기"), el("div", { class: "links files" }, n.files.map((f) =>
      fileLink(f, el("span", {}, `${/\.pdf$/i.test(f.name) ? "PDF" : /\.hwpx?$/i.test(f.name) ? "한글" : "엑셀"} · ${f.name}`, el("small", {}, f.size > 1e6 ? ` ${(f.size / 1048576).toFixed(1)}MB` : ` ${Math.ceil(f.size / 1024)}KB`)))))],
    mineBlock(n),
    el("div", { class: "links" },
      el("button", { onclick: () => star(n, !n.star) }, n.star ? "관심 해제" : "관심 공고로 저장"),
      el("button", { type: "button", onclick: (e) => send(n, e) }, "이 공고 링크 보내기"),
      link(n.url, `${n.agency} 원문 보기`),
      n.also.map((a) => link(a.url, `관련 공고: ${a.title.slice(0, 24)} (${a.agency})`))));
}

async function star(n, on) { await api("/api/star", { id: n.id, ids: n.ids, on }); n.star = on; render(); }

/* ---------- 관심 공고 비교 ---------- */
const isRent = (n) => /임대$/.test(n.kind) || n.price_label === "임대보증금" || n.units.some((u) => u.deposit);
const depositOf = (n) => (u) => u.deposit ?? (n.price_label === "임대보증금" ? u.price : null);
const perPyeong = (n) => n.units.filter((u) => u.price && u.supply_area).map((u) => Math.round(u.price / (u.supply_area / 3.3058)));
const least = (v) => { const x = v.filter((y) => y !== null && y !== undefined); return x.length ? Math.min(...x) : null; };
const lines = (list) => list.length ? list.map((x) => el("div", {}, x)) : null;
function unitLines(n) {
  const rent = isRent(n), dep = depositOf(n), MAX = 6;
  const text = [...new Set(n.units.map((u) => {
    const money = rent ? [dep(u) && won(dep(u)), u.rent && `월 ${monthly(u.rent)}`].filter(Boolean).join(" / ") : won(u.price);
    return money && [typeText(u.type), u.who, money].filter(Boolean).join(" · ");
  }).filter(Boolean))];
  return lines(text.length > MAX ? [...text.slice(0, MAX), `외 ${text.length - MAX}개`] : text);
}
function areaCell(n) {
  const a = n.units.map((u) => u.area).filter(Boolean), lo = Math.min(...a), hi = Math.max(...a);
  if (!a.length) return null;
  const about = n.units.some((u) => u.about) ? "약 " : "";
  return lo === hi ? `${about}${areaText(lo)} (${pyeong(lo)}평)` : `${about}${areaText(lo)} ~ ${areaText(hi)} (${pyeong(lo)} ~ ${pyeong(hi)}평)`;
}
/** [이름, 칸 내용, 작을수록 좋은 값(없으면 표시하지 않음), 표시 문구] */
function compareRows(list, rent) {
  const way = (i) => [(n) => { const b = near(n, i); return b && [trip(b.t), spots(n) > 1 && el("div", {}, b.site.name)]; }, (n) => minutes(n, i), "가장 가까움"];
  const names = list.find((n) => n.people.length)?.people.map((p) => p.name) || [];
  const money = rent ? [
    ["보증금", (n) => range(n.units.map(depositOf(n)), won) || (n.units.length ? null : priceText(n)), (n) => least(n.units.map(depositOf(n)).filter(Boolean)), "가장 낮음"],
    ["월 임대료", (n) => range(n.units.map((u) => u.rent), monthly) || (n.units.some((u) => u.rent === 0) ? "없음(전세)" : null), (n) => least(n.units.map((u) => u.rent).filter(Boolean)), "가장 낮음"],
  ] : [
    ["분양가", (n) => range(n.units.map((u) => u.price), won), (n) => least(n.units.map((u) => u.price).filter(Boolean)), "가장 낮음"],
    ["공급 평당", (n) => range(perPyeong(n), won), (n) => least(perPyeong(n)), "가장 낮음"],
  ];
  return [
    ["접수", (n) => { const [a, b, tone] = dday(n); return [el("span", { class: "tag " + tone }, n.status === "마감" ? a : `${a} ${b}`), el("div", {}, periodText(n))]; }],
    ["유형", (n) => [n.kind, typeOf(n)].join(" · ")],
    ["위치", placeText],
    ...money,
    ["주택형별 금액", unitLines],
    ["전용면적", areaCell],
    ...goers().map((w) => [wayName(w), ...way(w.i)]),
    ...names.map((name, i) => [name, (n) => n.people[i] && [el("b", { class: n.people[i].level }, n.people[i].rank), el("div", { class: "sub" }, `전망 ${n.people[i].outlook.tier}`)]]),
    ["과거 경쟁률", (n) => n.chance && [ratio(n.chance.rate), el("div", { class: "sub" }, n.chance.where)], (n) => n.chance?.rate ?? null, "가장 낮음"],
    ["공급 규모", (n) => n.total || (n.units.some((u) => u.count) ? `${n.units.reduce((a, u) => a + (+u.count || 0), 0).toLocaleString()}세대` : null)],
    ["발표·입주", (n) => lines([n.result && `발표 ${md(n.result)}`, n.move_in && `입주 ${n.move_in}`].filter(Boolean))],
    ["내 신청 기록", (n) => n.mine && lines([mineText(n.mine), n.mine.memo].filter(Boolean))],
    ["공고문", (n) => [n.files.length > 0 && el("div", {}, fileLink(n.files[0], "내려받기")), link(n.url, `${n.agency} 원문`)]],
  ];
}
function compareTable(name, list, rent) {
  const live = list.filter((n) => n.status !== "마감");
  const rows = compareRows(list, rent).map(([label, cell, score, word]) => {
    const seen = score ? live.map(score).filter((x) => x !== null) : [], best = Math.min(...seen), worth = seen.length > 1 && Math.max(...seen) > best;
    const cells = list.map((n) => {
      const x = [cell(n)].flat().filter(Boolean);
      return x.length ? [...x, worth && live.includes(n) && score(n) === best && el("div", {}, el("span", { class: "best" }, word))] : null;
    });
    return cells.some(Boolean) && el("tr", {}, el("th", { scope: "row" }, label), cells.map((x) => el("td", {}, x || el("span", { class: "none" }, "자료 없음"))));
  });
  return [el("h3", {}, `${name} ${list.length}건`), el("table", {},
    el("thead", {}, el("tr", {}, el("th", { scope: "col" }, "항목"), list.map((n) => el("th", { scope: "col" }, n.title,
      el("button", { type: "button", class: "text", "aria-label": `${n.title} 관심 해제`, onclick: () => star(n, false) }, "관심 해제"))))),
    el("tbody", {}, rows.filter(Boolean)))];
}
/** 관심 공고는 지금 켜 둔 필터와 상관없이 모두 비교한다. */
function compare() {
  const mine = all.filter((n) => n.star), order = (n) => (n.status === "마감" ? "z" : "") + SORT.end(n);
  $("#open-compare").textContent = `관심 비교 ${mine.length}`;
  if (!$("#compare").open) return;
  mine.sort((a, b) => order(a) < order(b) ? -1 : 1);
  const sale = mine.filter((n) => !isRent(n)), rent = mine.filter(isRent);
  $("#compare-body").replaceChildren(...(mine.length ? [
    ...[["분양", sale, false], ["임대", rent, true]].filter((x) => x[1].length).sort((a, b) => b[1].length - a[1].length).flatMap((x) => compareTable(...x))]
    : [el("p", { class: "empty" }, "관심 공고가 없습니다. 공고를 펼쳐 맨 아래 ‘관심 공고로 저장’을 누르면 여기에서 비교할 수 있습니다.")]));
}
$("#open-compare").onclick = () => { $("#compare").showModal(); compare(); $("#compare-body").scrollTo(0, 0); };
$("#compare-close").onclick = () => $("#compare").close();

/* ---------- 일정 달력 ---------- */
const EVENTS = [["start", "접수 시작", "s"], ["open", "접수 중", "o"], ["end", "접수 마감", "e"], ["paper", "서류 대상 발표", "p"], ["submit", "서류 제출 마감", "d"], ["result", "당첨 발표", "r"]];
let month = "", day = "";
const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const marked = (n) => n.star || n.mine;
function calendar(list) {
  day = day || today; month = month || day.slice(0, 7);
  // 관심·신청한 공고는 마감된 뒤에도 발표일을 볼 수 있게 필터와 상관없이 넣는다
  const seen = new Set(list), pool = $("#f-star").checked || D.mine !== "" ? list : [...list, ...all.filter((n) => marked(n) && !seen.has(n))], by = {};
  for (const n of pool) for (const [k, , c] of EVENTS) { const d = dateOf(n, k); if (d && !(k === "start" && d === dateOf(n, "end"))) ((by[d] ??= {})[c] ??= []).push(n); }
  const spread = (cells) => { // 접수 시작 다음 날부터 마감 전날까지는 '접수 중'
    for (const n of pool) {
      const start = dateOf(n, "start"), end = dateOf(n, "end"), from = start || (n.status === "접수 중" ? today : null);
      if (from) for (const d of cells) if ((start && end ? d > from : d >= from) && (end ? d < end : n.status === "접수 중" && d === today)) /* 마감일이 없는 상시 접수는 오늘 칸에만 */ ((by[d] ??= {}).o ??= []).push(n);
    }
  };
  const [y, m] = month.split("-").map(Number), first = new Date(y, m - 1, 1), cells = [];
  for (let d = new Date(y, m - 1, 1 - first.getDay()); cells.length < 42 && !(cells.length % 7 === 0 && cells.length && (d.getFullYear() - y) * 12 + d.getMonth() + 1 > m); d.setDate(d.getDate() + 1)) cells.push(iso(d));
  spread(cells);
  const move = (k) => () => { month = iso(new Date(y, m - 1 + k, 1)).slice(0, 7); day = month === today.slice(0, 7) ? today : month + "-01"; render(); };
  const cell = (d) => {
    const g = by[d] || {}, mine = [...new Set(EVENTS.filter((e) => e[2] !== "o").flatMap((e) => g[e[2]] || []).filter(marked))];
    return el("button", { type: "button", class: "day" + (d.slice(0, 7) === month ? "" : " out") + (d === today ? " today" : ""), "aria-pressed": String(d === day), "aria-label": `${md(d)} ${EVENTS.filter((e) => g[e[2]]).map((e) => `${e[1]} ${g[e[2]].length}건`).join(", ") || "일정 없음"}`,
      onclick: () => { day = d; month = d.slice(0, 7); render(); } },
      el("b", {}, +d.slice(8)), EVENTS.filter((e) => g[e[2]]).map((e) => el("span", { class: "ev ev-" + e[2] }, el("i", {}, e[1]), ` ${g[e[2]].length}`)),
      mine.slice(0, 2).map((n) => el("span", { class: "my" }, `★ ${n.title.replace(/^\[[^\]]*\]\s*/, "")}`)));
  };
  const g = by[day] || {}, none = pool.filter((n) => n.status !== "마감" && !n.result).length;
  return [
    el("div", { class: "cal-head" }, el("button", { type: "button", onclick: move(-1), "aria-label": "이전 달" }, "‹"), el("h2", {}, `${y}년 ${m}월`), el("button", { type: "button", onclick: move(1), "aria-label": "다음 달" }, "›"),
      el("button", { type: "button", onclick: () => { day = today; month = today.slice(0, 7); render(); } }, "오늘"),
      el("span", { class: "legend" }, EVENTS.map((e) => el("span", { class: "ev ev-" + e[2] }, e[1])))),
    el("div", { class: "cal" }, [..."일월화수목금토"].map((x) => el("div", { class: "dow" }, x)), cells.map(cell)),
    el("p", { class: "hint" }, `접수일은 내 순위의 날짜를 알면 그 날짜로 넣습니다. 왼쪽 필터가 그대로 적용됩니다. 관심·신청 공고(★)는 필터와 상관없이 나옵니다.${none ? ` 발표일이 공고문에 날짜로 적혀 있지 않은 ${none}건은 발표가 표시되지 않습니다. ‘목록’에서는 모두 볼 수 있습니다.` : ""}`),
    el("h2", { class: "cal-day" }, `${md(day)} 일정`),
    ...[...EVENTS.filter((e) => e[2] !== "o"), EVENTS[1]].filter((e) => g[e[2]]).flatMap((e) => [el("h3", { class: "cal-ev" }, el("span", { class: "ev ev-" + e[2] }, e[1]), ` ${g[e[2]].length}건`), ...g[e[2]].map(card)]),
    !Object.keys(g).length && el("div", { class: "empty" }, "이날은 일정이 없습니다.")].filter(Boolean);
}

/* ---------- 오늘 할 일 ---------- */
const APPLIED = ["신청함", "서류 제출", "발표 대기", "당첨", "예비 당첨", "탈락"], DONE = ["당첨", "예비 당첨", "탈락"];
/** 관심·신청 공고에서 사흘 안에 챙길 일. [날짜, 할 일, 색, 공고, 설명] */
function chores() {
  const out = [], later = [];
  for (const n of all.filter(marked)) {
    const step = n.mine?.step || "", sent = APPLIED.includes(step), add = (d, name, tone, say, back = 0) => {
      const left = d ? daysTo(d) : null;
      if (left === null || left < -back) return;
      (left <= 3 ? out : later).push({ d, left, name, tone, n, say });
    };
    if (DONE.includes(step)) continue;
    if (!sent && n.status !== "마감") {
      const days = myDays(n);
      for (const w of days.length ? days : [{ start: n.start, end: n.end }]) {
        const me = w.names ? `${w.names.join("·")} ${w.who}. ` : "";
        if (w.start && w.start > today && w.start !== w.end) add(w.start, "접수 시작", "s", me + "신청 준비를 해 두세요");
        add(w.end, w.start === w.end ? "접수하는 날" : "접수 마감", "e", me + (step === "신청 예정" ? "아직 ‘신청 예정’입니다" : w.start === w.end ? "이날 하루만 신청할 수 있습니다" : "신청하려면 이날까지입니다"));
      }
    }
    if (!sent && step === "신청 예정") continue; // 신청하지 않은 공고의 발표는 챙길 일이 아니다
    if (!sent && n.status !== "마감") continue;
    add(n.paper, "서류 대상 발표", "p", "대상자라면 서류 제출 기한을 확인하세요", 2);
    add(n.submit?.[1], "서류 제출 마감", "d", "서류 대상자로 뽑혔다면 이날까지 내야 합니다");
    add(n.result, "당첨 발표", "r", "결과를 확인하고 신청 기록을 바꿔 두세요", 3);
  }
  const order = (a, b) => a.d < b.d ? -1 : a.d > b.d ? 1 : (b.tone === "e") - (a.tone === "e"); // 같은 날이면 마감 먼저
  return [out.sort(order), later.sort(order)];
}
let todoAll = false;
const whenText = (k) => k === 0 ? "오늘" : k === 1 ? "내일" : k > 0 ? `${k}일 뒤` : `${-k}일 전`;
/** 달력에서 그 날짜를 열고 공고를 펼쳐 보여 준다. */
function jump(x) {
  opened.add(x.n.id);
  if (D.mine !== "") { D.mine = ""; localStorage.setItem("detail1", JSON.stringify(D)); details(); }
  $("#f-star").checked = newOnly = false; if (only) leaveLink();
  day = x.d; month = day.slice(0, 7);
  look("cal");
  const at = document.querySelector(`#list [data-id="${CSS.escape(x.n.id)}"]`);
  at?.scrollIntoView({ block: "start" }); at?.querySelector("summary").focus({ preventScroll: true });
}
function renderTodo() {
  const box = $("#todo"), some = all.some(marked);
  box.hidden = !all.length;
  if (!all.length) return;
  const [now, later] = chores(), next = later[0], FEW = 5;
  $("#todo-at").textContent = `${md(today)} · 관심·신청 공고 기준`;
  const line = (x) => el("li", {}, el("button", { type: "button", onclick: () => jump(x) },
    el("span", { class: "due" + (x.left === 0 ? " now" : "") }, whenText(x.left)), el("span", { class: "ev ev-" + x.tone }, x.name),
    el("span", { class: "what" }, el("b", {}, x.n.title), el("span", {}, `${md(x.d)} · ${x.say}`))));
  $("#todo-list").replaceChildren(...[
    now.length && el("ul", { class: "todo" }, now.slice(0, todoAll ? now.length : FEW).map(line)),
    now.length > FEW && el("button", { type: "button", class: "text", onclick: () => { todoAll = !todoAll; renderTodo(); } }, todoAll ? "접기" : `${now.length - FEW}건 더 보기`),
    !some && el("p", {}, "챙길 공고를 펼쳐 ‘관심 공고로 저장’을 누르면 접수 마감과 발표 날짜를 여기에서 알려 드립니다."),
    some && !now.length && el("p", {}, "사흘 안에 챙길 일정이 없습니다."),
    !now.length && next && el("ul", { class: "todo" }, line(next)),
  ].filter(Boolean));
}

function render() {
  compare(); renderTodo();
  $("#board").classList.toggle("solo", Boolean(only)); // 링크로 열면 그 공고만 보여 준다
  if (only && today) {
    const n = all.find((x) => x.ids.includes(only));
    if (n) opened.add(n.id);
    $("#list").replaceChildren(el("div", { class: "head only" }, el("h2", {}, "링크로 연 공고"), el("button", { type: "button", onclick: leaveLink }, "전체 공고 보기")),
      n ? card(n) : el("div", { class: "empty" }, "이 공고를 찾지 못했습니다. 정정되었거나 목록에서 빠졌을 수 있습니다."));
    return;
  }
  const found = visible(), fresh = found.filter(isNew);
  $("#f-new").textContent = `새 공고 ${fresh.length}`;
  $("#f-new").setAttribute("aria-pressed", String(newOnly));
  $("#f-new").title = cut ? "지난번에 본 뒤로 올라온 공고" : "최근 사흘 동안 올라온 공고";
  if (mode === "cal") { if (today) $("#list").replaceChildren(...calendar(newOnly ? fresh : found)); return; }
  const list = newOnly ? fresh : found, unsure = list.filter((n) => fit(n) === null).length;
  $("#list").replaceChildren(
    el("p", { class: "count" }, el("strong", {}, `${list.length}건`), newOnly ? (cut ? ` 새 공고 (${md(cut.slice(0, 10))} ${cut.slice(11, 16)} 이후)` : " 새 공고 (최근 사흘)") : " 공고", unsure > 0 && ` · 이 중 ${unsure}건은 자료가 없어 조건에 맞는지 원문 확인 필요`),
    ...(list.length ? list.map(card) : [el("div", { class: "empty" }, all.length ? (newOnly ? "고른 조건에 맞는 새 공고가 없습니다." : Object.keys(F.region).length ? "조건에 맞는 공고가 없습니다. 지역이나 유형을 더 골라 보세요." : "지역을 하나 이상 골라 주세요.") : "첫 수집 중입니다. 몇 분 뒤 공고가 채워집니다.")]));
}
const chip = (label, on, click, extra) => el("button", { type: "button", class: "chip", "aria-pressed": String(on), onclick: click }, label, extra);
function filters() {
  const open = all.filter((n) => n.status !== "마감" && F.kind.has(n.kind));
  const count = (s) => open.filter((n) => n.sido === s).length;
  const redo = () => { save(); filters(); render(); };
  $("#f-sido").replaceChildren(...SIDOS.map((s) => chip(s, s in F.region, () => {
    if (SIDOS.every((x) => x in F.region)) F.region = { [s]: [] }; // 모두 골라 둔 때에 하나를 누르면 그곳만 본다
    else s in F.region ? delete F.region[s] : F.region[s] = []; redo();
  }, el("small", {}, count(s)))));
  // 고른 시·도마다 시·군·구를 더 좁힐 수 있다
  $("#f-city").replaceChildren(...SIDOS.filter((s) => s in F.region).map((s) => {
    if (!(TREE[s] || []).length) return null;
    const want = F.region[s], here = open.filter((n) => n.sido === s), lost = here.filter((n) => !n.places.length).length;
    return el("details", { class: "city", open: cityOpen.has(s), ontoggle: (e) => e.target.open ? cityOpen.add(s) : cityOpen.delete(s) },
      el("summary", {}, s, el("span", {}, want.length ? want.filter((c) => !want.some((x) => x.startsWith(c + " "))).join(", ") : "전체")),
      cityChips(s, want, here.map((n) => n.places), (next) => { F.region[s] = next; redo(); }),
      lost > 0 && el("p", { class: "hint" }, `시·군·구를 알 수 없는 ${lost}건은 무엇을 골라도 함께 보입니다.`));
  }).filter(Boolean));
  $("#f-kind").replaceChildren(...KINDS.map((k) => chip(k, F.kind.has(k), () => { F.kind.has(k) ? F.kind.delete(k) : F.kind.add(k); redo(); })));
  details();
}

/** 상세 조건 칸을 D 의 값으로 그린다. 아무것도 고르지 않은 묶음은 '전체'다. */
function details() {
  const pool = all.filter((n) => F.kind.has(n.kind) && inStatus(n));
  const have = (pick) => [...new Set(pool.flatMap(pick))].sort((x, y) => x.localeCompare(y, "ko"));
  const tell = (k, sel) => { const n = all.filter((x) => x.mine && (k === "any" || x.mine.step === k)).length; return el("option", { value: k }, `${sel} (${n})`); };
  $("#f-mine").replaceChildren(el("option", { value: "" }, "전체 공고"), tell("any", "기록한 공고"), ...steps.map((x) => tell(x, x)));
  for (const i of [0, 1]) {
    const w = to[i]?.lat ? to[i] : null, box = $(`[data-f="t${i}"]`).closest("label"), sort = $(`#f-sort [value="t${i}"]`);
    box.hidden = !w; sort.hidden = sort.disabled = !w;
    if (w) { box.firstElementChild.textContent = `${wayName(w)} (${w.name})`; sort.textContent = `${w.who} 직장 가까운 순`; }
    else if ($("#f-sort").value === "t" + i) $("#f-sort").value = "end";
  }
  $("#no-work").hidden = goers().length > 0;
  $("#by").textContent = SHARE ? "자차 시간은 OpenStreetMap 도로 경로(OSRM) 기준이고 교통 체증은 빠져 있습니다." : useNaver ? "자차 시간은 네이버 지도 경로이고, 계산한 때의 교통 상황이 반영됩니다. 네이버로 계산하지 못한 곳은 OpenStreetMap 도로 경로로 채웁니다." : "자차 시간은 OpenStreetMap 도로 경로(OSRM) 기준이고 교통 체증은 빠져 있습니다. ‘내 정보’에 네이버 지도 키를 넣으면 네이버 기준으로 바뀝니다.";
  const names = { type: have(typeOf), agency: have((n) => n.agency), target: TARGETS, rank: RANKS, tier: TIERS };
  for (const box of document.querySelectorAll("[data-set]")) {
    const k = box.dataset.set, list = [...new Set([...names[k], ...D[k]])];
    box.replaceChildren(chip("전체", !D[k].length, () => set(k, [])),
      ...list.map((x) => chip(x, D[k].includes(x), () => set(k, D[k].includes(x) ? D[k].filter((y) => y !== x) : [...D[k], x]))));
  }
  for (const s of document.querySelectorAll("[data-sum]")) s.textContent = D[s.dataset.sum].join(", ") || "전체";
  for (const i of document.querySelectorAll("[data-f]")) {
    if (i.type === "checkbox") i.checked = D[i.dataset.f]; else if (i !== document.activeElement || i.tagName === "SELECT") i.value = D[i.dataset.f];
  }
  const p = (v) => v === "" ? "" : `${pyeong(+v)}평`;
  $("#area-hint").textContent = D.amin !== "" || D.amax !== "" ? `약 ${p(D.amin)} ~ ${p(D.amax)}` : "예: 59㎡ 약 18평, 84㎡ 약 25평";
  active();
}
function set(k, v) { D[k] = v; localStorage.setItem("detail1", JSON.stringify(D)); details(); render(); }

/** 적용한 조건을 목록 위에 모아 보여주고 하나씩 지울 수 있게 한다. */
function active() {
  const t = [], text = (k) => $(`select[data-f="${k}"]`).selectedOptions[0]?.textContent;
  const add = (k, label) => t.push(chip(label, false, () => set(k, structuredClone(BLANK[k])), el("span", { class: "x", "aria-label": "지우기" }, "×")));
  if (D.buy !== "") add("buy", `분양가 ${D.buy}억 이하`);
  if (D.dep !== "") add("dep", `보증금 ${won(+D.dep)} 이하`);
  if (D.rent !== "") add("rent", `월 ${won(+D.rent)} 이하`);
  if (D.amin !== "") add("amin", `${D.amin}㎡ 이상`);
  if (D.amax !== "") add("amax", `${D.amax}㎡ 이하`);
  for (const i of [0, 1]) if (D["t" + i] !== "" && to[i]?.lat) add("t" + i, `${to[i].who} 직장 ${text("t" + i)}`);
  if (D.mine !== "") add("mine", `내 기록: ${D.mine === "any" ? "모두" : D.mine}`);
  if (D.who !== "") add("who", text("who") || "신청 가능");
  if (D.status !== "open") add("status", text("status"));
  for (const k of ["end", "posted", "zone", "money"]) if (D[k] !== "") add(k, text(k));
  for (const k of ["type", "rank", "tier", "target", "agency"]) if (D[k].length) add(k, (k === "tier" ? "전망 " : "") + D[k].join(", "));
  if (!D.unknown) add("unknown", "자료 없는 공고 숨김");
  $("#active").replaceChildren(...t, ...(t.length ? [el("button", { type: "button", class: "text", onclick: resetDetail }, "조건 모두 지우기")] : []));
}
function resetDetail() { Object.assign(D, structuredClone(BLANK)); localStorage.removeItem("detail1"); details(); render(); }
for (const i of document.querySelectorAll("[data-f]")) {
  i.addEventListener(i.type === "number" ? "input" : "change", () => {
    if (i.type === "number" && !i.validity.valid && !i.validity.stepMismatch) return; // 입력 중인 잘못된 숫자는 무시
    set(i.dataset.f, i.type === "checkbox" ? i.checked : i.value);
  });
}
const cityOpen = new Set();
$("#r-home").hidden = SHARE; // 공유용은 정해 둔 기본 지역이 없다
$("#r-all").onclick = () => { F.region = Object.fromEntries(SIDOS.map((s) => [s, []])); save(); filters(); render(); };
$("#r-none").onclick = () => { F.region = {}; save(); filters(); render(); };
$("#r-home").onclick = () => { F.region = structuredClone(HOME); save(); filters(); render(); };

/* ---------- 뉴스 ---------- */
const ELSE = "전국·기타"; // 지명을 찾지 못했거나 여러 지역을 함께 다룬 기사
const N = { region: {}, press: [], ...JSON.parse(localStorage.getItem("news1") || "{}") };
let news = [], newsTop = [], newsPolicy = [], newsSupply = [], policies = [], topics = [], policyMore = 50, offices = [], pressAll = false, newsNow = "", newsAt = null, newsMore = 50, newsDays = 31, view = ["news", "policy", "market"].includes(localStorage.getItem("view")) ? localStorage.getItem("view") : "board", mode = localStorage.getItem("mode") === "list" ? "list" : "cal"; // mode: 공고를 달력으로 볼지 목록으로 볼지
const newsSidos = (a) => a.regions.length ? a.regions.map((r) => r[0]) : [ELSE];
function inNews(a) {
  if (N.press.length && !N.press.includes(a.press)) return false;
  if (!Object.keys(N.region).length) return true;
  if (!a.regions.length) return ELSE in N.region;
  return a.regions.some(([s, c]) => s in N.region && (!N.region[s].length || inCity(N.region[s], c)));
}
function ago(at, dayOnly) {
  if (at && dayOnly) return md(at.slice(0, 10)); // 보도자료는 날짜만 공개된다
  if (!at) return "시각 미상";
  const m = Math.max(0, Math.round((new Date(newsNow) - new Date(at)) / 6e4));
  return m < 1 ? "방금" : m < 60 ? `${m}분 전` : m < 1440 ? `${Math.floor(m / 60)}시간 전` : `${md(at.slice(0, 10))} ${at.slice(11, 16)}`;
}
const byNew = (a, b) => (a.at || "") < (b.at || "") ? 1 : (a.at || "") > (b.at || "") ? -1 : 0;
function newsItem(a) {
  const tags = a.regions.map(([s, c]) => c.length ? `${s} ${c.join("·")}` : s);
  return el("li", {}, el("h2", {}, link(a.url, a.title) || a.title),
    el("p", {}, el("b", {}, a.press), offices.includes(a.press) && el("span", { class: "tag" }, "정부 발표"), el("time", { datetime: a.at }, ago(a.at, offices.includes(a.press))), tags.map((t) => el("span", {}, t)),
      a.rank ? el("span", { class: "hot" }, `많이 본 ${a.rank}위`) : null));
}
function renderTop() {
  $("#n-top").hidden = !newsTop.length; $("#n-policy").hidden = !newsPolicy.length; $("#n-supply").hidden = !newsSupply.length;
  $("#n-top-at").textContent = `${newsNow.slice(11, 16)} 기준 · ${SHARE ? "1시간" : "30분"}마다 갱신`;
  for (const [id, list] of [["#n-top-list", newsTop], ["#n-policy-list", newsPolicy], ["#n-supply-list", newsSupply]]) $(id).replaceChildren(...list.map((a) => el("li", {}, el("div", {}, link(a.url, a.title) || a.title,
    el("p", {}, el("b", {}, a.press), offices.includes(a.press) && el("span", { class: "tag" }, "정부 발표"), el("time", { datetime: a.at }, ago(a.at, offices.includes(a.press))), (a.topics || []).map((t) => el("span", { class: "tag" }, t)),
      a.presses > 1 && el("span", {}, `부처 ${a.presses}곳이 다룬 ‘${a.talk}’`), a.rank && el("span", { class: "hot" }, `많이 본 ${a.rank}위`))))));
}
function renderNews() {
  const q = $("#n-text").value.trim().toLowerCase();
  const list = news.filter((a) => inNews(a) && (!q || `${a.title} ${a.press}`.toLowerCase().includes(q))).sort(byNew), shown = list.slice(0, newsMore);
  $("#n-list").replaceChildren(...[
    el("p", { class: "count" }, el("strong", {}, `${list.length}건`), ` 최근 ${newsDays}일 발표 · 최신순`),
    shown.length && el("ul", { class: "news" }, shown.map(newsItem)),
    list.length > shown.length && el("button", { type: "button", onclick: () => { newsMore += 50; renderNews(); } }, `더 보기 (${list.length - shown.length}건 남음)`),
    !list.length && el("div", { class: "empty" }, news.length ? "조건에 맞는 발표가 없습니다. 다른 지역이나 부처를 고르거나 검색어를 지워 보세요." : "아직 모은 발표가 없습니다."),
  ].filter(Boolean));
}
function newsFilters() {
  const redo = () => { newsMore = 50; localStorage.setItem("news1", JSON.stringify(N)); newsFilters(); renderNews(); };
  const flip = (s) => { s in N.region ? delete N.region[s] : N.region[s] = []; redo(); };
  $("#n-sido").replaceChildren(...[...SIDOS.filter((s) => s !== "전국"), ELSE].map((s) =>
    chip(s, s in N.region, () => flip(s), el("small", {}, news.filter((a) => newsSidos(a).includes(s)).length))));
  const picked = SIDOS.filter((s) => s in N.region).map((s) => {
    if (!(TREE[s] || []).length) return null;
    const here = news.flatMap((a) => a.regions.filter((r) => r[0] === s).map((r) => r[1]));
    return el("div", { class: "city" }, el("b", {}, s), cityChips(s, N.region[s], here, (next) => { N.region[s] = next; redo(); }));
  }).filter(Boolean);
  $("#n-city").replaceChildren(...picked); $("#n-city-box").hidden = !picked.length;
  $("#n-all").onclick = () => { N.region = {}; redo(); };
  const made = {};
  for (const a of news) made[a.press] = (made[a.press] || 0) + 1;
  for (const p of N.press) made[p] ??= 0;
  const names = Object.keys(made).sort((x, y) => made[y] - made[x] || x.localeCompare(y, "ko")), FEW = 16;
  $("#n-press-more").hidden = names.length <= FEW;
  $("#n-press-more").textContent = pressAll ? "접기" : `언론사 ${names.length}곳 모두 보기`;
  $("#n-press-more").onclick = () => { pressAll = !pressAll; newsFilters(); };
  $("#n-press").replaceChildren(...names.filter((p, i) => pressAll || i < FEW || N.press.includes(p)).map((p) =>
    chip(p, N.press.includes(p), () => { N.press = N.press.includes(p) ? N.press.filter((x) => x !== p) : [...N.press, p]; redo(); }, el("small", {}, made[p]))));
  $("#n-press-all").onclick = () => { N.press = []; redo(); };
}
async function loadNews() { const j = await api("/api/news"); news = j.news; newsTop = j.top; newsPolicy = j.policy; newsSupply = j.supply; policies = j.policies; topics = j.topics; offices = j.offices; newsNow = j.now; newsDays = j.days; const first = !rules; rules = j.rules; if (first && today && view === "board") { fitFill(); render(); } newsFilters(); renderTop(); renderNews(); renderDash(); renderPolicy(); }

/* ---------- 정책 ---------- */
const G = { topic: [], from: "", ...JSON.parse(localStorage.getItem("policy1") || "{}") }; // from: "" 전체, "gov" 정부 발표, "press" 언론 기사
const isGov = (a) => offices.includes(a.press);
let rules = null, ruleBusy = false, ruleAt = null;
const R = { sido: "서울", city: "", gu: "", loan: "bank", buyer: "none", price: "10", ...JSON.parse(localStorage.getItem("rules1") || "{}") };
const mine = { income: "", rate: "4.5" }; // 소득은 이 기기에 저장하지 않는다
const ZONE = { reg: "규제지역", cap: "수도권 비규제지역", etc: "지방 비규제지역" };
/** 규제지역이면 reg, 시 안에서 일부 구만 규제지역이면 part */
function zoneOf(sido, city, gu) {
  const hits = rules.zones.filter((z) => z[0] === sido && (!z[1] || z[1] === city));
  if (hits.some((z) => !z[2] || z[2] === gu)) return "reg";
  if (!gu && (hits.length || (!city && rules.zones.some((z) => z[0] === sido)))) return "part";
  return ["서울", "경기", "인천"].includes(sido) ? "cap" : "etc";
}
const eok = (n) => { const man = Math.round(n * 1e4), e = Math.floor(man / 1e4), r = man % 1e4; return man ? [e && `${e.toLocaleString()}억`, r && `${r.toLocaleString()}만`].filter(Boolean).join(" ") + "원" : "0원"; };
const source = (keys) => el("p", { class: "src" }, "근거: ", keys.flatMap((k, i) => [i ? ", " : "", link(rules.src[k][1], rules.src[k][0])]));
/** 대출 종류·지역·구입자에 맞는 LTV. null 은 정해진 비율 없음, undefined 는 받을 수 없는 대출 */
function ltvOf(l, where, buyer) {
  if (l.ltv === "table") return rules.ltv[buyer][where];
  if (l.ltv === "office") return rules.ltv.office[where];
  if (buyer === "multi" || (l.only && l.only !== buyer)) return undefined;
  if (l.ltv_reg && where === "reg" && !["first", "real"].includes(buyer)) return l.ltv_reg;
  if (l.ltv_near && where !== "etc") return l.ltv_near;
  return l.ltv_first && buyer === "first" && where === "etc" ? l.ltv_first : l.ltv;
}
function dtiOf(l, where, buyer) {
  const easy = ["first", "real"].includes(buyer);
  if (l.dti === "table") return where === "etc" ? null : easy ? rules.dti.first : rules.dti[where];
  return l.dti_reg && where === "reg" && !easy ? l.dti_reg : l.dti;
}
const dsrOf = (l) => (l.dsr ? rules.dsr[l.dsr] : null);
/** 금액 상한(억). 집값에 따라 다르거나 없을 수 있다 */
function maxOf(l, where, buyer, price) {
  if (l.max === "caps") return where === "etc" ? null : rules.caps.find(([t]) => t === null || price <= t)[1];
  if (l.id === "move" && where === "etc") return null;
  return buyer === "first" && l.max_first ? l.max_first : l.max;
}
/** 넣은 연 소득(만원). 비어 있으면 null, 0 은 소득 없음 */
const incomeNow = () => (mine.income === "" || mine.income === null || !(Number(mine.income) >= 0) ? null : Number(mine.income));
const manText = (m) => won(m).replace(/원$/, "원");
/** 서민·실수요자는 집값과 소득 조건을 넘으면 무주택 기준으로 본다 */
const buyerFor = (buyer, p, income) => (buyer === "real" && (p > rules.real.price || (income !== null && income > rules.real.income)) ? "none" : buyer);
/** 이 대출을 받을 수 없는 까닭. 받을 수 있으면 "" */
function barred(l, where, buyer, p, size, income) {
  if (ltvOf(l, where, buyer) === undefined) return "고른 구입자 조건으로는 받을 수 없습니다";
  if (l.price && p > l.price) return `${l.price}억원 이하 집에만 받을 수 있습니다`;
  if (l.src.includes("fund") && +size > 85) return "전용 85㎡ 이하 집에만 받을 수 있습니다";
  const top = l.income_max || (buyer === "first" && l.income_first) || l.income;
  if (top && income !== null && income > top) {
    if (l.income_one && (config?.people || []).some((x) => x.own_income > 0 && x.own_income * 12 <= l.income_one)) return "";
    return `부부 연소득이 ${manText(top)} 이하여야 받을 수 있습니다`;
  }
  return "";
}
/** 받을 수는 있지만 조건이 더 붙는 경우의 안내 */
function onlyIf(l, buyer, income) {
  const base = (buyer === "first" && l.income_first) || l.income;
  return base && l.who && income !== null && income > base && income <= l.income_max ? `연 소득이 ${manText(base)}을 넘으면 ${l.who}만 받을 수 있습니다.` : "";
}
/** 해마다 갚을 수 있는 돈(만원)으로 빌릴 수 있는 원금(억). 원리금균등 30년 */
const byPay = (year, rate) => { const r = rate / 1200, n = 360; return (year / 12) * (r ? (1 - (1 + r) ** -n) / r : n) / 1e4; };
/** 집값 p(억)에 걸리는 대출 한도들 [억, 이유]. income 은 연 소득(만원, 모르면 null), debt 는 한 해에 이미 갚고 있는 돈(만원) */
function limitsOf(l, where, buyer, p, income, r, debt = 0) {
  const rate = ltvOf(l, where, buyer), dti = dtiOf(l, where, buyer), dsr = dsrOf(l), top = maxOf(l, where, buyer, p), known = income !== null && r > 0 && r < 30;
  return [
    [p * rate / 100, `집값의 ${rate}%`], top !== null && [top, `금액 상한 ${top}억원에 걸림`],
    known && dsr !== null && [byPay(Math.max(0, income * dsr / 100 - debt), r + rules.stress[where]), `소득에 따른 DSR ${dsr}%에 걸림`],
    known && dti !== null && [byPay(Math.max(0, income * dti / 100 - debt), r), `소득에 따른 DTI ${dti}%에 걸림`]].filter(Boolean);
}
const lowest = (list) => list.reduce((a, b) => (b[0] < a[0] ? b : a));

/* ---------- 내 예산으로 살 수 있는 지역 ---------- */
const FIT = { cash: null, debt: null }; // 이번 화면에서만 쓰는 값. 저장은 내 정보에서 한다
const B = { size: "84", area: "", sort: "", ...JSON.parse(localStorage.getItem("fit1") || "{}") };
const HOMELOANS = ["bank", "second", "hf", "didim", "didim2", "wed", "baby"], METRO = ["서울", "경기", "인천"];
let prices1 = null;
/** 1주택 기준 취득세(지방교육세·농어촌특별세 포함)와 중개보수 상한(부가세 별도). 억 단위 */
function costOf(p, size) {
  const t = p <= 6 ? 1 : p <= 9 ? p * 2 / 3 - 3 : 3, fee = p < 0.5 ? Math.min(p * 0.006, 0.0025) : p < 2 ? Math.min(p * 0.005, 0.008) : p < 9 ? p * 0.004 : p < 12 ? p * 0.005 : p < 15 ? p * 0.006 : p * 0.007;
  return p * (t * 1.1 + (+size > 85 ? 0.2 : 0)) / 100 + fee;
}
/** 이 값의 집을 살 때 필요한 돈. 받을 수 없는 대출이면 대출 0 */
function planOf(l, where, p, size) {
  const income = incomeNow(), buyer = buyerFor(R.buyer, p, income), rate = ltvOf(l, where, buyer), no = rate === 0 ? "추가로 집을 살 때는 대출 금지" : rate === null ? "정해진 비율이 없어 대출 없이 계산" : barred(l, where, buyer, p, size, income);
  const [loan, why] = no ? [0, no] : lowest(limitsOf(l, where, buyer, p, income, Number(mine.rate), Number(FIT.debt) * 12));
  return { loan, why, cost: costOf(p, size), need: p - loan + costOf(p, size) };
}
/** 예산 계산에 쓰는 대출. 정책 탭에서 고른 것이 집 살 때 쓰는 대출이 아니면 은행 대출 */
const fitLoan = () => rules.loans.find((l) => l.id === R.loan && HOMELOANS.includes(l.id)) || rules.loans.find((l) => l.id === "bank");
/** 일부만 규제지역이면 더 빡빡한 규제지역 기준으로 본다 */
const zoneAt = (s, c = "", g = "") => { const z = zoneOf(s, c, g); return z === "part" ? "reg" : z; };
/** 공고의 주택형마다 내 예산과 견준 남는 돈(억). 셈할 수 없으면 null */
function budgetOf(n) {
  if (!rules || !config || n.status === "마감" || !/분양$|무순위/.test(n.kind) || n.price_label === "임대보증금") return null;
  fitFill();
  if (FIT.cash === "" || !(Number(FIT.cash) >= 0)) return null;
  const list = n.units.filter((u) => u.price && u.area), [c = "", g = ""] = (n.places[0] || "").split(" ");
  if (!list.length) return null;
  const l = fitLoan(), z = hot(n) ? "reg" : zoneAt(n.sido, c, g);
  return list.map((u) => Number(FIT.cash) / 1e4 - planOf(l, z, u.price / 1e4, u.area).need);
}
function budgetText(n) {
  const b = budgetOf(n); if (!b) return null;
  const ok = b.filter((x) => x >= 0).length, best = Math.max(...b);
  return ok ? el("b", { class: "fit-yes" }, ok === b.length ? "내 예산 안" : `내 예산 안 ${ok}/${b.length}개 주택형`) : el("b", { class: "fit-no" }, `예산보다 약 ${shortEok(-best)} 부족`);
}
const shortEok = (x) => (x >= 1 ? `${Math.ceil(x * 10) / 10}억원` : `${(Math.ceil(x * 100) * 100).toLocaleString()}만원`);
const budgetNote = (n) => budgetOf(n) && el("p", { class: "hint" }, `예산은 보유 현금에 ${fitLoan().name}을 최대로 더하고 취득세를 뺀 어림값입니다. 계약금·중도금을 내는 시기와 옵션 비용은 넣지 않았습니다. 조건은 정책 탭 맨 위에서 바꿀 수 있습니다.`);
/** 비어 있는 칸을 내 정보로 채운다. 사용자가 고친 값은 건드리지 않는다 */
function fitFill() {
  const ps = config?.people || [], sum = (k) => { const v = ps.map((p) => p[k]).filter((x) => Number.isFinite(x)); return v.length ? v.reduce((a, b) => a + b, 0) : ""; };
  FIT.cash ??= sum("cash"); FIT.debt ??= sum("debt");
  if (mine.income === "" && !mine.typed) { const home = sum("income") === "" ? null : Math.max(...ps.map((p) => p.income || 0)), each = sum("own_income"), all1 = ps.every((p) => Number.isFinite(p.income) || Number.isFinite(p.own_income)); if ((all1 || home > 0 || each > 0) && (home !== null || each !== "")) mine.income = String(Math.max(home || 0, each || 0) * 12); }
  const first = ps.map((p) => p.first).filter((x) => x === true || x === false); // 구입자를 직접 고르지 않았으면 내 정보의 생애최초 여부를 따른다
  if (!R.chosen) R.buyer = first.length && first.every(Boolean) ? "first" : R.buyer === "first" ? "none" : R.buyer;
}
async function loadFit() { prices1 = (await api("/api/market")).regions; if (rules) renderFit(); }
function renderFit() {
  $("#p-fit").hidden = !rules || !prices1;
  if (!rules || !prices1) return;
  fitFill();
  const keep = () => localStorage.setItem("fit1", JSON.stringify(B)), works = goers(), live = (config?.people || []).map((p) => p.sido).filter(Boolean);
  const loans = rules.loans.filter((l) => HOMELOANS.includes(l.id)), loanId = loans.some((l) => l.id === R.loan) ? R.loan : "bank";
  const areas = [["전국", "전국"], ["수도권", "수도권"], ...SIDOS.filter((s) => s !== "전국").map((s) => [s, s])], home = !live.length || live.some((s) => METRO.includes(s)) ? "수도권" : { 광주: "광주·전남", 전남: "광주·전남" }[live[0]] || live[0];
  const where = areas.some(([k]) => k === B.area) ? B.area : home, sorts = [...(works.length ? [["near", "직장에서 가까운 순"]] : []), ["high", "예산 안에서 비싼 순"], ["left", "현금이 많이 남는 순"]], sort = sorts.some(([k]) => k === B.sort) ? B.sort : sorts[0][0];
  const pick = (label, id, value, list, set) => { const s = el("select", { id, onchange: (e) => { set(e.target.value); renderFit(); $("#" + id)?.focus(); } }, list.map(([v, t]) => el("option", { value: v }, t))); s.value = value; return el("label", {}, label, s); };
  const num = (label, id, value, step, set) => el("label", {}, label, el("input", { id, type: "number", min: "0", step, inputmode: "decimal", value: value ?? "", oninput: (e) => { set(e.target.value); answer(); } }));
  const both = (k) => (v) => { R[k] = v; if (k === "buyer") R.chosen = true; renderFind(); };
  $("#fit-in").replaceChildren(
    num("보유 현금(만원)", "fit-cash", FIT.cash, "100", (v) => { FIT.cash = v; }), num("연 소득 합계(만원)", "fit-income", mine.income, "100", (v) => { mine.income = v; mine.typed = true; if ($("#r-income")) renderFind(); }),
    num("매달 갚는 빚(만원)", "fit-debt", FIT.debt, "10", (v) => { FIT.debt = v; }), num("예상 금리(%)", "fit-rate", mine.rate, "0.1", (v) => { mine.rate = v; if ($("#r-rate")) renderFind(); }),
    pick("구입자", "fit-buyer", R.buyer, rules.buyers, both("buyer")), pick("대출 종류", "fit-loan", loanId, loans.map((l) => [l.id, l.name]), both("loan")),
    pick("전용면적", "fit-size", B.size, [["59", "59㎡"], ["84", "84㎡"], ["114", "114㎡"]], (v) => { B.size = v; keep(); }), pick("찾을 지역", "fit-area", where, areas, (v) => { B.area = v; keep(); }), pick("순서", "fit-sort", sort, sorts, (v) => { B.sort = v; keep(); }));
  const answer = () => {
    const l = loans.find((x) => x.id === loanId), cash = Number(FIT.cash) / 1e4, r = Number(mine.rate), income = incomeNow(), stop = barred(l, "cap", R.buyer, 0, B.size, income), more = onlyIf(l, R.buyer, income);
    if (FIT.cash === "" || !(cash >= 0)) return $("#fit-out").replaceChildren(el("p", { class: "nudge" }, "보유 현금을 넣으면 살 수 있는 지역이 나옵니다. ‘내 정보’에 저장해 두면 다음부터 저절로 채워집니다."));
    const most = Object.fromEntries(Object.keys(ZONE).map((z) => { let best = 0; for (let p = 10; p <= 10000; p += 5) if (planOf(l, z, p / 100, B.size).need <= cash) best = p / 100; return [z, best]; }));
    const rows = [], few = [];
    for (const [k, v] of Object.entries(prices1)) {
      const [s, n] = k.split("|"), m = v.mid?.[B.size];
      if (where !== "전국" && (where === "수도권" ? !METRO.includes(s) : s !== where)) continue;
      if (!m || m[1] < 5) { few.push(k); continue; }
      const got = zoneOf(s, n === s ? "" : n, ""), z = got === "part" ? "reg" : got, p = m[0] / 1e4, x = planOf(l, z, p, B.size); // 일부만 규제지역이면 더 빡빡한 규제지역 기준으로 본다
      const far = v.c && works.length ? works.map((w) => { const f = Math.PI / 180, a = Math.sin((w.lat - v.c[0]) * f / 2) ** 2 + Math.cos(w.lat * f) * Math.cos(v.c[0] * f) * Math.sin((w.lon - v.c[1]) * f / 2) ** 2; return Math.round(12742 * Math.asin(Math.sqrt(a))); }) : [];
      rows.push({ k, s, n, z, part: got === "part", p, count: m[1], ...x, left: cash - x.need, far, sum: far.reduce((a, b) => a + b, 0) });
    }
    const ok = rows.filter((x) => x.left >= 0).sort((a, b) => (sort === "near" ? a.sum - b.sum || b.p - a.p : sort === "left" ? b.left - a.left : b.p - a.p)), list = ok.slice(0, 5);
    const near = !ok.length && [...rows].sort((a, b) => b.left - a.left)[0], pay = (loan) => { const i = r / 1200; return loan * 1e4 * (i ? i / (1 - (1 + i) ** -360) : 1 / 360); };
    const cell = (label, value, note) => el("span", {}, el("small", {}, label), el("strong", {}, value), note && el("small", {}, note));
    $("#fit-out").replaceChildren(...[
      stop && el("p", { class: "nudge" }, el("b", {}, `${l.name}: ${stop}.`), " 그래서 대출 없이 계산했습니다. 다른 대출을 골라 보세요."),
      !stop && income === 0 && el("p", { class: "nudge" }, "연 소득이 0원이라 소득으로 갚을 수 있는 대출이 없는 것으로 계산했습니다."),
      !stop && more && el("p", { class: "nudge" }, more),
      R.buyer === "real" && income !== null && income > rules.real.income && el("p", { class: "nudge" }, "연 소득이 9천만원을 넘어 서민·실수요자 대신 무주택 기준으로 계산했습니다."),
      el("dl", { class: "fit-max" }, Object.entries(most).map(([z, p]) => el("div", {}, el("dt", {}, ZONE[z]), el("dd", {}, p >= 100 ? "100억 이상" : p ? eok(p).replace("만원", "만") : "없음"), el("small", {}, !p || p >= 100 ? "" : planOf(l, z, p, B.size).loan > 0 ? `대출 ${shortWon(planOf(l, z, p, B.size).loan * 1e4)}` : "대출 없이")))),
      el("p", { class: "memo" }, `위는 내 조건으로 살 수 있는 가장 비싼 집값입니다. ${where}에서 전용 ${B.size}㎡ 중간 가격이 예산 안인 곳은 ${rows.length}곳 가운데 `, el("b", {}, `${ok.length}곳`), "입니다."),
      list.length > 0 && el("ol", { class: "fit-list" }, list.map((x, i) => el("li", {}, el("button", { type: "button", onclick: () => { show("market"); stateText(); goto(x.s, x.k); scrollTo(0, 0); } }, el("b", {}, i + 1),
        el("span", { class: "fit-name" }, el("b", {}, x.s === x.n ? x.s : `${x.s} ${x.n}`), " ", el("span", { class: "ztag " + (x.z === "reg" ? "hot" : "free") }, x.part ? "일부 규제지역" : x.z === "reg" ? "규제지역" : "비규제지역"), x.far.length > 0 && el("small", {}, works.map((w, j) => `${w.who} 직장 ${x.far[j]}km`).join(" · "))),
        cell("중간 가격", eok(Math.round(x.p * 100) / 100), `1년 ${x.count.toLocaleString()}건`), cell("최대 대출", x.loan > 0 ? eok(Math.floor(x.loan * 100) / 100) : "없음", x.loan > 0 && r > 0 ? `매달 약 ${Math.round(pay(x.loan)).toLocaleString()}만원` : x.why),
        cell("필요한 내 돈", eok(Math.ceil(x.need * 100) / 100), "세금·중개비 포함"), cell("남는 현금", eok(Math.floor(x.left * 100) / 100)))))),
      !list.length && el("p", { class: "nudge" }, near ? `지금 조건으로는 중간 가격의 집을 살 수 있는 곳이 없습니다. 가장 가까운 곳은 ${near.s === near.n ? near.s : `${near.s} ${near.n}`}이고 ${eok(Math.ceil(-near.left * 100) / 100)}이 모자랍니다. 지역을 넓히거나 더 작은 면적을 골라 보세요.` : "이 지역에는 견줄 거래가 모자랍니다."),
      el("p", { class: "memo" }, [l.price && !stop && `${l.price}억원이 넘는 집은 이 대출 없이 계산했습니다.`, R.buyer === "real" && "8억원이 넘는 집은 무주택 기준으로 계산했습니다.", income === null && "연 소득이 비어 있어 소득에 따른 대출 한도(DSR·DTI)는 빼고 계산했습니다. 실제 대출은 더 적을 수 있습니다.", l.note, R.buyer === "multi" ? "다주택자 취득세 중과는 넣지 않았습니다. 실제 세금은 훨씬 많을 수 있습니다." : ""].filter(Boolean).join(" ")),
      el("details", { class: "cite" }, el("summary", {}, "계산 방법과 주의할 점"), el("ul", {}, [
        "중간 가격은 최근 1년 실거래(국토교통부)를 비싼 순으로 세웠을 때 가운데 값입니다. 같은 지역에도 더 싸거나 비싼 단지가 있습니다.",
        "대출은 최대로 받고 30년 동안 나눠 갚는 것으로 봤습니다. 실제 한도는 은행 심사로 정해집니다.",
        "필요한 내 돈에는 1주택 기준 취득세와 중개보수 상한을 더했습니다. 이사비·수리비·중개보수 부가세는 뺐습니다.",
        "일부 구만 규제지역인 시는 더 엄격한 규제지역 기준으로 계산했습니다. 직장까지는 지역 가운데에서 잰 직선거리입니다.",
        "대출이 금지되거나, 집값·면적 조건에 맞지 않거나, 은행마다 비율이 다른 경우(지방 다주택)는 대출 없이 계산했습니다.",
        few.length > 0 && `이 면적의 1년 거래가 5건이 안 되는 ${few.length}곳은 뺐습니다.`].filter(Boolean).map((t) => el("li", {}, t)))),
      el("p", { class: "memo" }, el("b", {}, "예산으로만 고른 참고 목록입니다. 집값 전망이나 매수 권유가 아닙니다.")),
    ].filter(Boolean));
  };
  answer();
}
$("#fit-info").onclick = () => $("#open-config").click();
/** 고른 지역·대출·구입자·집값에 맞는 기준 */
function renderFind() {
  localStorage.setItem("rules1", JSON.stringify(R));
  const cities = TREE[R.sido] || [], gus = GU[R.city] || [], buy = rules.loans.filter((l) => l.kind === "buy");
  if (!cities.includes(R.city)) R.city = "";
  if (!gus.includes(R.gu)) R.gu = "";
  if (!buy.some((l) => l.id === R.loan)) R.loan = "bank";
  const pick = (label, key, list) => { const s = el("select", { onchange: (e) => { R[key] = e.target.value; if (key === "buyer") R.chosen = true; if (key === "sido") R.city = R.gu = ""; if (key === "city") R.gu = ""; renderFind(); renderFit(); $(`#r-${key}`)?.focus(); }, id: `r-${key}` }, list.map(([v, t]) => el("option", { value: v }, t))); s.value = R[key]; return el("label", {}, label, s); };
  const num = (label, id, value, step, set) => el("label", {}, label, el("input", { id, type: "number", min: "0", step, inputmode: "decimal", value, oninput: (e) => { set(e.target.value); answer(); } }));
  $("#r-find").replaceChildren(...[
    pick("시·도", "sido", SIDOS.filter((s) => s !== "전국").map((s) => [s, s])),
    cities.length > 0 && pick("시·군·구", "city", [["", "선택 안 함"], ...cities.map((c) => [c, c])]),
    gus.length > 0 && pick("구", "gu", [["", "선택 안 함"], ...gus.map((c) => [c, c])]),
    pick("대출 종류", "loan", buy.map((l) => [l.id, l.name])), pick("구입자", "buyer", rules.buyers),
    num("집값(억원)", "r-price", R.price, "0.1", (v) => { R.price = v; localStorage.setItem("rules1", JSON.stringify(R)); }),
    num("연 소득(만원)", "r-income", mine.income, "100", (v) => { mine.income = v; mine.typed = true; renderFit(); }), num("예상 금리(%)", "r-rate", mine.rate, "0.1", (v) => { mine.rate = v; renderFit(); })].filter(Boolean));
  const answer = () => {
    const where = zoneOf(R.sido, R.city, R.gu), name = [R.sido, R.city, R.gu].filter(Boolean).join(" "), l = buy.find((x) => x.id === R.loan);
    if (where === "part") return $("#r-answer").replaceChildren(el("p", { class: "nudge" }, `${name}에는 규제지역과 아닌 곳이 섞여 있습니다. ${gus.length ? "구" : "시·군·구"}까지 골라 주세요.`));
    const p = Number(R.price), ok = p > 0 && p <= 500, income = incomeNow(), buyer = buyerFor(R.buyer, ok ? p : 0, income), rate = ltvOf(l, where, buyer), dti = dtiOf(l, where, buyer), dsr = dsrOf(l), stop = barred(l, where, buyer, ok ? p : 0, 0, income);
    if (stop) return $("#r-answer").replaceChildren(el("p", { class: "nudge" }, el("b", {}, `${l.name}: ${stop}.`), ` ${l.note}`));
    const r = Number(mine.rate), known = income !== null && r > 0 && r < 30, stress = dsr === null ? 0 : rules.stress[where];
    const [max, why] = ok && rate !== null ? lowest(limitsOf(l, where, buyer, p, income, r)) : [null, ok ? "정부가 정한 비율 없음" : "집값을 넣어 주세요"];
    const cell = (label, value, note) => el("div", {}, el("dt", {}, label), el("dd", {}, value, note && el("small", {}, note)));
    const bar = max !== null && el("i"); if (bar) bar.style.width = `${Math.min(100, max / p * 100)}%`;
    $("#r-answer").replaceChildren(el("div", { class: "verdict" },
      el("div", { class: "v-main" }, el("p", {}, el("b", { class: "ztag " + (where === "reg" ? "hot" : "free") }, ZONE[where]), ` ${name}`),
        el("div", { class: "v-nums" }, el("div", {}, "최대 대출", el("strong", {}, max === null ? "-" : eok(max))), el("div", {}, "필요한 내 돈", el("strong", {}, max === null ? "-" : eok(p - max)))),
        bar && el("div", { class: "ratio", role: "img", "aria-label": `집값 가운데 대출 ${Math.round(max / p * 100)}%` }, bar),
        el("p", {}, rate === 0 ? "추가로 집을 살 때는 대출 금지" : max === null ? why : `${why}. 세금은 뺀 금액`)),
      el("dl", { class: "v-grid" },
        cell("LTV", rate === null ? "금융회사 기준" : rate ? `${rate}%` : "금지", "집값 대비 대출"),
        cell("DSR", dsr === null ? "적용 안 함" : `${dsr}%`, dsr === null ? "소득 대비 모든 대출" : `스트레스 금리 +${stress}%p`),
        cell("DTI", dti === null ? "기준 없음" : `${dti}%`, "소득 대비 상환액"),
        cell("전매제한", where === "reg" ? "3년" : where === "cap" ? "6개월~3년" : "없음~1년", where === "reg" ? "" : where === "cap" ? "공공택지 3년" : "공공택지 1년"),
        cell("1순위 통장", where === "reg" ? "2년" : where === "cap" ? "1년" : "6개월", where === "reg" ? "세대주만" : ""),
        cell("재당첨 제한", where === "reg" ? "10년" : "없음", where === "reg" ? "" : "분양가상한제는 10년"))),
      el("p", { class: "memo" }, [l.note, dsr !== null || dti !== null ? known ? "소득 한도는 다른 빚 없이 30년 나눠 갚는 경우의 어림값입니다." : "연 소득을 넣으면 소득에 따른 한도까지 계산합니다." : "",
        onlyIf(l, buyer, income), R.buyer === "real" ? `서민·실수요자는 부부 연소득 9천만원 이하, 8억원 이하 주택, 무주택 세대주를 모두 갖춰야 합니다.${buyer === "none" ? " 넣은 값이 조건을 넘어 무주택 기준으로 계산했습니다." : ""}` : ""].filter(Boolean).join(" ")));
  };
  answer(); renderTab();
}
/** 아래쪽 자세한 표는 한 번에 한 묶음만 보여 준다. 대출 표는 위에서 고른 지역·구입자·집값에 맞춘 값이다 */
function renderTab() {
  const now = newsNow.slice(0, 10), full = (d) => `${d.slice(0, 4)}년 ${md0(d)}`, next = rules.next.filter((n) => n.date >= now), Z = ["reg", "cap", "etc"];
  const tabs = { buy: "구입 대출", rent: "전세 대출", zone: "규제지역", ltv: "LTV·한도", rule: "청약·전매·세금", next: `예정 ${next.length}` };
  if (!tabs[R.tab]) R.tab = "buy";
  $("#r-tabs").replaceChildren(...Object.entries(tabs).map(([k, v]) => el("button", { type: "button", "aria-pressed": String(R.tab === k), onclick: () => { R.tab = k; localStorage.setItem("rules1", JSON.stringify(R)); renderTab(); } }, v)));
  const cites = (keys) => el("details", { class: "cite" }, el("summary", {}, "근거 원문"), source([...new Set(keys)]));
  const facts = (list) => el("ul", { class: "plain facts" }, list.map(([a, v, note]) => el("li", {}, el("span", {}, a, note && el("small", {}, note)), el("b", {}, v))));
  const box = (title, ...kids) => el("section", { class: "rule" }, el("h3", {}, title), kids), pct = (v) => (v === null ? "은행별" : v ? `${v}%` : "금지");
  const loans = (kind) => {
    const list = rules.loans.filter((l) => l.kind === kind), got = zoneOf(R.sido, R.city, R.gu), where = got === "part" ? "reg" : got, p = Number(R.price), rent = kind === "rent", income = incomeNow(), buyer = buyerFor(R.buyer, p, income);
    const rows = list.map((l) => {
      const rate = rent ? 1 : ltvOf(l, where, buyer), stop = rent ? "" : barred(l, where, buyer, p, 0, income), no = stop || (rate === 0 ? "대출 금지" : "");
      const max = rent ? (where === "etc" && l.max_etc) || l.max : maxOf(l, where, buyer, p > 0 ? p : 1), dsr = dsrOf(l), dti = rent ? null : dtiOf(l, where, buyer);
      const name = el("th", { scope: "row" }, el("details", {}, el("summary", {}, l.name), el("p", {}, [l.note, l.price && `${l.price}억원 이하 집에 받을 수 있습니다.`].filter(Boolean).join(" "))));
      return [Boolean(no), el("tr", { class: !rent && l.id === R.loan ? "picked" : "" }, name, no ? el("td", { colspan: 5, class: "no" }, no) : [
        el("td", {}, el("b", {}, rent ? l.part.replace("보증금의 ", "") : pct(rate))),
        !rent && [el("td", {}, dsr === null ? "없음" : `${dsr}%`), el("td", { class: "dti" }, dti === null ? "없음" : `${dti}%`)],
        el("td", {}, max === null || max === undefined ? "없음" : eok(max)), el("td", {}, l.rate || "은행별")])];
    });
    const yes = rows.filter((x) => !x[0]).map((x) => x[1]), nope = rows.filter((x) => x[0]).map((x) => x[1]);
    const who = rules.buyers.find(([k]) => k === R.buyer)[1].replace(/\(.*/, "");
    return [el("p", { class: "memo" }, `${[R.sido, R.city, R.gu].filter(Boolean).join(" ")}(${ZONE[where]})${rent ? "" : ` · ${who}${p > 0 ? ` · 집값 ${p}억원` : ""}`} 기준. 이름을 누르면 조건이 나옵니다.`),
      el("table", { class: "loans" }, el("thead", {}, el("tr", {}, (rent ? ["대출", "보증금 대비", "최대 금액", "금리"] : ["대출", "LTV", "DSR", "DTI", "금액 상한", "금리"]).map((x) => el("th", { scope: "col", class: x === "DTI" ? "dti" : "" }, x)))), el("tbody", {}, yes)),
      nope.length > 0 && el("details", { class: "nope" }, el("summary", {}, `지금 조건으로는 받을 수 없는 대출 ${nope.length}개`), el("table", { class: "loans" }, el("tbody", {}, nope))),
      cites(list.flatMap((l) => l.src))];
  };
  const show = { buy: () => loans("buy"), rent: () => loans("rent"),
    zone: () => {
      const by = {}; for (const [s, c, g] of rules.zones) ((by[s] ??= {})[c || ""] ??= []).push(g);
      return [el("p", { class: "memo" }, "투기과열지구와 조정대상지역이 같습니다. 아래에 없는 곳은 비규제지역입니다."),
        Object.entries(by).map(([s, cs]) => el("div", { class: "zones" }, el("b", {}, s), Object.entries(cs).map(([c, g]) => el("span", {}, c ? `${c}${g.some(Boolean) ? " " + g.map((x) => x.replace(/구$/, "")).join("·") : ""}` : s === "서울" ? "25개 구 전체" : "전체")))),
        box("토지거래허가구역", facts(rules.permit.map(([a, d]) => [a, `${full(d)}까지`, d < now && "기간이 끝났습니다. 새 발표를 확인해 주세요."]))), cites(["zone"])];
    },
    ltv: () => [el("div", { class: "rule-grid" },
      box("은행 주택담보대출 LTV", el("table", { class: "ltv" }, el("thead", {}, el("tr", {}, ["구입자", "규제", "수도권", "지방"].map((x) => el("th", { scope: "col" }, x)))),
        el("tbody", {}, rules.buyers.map(([k, name]) => el("tr", {}, el("th", { scope: "row" }, name), Z.map((z) => el("td", {}, el("b", {}, pct(rules.ltv[k][z]))))))))),
      box("집값별 대출 금액 상한", facts(rules.caps.map(([p, c], i) => [p === null ? `${rules.caps[i - 1][0]}억원 초과` : i ? `${rules.caps[i - 1][0]}억~${p}억원` : `${p}억원 이하`, `${c}억원`])), el("p", {}, "수도권과 규제지역에서 집을 살 때 적용합니다.")),
      box("DSR에 더하는 스트레스 금리", facts([["수도권·규제지역", `+${rules.stress.cap}%p`], ["지방", `+${rules.stress.etc}%p`, "2027년 6월까지 낮은 단계"]])),
      rules.tables.filter((t) => t.id === "dsr").map((t) => box(t.title, facts(t.rows)))), cites(["faq", "cap", "stress", "june"])],
    rule: () => { const list = rules.tables.filter((t) => t.id !== "dsr");
      return [el("div", { class: "rule-grid" }, list.map((t) => box(t.title, t.until && t.until < now && el("p", { class: "nudge" }, `${full(t.until)}까지의 기준입니다. 새 기준을 확인해 주세요.`), facts(t.rows)))), cites(list.flatMap((t) => t.src))]; },
    next: () => {
      const gap = (d) => Math.round((new Date(d) - new Date(now)) / 864e5), rel = rules.related.map((u) => policies.find((a) => a.url === u) || news.find((a) => a.url === u)).filter(Boolean).sort(byNew);
      return el("div", { class: "rule-grid" }, box("바뀔 예정", next.length ? el("ul", { class: "plain facts due-list" }, next.map((n) => el("li", {}, el("b", {}, md0(n.date), el("small", {}, `${n.date.slice(0, 4)}년 · ${gap(n.date) ? gap(n.date) + "일 뒤" : "오늘"}`)), el("span", {}, n.text, el("small", {}, n.sure ? link(rules.src[n.src][1], rules.src[n.src][0]) : "언론 보도로만 확인. 공포된 법령은 아직 확인하지 못함"))))) : el("p", {}, "확인된 예정 사항이 없습니다.")),
        box("관련 정부 발표", el("ul", { class: "plain facts due-list" }, rel.slice(0, 6).map((a) => el("li", {}, el("b", {}, md(a.at.slice(0, 10)), el("small", {}, a.press)), el("span", {}, link(a.url, a.title)))))));
    } };
  $("#r-tab").replaceChildren(...[show[R.tab]()].flat(Infinity).filter(Boolean));
}
/** 확인이 끝났거나 진행 중인 상태를 단추 옆에 알린다 */
function ruleState(s) {
  if (!s) return;
  const done = ruleBusy && !s.busy;
  ruleBusy = s.busy; $("#p-update").disabled = s.busy; $("#p-update").textContent = s.busy ? "확인 중" : "수치 업데이트";
  if (s.busy) $("#p-dash-at").textContent = s.step || "확인 중";
  else if (s.error && done) $("#p-dash-at").textContent = s.error;
  if (!s.busy && s.at && s.at !== ruleAt) { const first = ruleAt === null; ruleAt = s.at; if (!first || rules?.at !== s.at) loadNews().catch(() => {}); }
}
async function ruleAct(act, key, x) { await api("/api/rules", { act, key, x: String(x) }).catch((e) => alert(e.message)); await loadNews(); }
$("#p-update").onclick = async () => { ruleState({ busy: true, step: "공식 원문 확인 시작" }); await api("/api/rules", {}).catch(() => {}); clearTimeout(timer); timer = setTimeout(poll, 1000); };
/** 바뀐 값, 확인할 값, 읽은 원문 */
function ruleReport() {
  const show = (v) => (v === null || v === undefined ? "없음" : String(v)), bad = rules.report.filter((r) => r.error), press = rules.report.filter((r) => r.press);
  const recent = rules.log.filter((g) => Date.now() - new Date(g.at) < 30 * 864e5);
  return [
    rules.found.length > 0 && el("div", { class: "nudge" }, el("b", {}, `확인할 변경 ${rules.found.length}건`), el("ul", { class: "plain" }, rules.found.map((f) => el("li", {},
      el("p", {}, el("b", {}, `${f.label}: ${show(f.old)} → ${show(f.new)}`)), el("p", {}, `“${f.quote}” `, link(f.url, f.from)),
      !SHARE && el("p", {}, f.key && el("button", { type: "button", onclick: () => ruleAct("take", f.key, f.new) }, "이 값으로 바꾸기"), " ", el("button", { type: "button", onclick: () => ruleAct("drop", f.key, f.new) }, f.key ? "바꾸지 않기" : "확인함")))))),
    recent.length > 0 && el("div", { class: "fresh" }, el("b", {}, `최근 바뀐 값 ${recent.length}건`), el("ul", { class: "plain" }, recent.map((g) => el("li", {},
      `${md(g.at.slice(0, 10))} ${g.label}: ${show(g.old)} → `, el("b", {}, show(g.new)), " ", link(g.url, g.from), " ", !SHARE && el("button", { type: "button", class: "text", onclick: () => ruleAct("undo", g.key, g.at) }, "되돌리기"))))),
    el("div", { class: "find", id: "r-find" }), el("div", { id: "r-answer", "aria-live": "polite" }),
    el("div", { class: "seg r-tabs", id: "r-tabs", role: "group", "aria-label": "자세한 기준" }), el("div", { id: "r-tab" }),
    rules.report.length > 0 && el("details", { class: "read" }, el("summary", {}, `공식 원문 ${rules.report.length}곳 가운데 ${rules.report.length - bad.length}곳 다시 읽음${bad.length ? `. ${bad.length}곳은 전에 확인한 값` : ""}`),
      el("ul", { class: "plain facts" }, rules.report.map((r) => el("li", {}, el("span", {}, link(r.url, r.name)), el("b", {}, r.error || (r.press ? "새 발표 읽음" : r.changed ? `${r.changed}건 바뀜` : `${r.n}개 값 그대로`))))),
      el("p", {}, "보금자리론, 집값별 금액 상한, 스트레스 금리, 규제지역은 값만 따로 싣는 공식 페이지가 없어 새 정부 발표에서 찾습니다. 세금 예정 내용과 대출 설명 글은 저절로 바뀌지 않습니다.")),
  ];
}
/** 정책 탭 맨 위: 규제·대출 기준. 값은 서버의 rules.py 와 data/rules.json 에 있다. */
function renderDash() {
  $("#p-dash").hidden = !rules;
  if (!rules) return $("#p-dash-body").replaceChildren();
  const open = $(".read")?.open;
  const full = (d) => `${d.slice(0, 4)}년 ${md0(d)}`, related = rules.related.map((u) => policies.find((a) => a.url === u) || news.find((a) => a.url === u)).filter(Boolean).sort(byNew);
  const fresh = related.filter((a) => a.at.slice(0, 10) > rules.checked);
  const seen = rules.report.length, lost = rules.report.filter((r) => r.error).length;
  if (!ruleBusy) $("#p-dash-at").textContent = rules.at ? `${full(rules.checked)} ${rules.at.slice(11, 16)}${lost ? ` · 공식 원문 ${seen}곳 중 ${seen - lost}곳 확인` : " 확인"}` : `${full(rules.checked)}에 확인한 기준`;
  $("#p-dash-body").replaceChildren(...[
    fresh.length > 0 && el("div", { class: "nudge" }, `확인한 날 뒤에 관련 정부 발표가 ${fresh.length}건 나왔습니다. ${SHARE ? "아래 기준에 아직 반영되지 않았을 수 있으니 원문을 확인해 주세요" : "수치 업데이트를 눌러 주세요"}: `, link(fresh[0].url, fresh[0].title)),
    ...ruleReport(),
  ].filter(Boolean));
  if (open && $(".read")) $(".read").open = true;
  fitFill(); renderFind(); loadFit().catch(() => {});
}
function renderPolicy() {
  const redo = () => { policyMore = 50; localStorage.setItem("policy1", JSON.stringify(G)); renderPolicy(); };
  const source = (a, k) => !k || (SHARE ? a.press === k : isGov(a) === (k === "gov")), q = $("#p-text").value.trim().toLowerCase();
  const base = policies.filter((a) => source(a, G.from));
  $("#p-topic").replaceChildren(...topics.map((t) => chip(t, G.topic.includes(t), () => { G.topic = G.topic.includes(t) ? G.topic.filter((x) => x !== t) : [...G.topic, t]; redo(); }, el("small", {}, base.filter((a) => a.topics.includes(t)).length))));
  $("#p-from").replaceChildren(...[["", "전체"], ...(SHARE ? offices.map((o) => [o, o]) : [["gov", "정부 발표"], ["press", "언론 기사"]])].map(([k, name]) => chip(name, G.from === k, () => { G.from = k; redo(); }, el("small", {}, policies.filter((a) => source(a, k)).length))));
  $("#p-all").onclick = () => { G.topic = []; redo(); };
  const list = base.filter((a) => (!G.topic.length || a.topics.some((t) => G.topic.includes(t))) && (!q || `${a.title} ${a.press}`.toLowerCase().includes(q))).sort(byNew), shown = list.slice(0, policyMore);
  const months = [...new Set(shown.map((a) => a.at.slice(0, 7)))];
  $("#p-list").replaceChildren(...[
    el("p", { class: "count" }, el("strong", {}, `${list.length}건`), " 정책 · 최신순"),
    ...months.flatMap((m) => [el("h2", { class: "month" }, `${m.slice(0, 4)}년 ${+m.slice(5)}월`), el("ul", { class: "news" }, shown.filter((a) => a.at.startsWith(m)).map((a) =>
      el("li", {}, el("h2", {}, link(a.url, a.title) || a.title), el("p", {}, el("b", {}, a.press), isGov(a) && el("span", { class: "tag" }, "정부 발표"), el("time", { datetime: a.at }, ago(a.at, isGov(a))), a.topics.map((t) => el("span", {}, t))))))]),
    list.length > shown.length && el("button", { type: "button", onclick: () => { policyMore += 50; renderPolicy(); } }, `더 보기 (${list.length - shown.length}건 남음)`),
    !list.length && el("div", { class: "empty" }, policies.length ? "조건에 맞는 정책이 없습니다. 다른 주제를 고르거나 검색어를 지워 보세요." : "정책 자료를 모으는 중입니다. 1분쯤 뒤에 채워집니다."),
  ].filter(Boolean));
}
$("#p-text").oninput = () => { policyMore = 50; renderPolicy(); };
$("#more-policy").onclick = () => { show("policy"); stateText(); scrollTo(0, 0); };

const VIEWS = ["board", "news", "policy", "market"];
function show(v) {
  view = v; localStorage.setItem("view", v);
  for (const k of VIEWS) $("#" + k).hidden = v !== k;
  for (const k of VIEWS) $("#go-" + k).setAttribute("aria-pressed", String(v === k));
  if (v === "board" && today) render();
  if (v === "market" && today) loadMarket();
}
for (const k of VIEWS) $("#go-" + k).onclick = () => { show(k); stateText(); };
function look(m) {
  mode = m; localStorage.setItem("mode", m);
  $("#f-sort").hidden = m === "cal"; // 달력은 날짜순이라 정렬이 없다
  for (const k of ["cal", "list"]) $("#as-" + k).setAttribute("aria-pressed", String(m === k));
  if (today) render();
}
for (const k of ["cal", "list"]) $("#as-" + k).onclick = () => look(k);
look(mode);
if (SHARE) { // 공유용은 정부 발표만 있어 정책 화면 하나로 합친다
  $("#policy .content").prepend($("#n-top"), $("#n-policy"), $("#n-supply"));
  $("#p-dash .head").append(el("button", { type: "button", onclick: () => $("#n-top").scrollIntoView() }, "발표 TOP 5 보기 ↓"));
  if (view === "news") view = "policy";
  if (G.from === "gov") G.from = "";
}
$("#n-text").oninput = () => { newsMore = 50; renderNews(); };
if (SHARE && !localStorage.getItem("hello1") && !localStorage.getItem("home.people")) $("#hello").hidden = false;
const bye = () => { $("#hello").hidden = true; localStorage.setItem("hello1", "1"); };
$("#hello-close").onclick = bye;
$("#hello-info").onclick = () => { bye(); $("#open-config").click(); };
readLink();
addEventListener("hashchange", () => { readLink(); if (only) { show("board"); $("#list").scrollIntoView(); } else render(); });
show(only ? "board" : view);

/* ---------- 상태 ---------- */
async function load() {
  loadedAt = Date.now();
  const j = await api("/api/notices");
  all = j.notices; dataAt = j.at; today = j.today; to = j.to; if (rules && prices1) setTimeout(renderFit); steps = j.steps; useNaver = j.naver; tripOn = Boolean(j.trips);
  visit(); filters(); render();
}
let timer = 0, status = null, loadedAt = 0, dataAt = null;
/** 위쪽 상태 글은 지금 보는 화면(공고·뉴스)의 수집만 말한다. */
function stateText() {
  if (!status) return;
  if (view === "market") { $("#state").textContent = ""; return; }
  const isNews = view !== "board", helper = /^(ODsay|네이버 지도|단지 위치)/; // 이동시간 계산은 공고 수집 실패가 아니다
  const mine = status.sources.filter((x) => /^(뉴스|정부 발표)/.test(x.name) === isNews && !helper.test(x.name));
  const ok = mine.map((x) => x.ok_at).filter(Boolean).sort().pop() || SHARE && status.at, bad = mine.filter((x) => x.error);
  $("#state").textContent = !isNews && status.busy ? status.step || "수집 중" : ok ? `마지막 수집 ${ok.slice(5, 16).replace("T", " ")}` + (SHARE ? " · 한 시간마다 자동" : "") + (bad.length ? ` · ${bad.length}곳 실패` : "") : "";
}
let ready = false, fails = 0, polling = null, polledAt = 0;
/** 지역 목록과 내 정보. 처음 열 때 받지 못했으면 다음 확인 때 다시 받는다 */
async function boot() {
  if (ready) return;
  const j = await api("/api/regions"); TREE = j.tree; GU = j.gu; cleanRegion(F.region); cleanRegion(N.region);
  await loadConfig(); ready = true;
}
/** 새 파일과 옛 파일이 섞여 화면이 깨졌으면 파일을 새로 받아 한 번만 다시 연다 */
async function heal() {
  try { if (Date.now() - Number(sessionStorage.getItem("heal") || 0) < 6e5) return; sessionStorage.setItem("heal", Date.now()); } catch { return; }
  await Promise.all(["./", ...[...document.querySelectorAll("script[src], link[rel=stylesheet]")].map((x) => x.src || x.href)].map((u) => fetch(u, { cache: "reload" }).catch(() => {})));
  location.reload();
}
function poll() { return polling ||= check().finally(() => { polling = null; }); }
async function check() {
  polledAt = Date.now();
  try {
    if (SHARE && !ready) { await boot(); await load(); if (view === "market") loadMarket(); }
    const s = await api("/api/status");
    status = s; stateText();
    $("#refresh").disabled = s.busy;
    $("#source-list").replaceChildren(table(["출처", "건수", "마지막 성공", "상태"], s.sources.map((x) =>
      [x.name, x.count, x.ok_at ? x.ok_at.slice(5, 16).replace("T", " ") : "-", el("td", { class: "text" + (x.error ? " warn" : "") }, x.error || "정상")])));
    // 메모를 쓰거나 창을 열어 둔 동안에는 목록을 다시 그리지 않는다
    const writing = document.activeElement?.closest(".mine") || $("#config").open || $("#compare").open;
    const nextDay = today && s.today !== today; // 자정이 지나면 D-day 와 달력의 오늘을 바로잡는다
    const due = nextDay || s.at && s.at !== dataAt || wasBusy && !s.busy || s.busy && (!all.length || Date.now() - loadedAt > 30000);
    if (due && !writing) { if (nextDay && day === today) day = month = ""; await load(); }
    wasBusy = s.busy || tripOn || due && Boolean(writing);
    ruleState(s.rules);
    if (s.news && s.news !== newsAt) { await loadNews(); newsAt = s.news; }
    fails = 0;
  } catch (e) {
    fails++; console.error(e); $("#refresh").disabled = false;
    $("#state").textContent = !SHARE ? "서버에 연결할 수 없습니다. 시작.bat 이 실행 중인지 확인해 주세요."
      : !e.net ? `화면을 만드는 중에 오류가 났습니다(${String(e.message).slice(0, 80)})`
      : navigator.onLine === false ? "인터넷이 끊겨 있습니다. 연결되면 저절로 다시 받습니다."
      : `자료 받는 곳에 잠시 연결되지 않습니다(${e.net}). 저절로 다시 시도합니다.` + (all.length ? " 지금 보이는 것은 앞서 받은 자료입니다." : "");
    if (SHARE && !e.net) heal();
  }
  clearTimeout(timer);
  if (!document.body.classList.contains("locked")) timer = setTimeout(poll, ruleBusy ? 1500 : wasBusy ? 3000 : !SHARE ? 30000 : fails ? [5000, 15000, 30000, 60000][Math.min(fails, 4) - 1] : 300000);
}
if (SHARE) { // 화면을 다시 켜거나 인터넷이 돌아오면 기다리지 않고 바로 확인한다
  const wake = () => { if (!document.hidden && (fails || Date.now() - polledAt > 60000)) poll(); };
  document.addEventListener("visibilitychange", wake);
  for (const x of ["online", "pageshow", "focus"]) addEventListener(x, wake);
}

/* ---------- 내 정보 ---------- */
const KEYS = ["naver_id", "naver_secret", "odsay", "myhome"];
const YN = [["", "모름"], ["1", "예"], ["0", "아니오"]];
const FIELDS = [
  ["name", "이름", "text"],
  ["sido", "거주 시·도", ["", "서울", "경기", "인천", "대전", "세종", "충남", "충북", "전북", "전남", "광주", "강원", "경북", "경남", "대구", "부산", "울산", "제주"].map((x) => [x, x || "선택"])],
  ["city", "거주 시·군·구", "text"], ["work", "직장 위치(주소나 역 이름)", "text"], ["mode", "출퇴근 방법", [["car", "자차"], ["transit", "대중교통"]]], ["birth", "생년월일", "date"],
  ["homeless", "세대원 모두 무주택", YN], ["householder", "세대주", YN],
  ["account_open", "청약통장 가입일", "date"], ["payments", "납입 횟수", "number"], ["deposit", "통장 납입금액(만원)", "number"],
  ["dependents", "부양가족 수(본인 제외)", "number"], ["homeless_since", "집을 판 날(있었다면)", "date"],
  ["won_5y", "세대 5년 내 당첨", YN], ["houses", "세대 보유 주택 수", "number"],
  ["family", "가구원 수(본인 포함)", "number"], ["own_income", "본인 월소득(세전, 만원)", "number"], ["income", "가구 월소득 합계(세전, 만원)", "number"],
  ["asset", "가구 총자산(빚 뺀 금액, 만원)", "number"], ["car", "자동차가액(없으면 0, 만원)", "number"], ["cash", "집 사는 데 쓸 현금(만원)", "number"], ["debt", "매달 갚는 대출 원리금(만원)", "number"],
  ["first", "세대원 모두 집을 가진 적 없음(생애최초)", YN], ["kids", "미성년 자녀 수(태아 포함)", "number"], ["baby", "2세 미만 자녀나 임신 중", YN],
  ["married", "혼인 신고함", YN], ["married_on", "혼인 신고일", "date"], ["engaged", "결혼 예정", YN],
  ["spouse_account_open", "배우자 통장 가입일", "date"],
];
/** 처음에는 앞 묶음만 펼쳐 묻는다 */
const GROUPS = [["", ["name", "sido", "city", "birth", "homeless", "account_open", "work", "mode"]],
  ["청약 순위와 가점", ["householder", "payments", "deposit", "dependents", "homeless_since", "won_5y", "houses", "spouse_account_open"]],
  ["소득·자산과 살 집 예산", ["family", "own_income", "income", "asset", "car", "cash", "debt", "first"]],
  ["결혼과 자녀(특별공급)", ["married", "married_on", "engaged", "kids", "baby"]]];
const TIPS = { first: "대출과 생애최초 특별공급에 씁니다", family: "혼자 살면 1. 같이 사는 배우자·부모·자녀를 셉니다", own_income: "청년·예비신혼 공고는 이 금액으로 봅니다", asset: "부동산·예금·자동차를 더하고 빚을 뺀 금액", car: "보험개발원 차량기준가액. 여러 대면 가장 비싼 차", cash: "예금과 돌려받을 전세보증금을 더한 금액. 정책 탭의 예산 계산에 씁니다", debt: "신용대출·자동차 할부 등. 없으면 0" };
function personFields(p, i) {
  return el("fieldset", { "data-i": i }, el("legend", {}, p.name), SHARE && i > 0 && el("button", { type: "button", onclick: (e) => e.target.closest("fieldset").remove() }, "이 사람 빼기"), GROUPS.map(([title, keys]) => {
    const box = el("div", { class: "fields" }, keys.map((name) => FIELDS.find((f) => f[0] === name)).map(([k, label, t]) => {
    const v = p[k], id = `p${i}-${k}`;
    const input = Array.isArray(t) ? el("select", { id, name: k }, t.map(([x, l]) => el("option", { value: x, selected: (typeof v === "boolean" ? (v ? "1" : "0") : v ?? "") === x }, l)))
      : el("input", { id, name: k, type: t, value: v ?? "", min: t === "number" ? 0 : null, max: k === "family" ? 15 : null, maxlength: k === "work" ? 80 : null, placeholder: k === "work" ? "예: 인천 남동구 …로 12" : null });
    return el("label", { for: id }, label, input, TIPS[k] && el("span", { class: "hint" }, TIPS[k]), k === "work" && p.work_at?.label && el("span", { class: "hint" }, `찾은 위치: ${p.work_at.label}`));
  })), filled = keys.filter((k) => p[k] !== undefined && p[k] !== null && p[k] !== "").length;
    return title ? el("details", { class: "fold" }, el("summary", {}, title, el("span", { class: "hint" }, ` ${filled ? `${keys.length}개 중 ${filled}개 입력함` : "선택"}`)), box) : box;
  }));
}
/** 창을 연 뒤 고친 값이 있는지 견줄 때 쓴다 */
const formNow = () => JSON.stringify([...$("#config-form").querySelectorAll("#people input, #people select, input[name]")].map((x) => x.value));
let formWas = "";
const leaveConfig = () => formNow() === formWas || confirm("저장하지 않은 내용이 있습니다. 저장하지 않고 닫을까요?");
function whoOptions() {
  $("#f-who").replaceChildren(el("option", { value: "" }, "전체"), el("option", { value: "any" }, "한 명이라도 가능"),
    ...config.people.map((p, i) => el("option", { value: i }, `${p.name} 신청 가능`)));
  if (/^\d+$/.test(D.who) && !config.people[+D.who]) D.who = "";
  $("#f-who").value = D.who;
  const lack = config.people.filter((p) => !p.birth || !p.account_open || p.homeless === undefined);
  const poor = config.people.filter((p) => p.family === undefined || (p.income === undefined && p.own_income === undefined) || p.asset === undefined || p.car === undefined);
  const where = config.people.filter((p) => ["경기", "강원", "충북", "충남", "전북"].includes(p.sido) && !p.city);
  $("#nudge").hidden = !lack.length && !poor.length && !where.length;
  $("#nudge").textContent = [lack.length && `${lack.map((p) => p.name).join(", ")}: 생년월일·청약통장·무주택 정보를 ‘내 정보’에 넣으면 순위와 가점이 계산됩니다.`,
    poor.length && `${poor.map((p) => p.name).join(", ")}: 가구원 수·월소득·총자산·자동차가액을 ‘내 정보’에 넣으면 임대 공고의 소득·자산 기준을 맞춰 봅니다.`,
    where.length && `${where.map((p) => p.name).join(", ")}: 거주 시·군을 ‘내 정보’에 넣어야 해당지역인지 알 수 있습니다.`].filter(Boolean).join(" ");
}
async function loadConfig() { config = await api("/api/config"); whoOptions(); FIT.cash = FIT.debt = null; mine.income = ""; mine.typed = false; if (rules) { fitFill(); renderFind(); renderFit(); } }
$("#open-config").onclick = async () => {
  if (!config) await loadConfig();
  $("#people").replaceChildren(...config.people.map(personFields));
  for (const k of KEYS) { const x = $(`[name=${k}]`); x.value = ""; x.placeholder = config.keys[k] ? "저장됨 (바꿀 때만 입력)" : "없음"; }
  $("#config-error").textContent = "";
  $("#config").showModal(); formWas = formNow();
};
$("#config-close").onclick = () => { if (leaveConfig()) $("#config").close(); };
$("#config").addEventListener("cancel", (e) => { if (e.target === $("#config") && !leaveConfig()) e.preventDefault(); });
$("#config-form").addEventListener("invalid", (e) => { const d = e.target.closest("details"); if (d) d.open = true; }, true); // 접힌 칸의 잘못된 값도 보이게 편다
$("#config-form").onsubmit = async (e) => {
  e.preventDefault();
  const people = [...document.querySelectorAll("#people fieldset")].map((f) => Object.fromEntries(FIELDS.map(([k, , t]) => {
    const v = f.querySelector(`[name=${k}]`).value;
    return [k, t === YN ? (v === "" ? null : v === "1") : v];
  })));
  const keys = {};
  for (const k of KEYS) if ($(`[name=${k}]`).value) keys[k] = $(`[name=${k}]`).value;
  const go = e.submitter; if (go) go.disabled = true;
  $("#config-error").textContent = "직장 위치를 확인하는 중…";
  try {
    const got = await api("/api/config", { people, keys });
    $("#config").close();
    await loadConfig(); await load();
    if (keys.myhome) await api("/api/refresh", {});
    if (view === "market") loadMarket(); // 예산 안의 단지를 새 정보로 다시 고른다
    if (keys.myhome || got.trips) { wasBusy = true; clearTimeout(timer); timer = setTimeout(poll, 1500); }
  } catch (err) { $("#config-error").textContent = err.message; }
  if (go) go.disabled = false;
};

$("#refresh").onclick = async () => {
  $("#refresh").disabled = true;
  if (SHARE) { // 수집은 GitHub 서버가 알아서 하므로 새로 모은 자료가 있는지만 본다
    const was = dataAt; $("#state").textContent = "새 자료 확인 중";
    await api("/api/refresh", {}).catch(() => {}); clearTimeout(timer); await poll();
    if (view === "market") loadMarket();
    if (status && !fails) $("#state").textContent = `${dataAt === was ? "이미 가장 최근 자료입니다" : "새 자료를 불러왔습니다"} · ${status.at.slice(5, 16).replace("T", " ")} 수집`;
    $("#refresh").disabled = false; return;
  }
  $("#state").textContent = "수집 중"; await api("/api/refresh", {}).catch(() => {}); wasBusy = true; clearTimeout(timer); timer = setTimeout(poll, 1500); };
for (const id of ["#f-sort", "#f-star"]) $(id).onchange = render;
$("#f-text").oninput = render;
const narrow = matchMedia("(max-width: 900px)"), fold = () => { $("#panel").open = $("#news-panel").open = $("#policy-panel").open = !narrow.matches; };
if (narrow.matches) fold();
narrow.addEventListener("change", fold); // 넓은 화면에는 펼치는 단추가 없어 늘 열어 둔다

/* ---------- 잠금 ---------- */
let making = false;
function start() {
  document.body.classList.remove("locked");
  $("#lock").hidden = true;
  if (SHARE) return poll().then(() => { if (only && ready) $("#list").scrollIntoView(); });
  ready = false;
  return boot().then(load).then(() => { if (only) $("#list").scrollIntoView(); if (view === "market") loadMarket(); }).then(poll).catch(() => poll());
}
/** 잠기면 화면에 남은 공고와 개인정보도 지운다. */
function showLock(ready = true) {
  making = !ready;
  clearTimeout(timer);
  document.body.classList.add("locked");
  mine.income = ""; mine.typed = false; FIT.cash = FIT.debt = prices1 = null; $("#p-fit").hidden = true; $("#fit-in").replaceChildren(); $("#fit-out").replaceChildren(); ruleAt = null; all = []; to = []; steps = []; today = month = day = ""; config = null; opened.clear(); news = []; newsTop = []; newsPolicy = []; newsSupply = []; policies = []; topics = []; rules = null; for (const x of ["#n-policy-list", "#n-supply-list", "#p-list", "#p-topic", "#p-from", "#p-dash-body", "#todo-list"]) $(x).replaceChildren(); newsAt = null;
  if (typeof clearMarket === "function") clearMarket();
  $("#p-dash").hidden = $("#todo").hidden = true; $("#todo-at").textContent = $("#p-dash-at").textContent = "";
  $("#n-list").replaceChildren(); $("#n-top-list").replaceChildren(); $("#n-press").replaceChildren(); $("#n-sido").replaceChildren(); $("#n-city").replaceChildren();
  if ($("#config").open) $("#config").close();
  if ($("#compare").open) $("#compare").close();
  $("#compare-body").replaceChildren(); $("#open-compare").textContent = "관심 비교";
  $("#people").replaceChildren(); $("#list").replaceChildren(); $("#f-mine").replaceChildren(); $("#active").replaceChildren(); for (const x of document.querySelectorAll("[data-way], #f-sort [value^=t]")) x.textContent = ""; $("#nudge").textContent = "";
  $("#lock-text").textContent = making ? "나만 볼 수 있게 비밀번호를 정해 주세요. 8자 이상이면 됩니다." : "비밀번호를 입력하면 열립니다.";
  $("#lock-again").hidden = !making;
  $("#lock-pw").autocomplete = making ? "new-password" : "current-password";
  $("#lock-go").textContent = making ? "비밀번호 만들기" : "열기";
  $("#lock-hint").textContent = making ? "비밀번호는 다시 알려드릴 수 없으니 기억해 두세요." : "비밀번호를 잊었다면 data 폴더의 auth.json 을 지우고 새로 정하세요.";
  $("#lock-pw").value = $("#lock-pw2").value = $("#lock-error").textContent = "";
  $("#lock").hidden = false;
  $("#lock-pw").focus();
}
$("#lock").onsubmit = async (e) => {
  e.preventDefault();
  const password = $("#lock-pw").value;
  if (making && password !== $("#lock-pw2").value) { $("#lock-error").textContent = "두 비밀번호가 다릅니다"; return; }
  try {
    await api(making ? "/api/setup" : "/api/login", { password });
    $("#lock-pw").value = $("#lock-pw2").value = "";
    await start();
  } catch (err) { $("#lock-error").textContent = err.message; $("#lock-pw").select(); }
};
$("#do-lock").onclick = async () => { await api("/api/logout", {}).catch(() => {}); showLock(); };
$("#pw-go").onclick = async () => {
  try {
    await api("/api/password", { old: $("#pw-old").value, password: $("#pw-new").value });
    $("#pw-old").value = $("#pw-new").value = ""; $("#pw-msg").textContent = "바꿨습니다";
  } catch (err) { $("#pw-msg").textContent = err.message; }
};
api("/api/auth").then((s) => s.open ? start() : showLock(s.ready)).catch(() => {
  if (SHARE) { document.body.classList.remove("locked"); $("#state").textContent = "자료를 불러오지 못했습니다. 인터넷 연결을 확인하고 새로고침해 주세요."; return; }
  showLock(); $("#lock-error").textContent = "서버에 연결할 수 없습니다. 시작.bat 이 실행 중인지 확인해 주세요.";
});
