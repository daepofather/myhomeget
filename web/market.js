"use strict";
/* 시세 탭: 지도 → 시·도 → 시·군·구를 고르면 대장아파트와 10년 실거래가를 보여 준다. */
const M = { sido: "", k: "", ...JSON.parse(localStorage.getItem("market1") || "{}") };
let map = null, over = null, spot = null, apt = "", area = "", size = 0, marketTimer = 0, asking = 0, drawnMap = "", drawnSpot = "";
/** SVG 요소. 글자는 항상 textContent 로만 넣는다. */
function sv(tag, props = {}, ...kids) {
  const e = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(props)) if (k.startsWith("on")) e.addEventListener(k.slice(2), v); else if (v !== null && v !== undefined && v !== false) e.setAttribute(k, v);
  e.append(...kids.flat(Infinity).filter((x) => x !== null && x !== undefined && x !== false)); return e;
}
const shortWon = (m) => (m >= 1e4 ? `${Math.round(m / 1e3) / 10}억` : `${Math.round(m).toLocaleString()}만`);
const middle = (a) => { const s = [...a].sort((x, y) => x - y), h = s.length >> 1; return s.length % 2 ? s[h] : (s[h - 1] + s[h]) / 2; };
const nameOf = (r) => (r.s === r.n ? r.s : `${r.s} ${r.n}`);
const pressable = (fn) => ({ tabindex: 0, role: "button", onclick: fn, onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); fn(); } } });

async function loadMarket() {
  clearTimeout(marketTimer);
  const turn = ++asking; // 지역을 잇달아 누르면 마지막에 누른 것만 그린다
  try {
    map ||= await api("/api/map");
    if (M.sido && !map.sido[M.sido]) M.sido = "";
    if (M.k && !map.regions.some((r) => `${r.s}|${r.n}` === M.k)) M.k = "";
    const all5 = await api("/api/market"), one = M.k ? await api(`/api/market?${new URLSearchParams({ k: M.k, apt, area })}`) : null;
    if (turn !== asking) return;
    over = all5; if (one) spot = one;
    if (document.body.classList.contains("locked")) return;
    const a = JSON.stringify([over, M]), b = JSON.stringify([spot, over.note, M, FIT, mine, R.buyer, R.loan, Boolean(rules)]); // 달라진 것이 없으면 보던 화면을 그대로 둔다
    if (a !== drawnMap) { drawMap(); drawnMap = a; }
    if (b !== drawnSpot) { drawSpot(); drawnSpot = b; }
  } catch (e) { if (turn !== asking) return; drawnSpot = ""; $("#m-spot").replaceChildren(el("p", { class: "nudge" }, e.message)); }
  if (view === "market" && !document.body.classList.contains("locked")) marketTimer = setTimeout(loadMarket, spot?.left && !spot.note && !over?.note ? 2500 : over?.now ? 20000 : 60000);
}
function goto(sido, k = "", key = "") {
  if (sido === "세종") k = "세종|세종"; // 세종은 아래에 시·군·구가 없다
  if (k !== M.k || key) { apt = key; area = ""; size = 0; spot = null; }
  Object.assign(M, { sido, k }); localStorage.setItem("market1", JSON.stringify(M));
  drawMap(); drawSpot(); drawnSpot = ""; loadMarket();
  if (k && matchMedia("(max-width: 900px)").matches) $("#m-spot").scrollIntoView({ behavior: "smooth" });
}
/** 지도 색은 2억 단위 10단계(만원). 같은 색은 언제나 같은 가격대다. 마지막은 18억 이상 */
const priceOf = (v) => { // 84㎡ 거래가 넉넉하면 그 중간 가격, 아니면 1㎡당 가격으로 어림한 값
  if (!v) return null;
  const m = v.mid?.["84"];
  return m && m[1] >= 5 ? { v: m[0], n: m[1] } : v.p84 ? { v: v.p84, n: v.n, about: true } : null;
};
const CUT = [2, 4, 6, 8, 10, 12, 14, 16, 18].map((x) => x * 1e4);
function drawMap() {
  if (!map || !over) return;
  const got = (r) => priceOf(over.regions[`${r.s}|${r.n}`]), val = (r) => got(r)?.v, cls = (r) => { const v = val(r); return v ? "q" + CUT.filter((c) => v >= c).length : "q-"; };
  const [x0, y0, x1, y1] = M.sido ? map.sido[M.sido].b : map.box, pad = Math.max(x1 - x0, y1 - y0) * 0.04;
  const w = x1 - x0 + 2 * pad, h = y1 - y0 + 2 * pad, unit = Math.max(w, h * 0.85) / 560, font = (matchMedia("(max-width: 640px)").matches ? 24 : 15) * unit;
  const tip = $("#m-tip"), hover = (r) => ({ onpointermove: (e) => { const box = $("#m-map").getBoundingClientRect(), v = got(r);
    tip.replaceChildren(el("b", {}, nameOf(r)), el("span", {}, v ? `84㎡ ${v.about ? "약 " : ""}${shortWon(v.v)}` : "아직 받은 값 없음"), v ? el("span", {}, v.about ? `84㎡ 거래가 적어 어림 (전체 ${v.n}건)` : `1년 ${v.n.toLocaleString()}건${v.n < 20 ? ", 거래 적음" : ""}`) : "", over.regions[`${r.s}|${r.n}`]?.top && el("span", {}, `대장 ${over.regions[`${r.s}|${r.n}`].top}`) || "");
    tip.hidden = false; tip.style.left = `${Math.min(e.clientX - box.left + 14, box.width - 190)}px`; tip.style.top = `${e.clientY - box.top + 14}px`; }, onpointerleave: () => { tip.hidden = true; } });
  const shape = (r, extra = {}) => sv("path", { d: r.d, class: `area ${cls(r)}`, ...extra, ...hover(r) });
  const kids = [], labels = [], inside = map.regions.filter((r) => r.s === M.sido);
  if (!M.sido) {
    for (const s in map.sido) kids.push(sv("g", { class: "sido", "aria-label": s, "data-k": s, ...pressable(() => goto(s)) }, map.regions.filter((r) => r.s === s).map((r) => shape(r)), sv("path", { d: map.sido[s].d, class: "edge" })));
    for (const s in map.sido) labels.push([s, ...map.sido[s].c, 1.1]);
  } else {
    kids.push(...Object.entries(map.sido).filter(([s]) => s !== M.sido).map(([, s]) => sv("path", { d: s.d, class: "far" })));
    for (const r of inside) { const k = `${r.s}|${r.n}`; const v = got(r); kids.push(shape(r, { "aria-label": nameOf(r) + (v ? `, 84제곱미터 ${v.about ? "약 " : ""}${shortWon(v.v)}` : ""), "data-k": k, "aria-pressed": String(k === M.k), ...pressable(() => goto(r.s, k)) })); }
    const on = inside.find((r) => `${r.s}|${r.n}` === M.k); if (on) kids.push(sv("path", { d: on.d, class: "edge halo" }), sv("path", { d: on.d, class: "edge on" }));
    for (const r of [...inside].sort((a, b) => (b === on) - (a === on) || (b.b[2] - b.b[0]) * (b.b[3] - b.b[1]) - (a.b[2] - a.b[0]) * (a.b[3] - a.b[1]))) { const v = got(r); labels.push([r.n, ...r.c, 1, v ? `${v.about ? "약 " : ""}${shortWon(v.v)}` : ""]); }
  }
  const put = [], text = [];
  for (const [t, x, y, k, won1 = ""] of labels) { // 겹치는 이름은 큰 지역만 적는다. 나머지는 아래 단추에 있다. 값까지 적을 자리가 없으면 이름만
    const f = font * k, wide = Math.max(t.length, won1.length * 0.62) * f * 0.5, tall = won1 ? 1.15 : 0.6;
    const free = (b) => !put.some((p) => b[0] < p[2] && b[2] > p[0] && b[1] < p[3] && b[3] > p[1]);
    const line = (word, at) => sv("text", { x, y: at, "font-size": f, "stroke-width": f * 0.22, "text-anchor": "middle" }, word);
    const both = [x - wide, y - f * tall, x + wide, y + f * tall], one = [x - t.length * f * 0.5, y - f * 0.6, x + t.length * f * 0.5, y + f * 0.6];
    if (won1 && free(both)) { put.push(both); text.push(line(t, y - f * 0.2), line(won1, y + f * 0.9)); }
    else if (free(one)) { put.push(one); text.push(line(t, y + f * 0.35)); }
  }
  const focus = document.activeElement?.closest?.("#m-map") ? document.activeElement.getAttribute("data-k") || "" : null;
  $("#m-svg").replaceChildren(sv("svg", { viewBox: `${x0 - pad} ${y0 - pad} ${w} ${h}`, role: "group", "aria-label": M.sido ? `${M.sido} 시·군·구 지도` : "전국 시·도 지도" }, kids, sv("g", { class: "names", "aria-hidden": "true" }, text)));
  $("#m-title").textContent = M.sido ? `${M.sido} 지도` : "전국 지도";
  $("#m-back").hidden = !M.sido;
  if (focus !== null) { const all1 = [...$("#m-svg").querySelectorAll("[tabindex]")]; (all1.find((x) => x.getAttribute("data-k") === focus) || (M.sido ? all1[0] : null) || all1[0])?.focus({ preventScroll: true }); } // 글쇠로 옮겨 다닐 때 자리를 잃지 않게 한다
  $("#m-names").replaceChildren(...(M.sido ? inside.map((r) => { const k = `${r.s}|${r.n}`, v = got(r); return el("button", { type: "button", class: "chip", "aria-pressed": String(k === M.k), onclick: () => goto(r.s, k) }, r.n, v && el("small", {}, `${v.about ? "약 " : ""}${shortWon(v.v)}`)); })
    : Object.keys(map.sido).map((s) => el("button", { type: "button", class: "chip", onclick: () => goto(s) }, s))));
  $("#m-key").replaceChildren(el("b", {}, "전용 84㎡ 중간 가격", M.sido ? "" : " · 시·도를 누르면 지역마다 숫자로 나옵니다"), ...[0, ...CUT].map((c, i) => el("span", { class: "key" }, el("i", { class: "q" + i }), i === 0 ? "2억 미만" : i === 9 ? "18억 이상" : `${c / 1e4}~${c / 1e4 + 2}억`)), el("span", { class: "key" }, el("i", { class: "q-" }), "값 없음"));
  const n = Object.keys(over.regions).length;
  $("#m-state").textContent = over.note === "nokey" || over.note === "apply" ? "" : over.note === "quota" ? "오늘 받을 수 있는 횟수를 다 썼습니다. 내일 이어서 받습니다." : over.note ? over.note : n < over.total ? `전국 시세를 채우는 중입니다. ${n}/${over.total}곳` : "";
}
/** 실거래가 API 신청이 필요할 때 */
function needKey() {
  const none = over.note === "nokey";
  return el("div", { class: "nudge" }, el("b", {}, "실거래가를 받으려면 신청이 한 번 필요합니다"), el("ol", {},
    el("li", {}, link("https://www.data.go.kr/data/15126468/openapi.do", "공공데이터포털의 ‘아파트 매매 실거래가 상세 자료’"), "를 열고 로그인합니다."),
    el("li", {}, "‘활용신청’을 누르고 활용목적을 적어 신청합니다. 무료이고 바로 승인됩니다."),
    el("li", {}, none ? "마이페이지의 인증키를 ‘내 정보 → 외부 서비스 연결 키 → 공공데이터포털 키’에 넣습니다." : "이미 넣어 둔 인증키를 그대로 쓰므로 새로 넣을 것은 없습니다. 승인 뒤 한 시간쯤 걸릴 수 있습니다.")),
    el("button", { type: "button", onclick: async (e) => { e.target.disabled = true; e.target.textContent = "확인 중"; drawnSpot = ""; await api("/api/market", {}).catch(() => {}); setTimeout(loadMarket, 3000); } }, "신청했어요, 다시 확인"));
}
function drawSpot() {
  const box = $("#m-spot"); if (!over) return;
  const need = ["nokey", "apply"].includes(over.note) && needKey();
  if (!M.k) return box.replaceChildren(...[need, el("p", { class: "empty" }, M.sido ? `${M.sido}에서 시·군·구를 골라 주세요.` : "지도에서 지역을 눌러 주세요.")].filter(Boolean));
  const name = M.k.split("|").filter((x, i, a) => a.indexOf(x) === i).join(" "), head = el("h2", {}, name);
  if (!spot || spot.k !== M.k) return box.replaceChildren(...[head, need || el("p", {}, "불러오는 중…")]);
  const wait = !need && spot.left > 0 && el("p", { class: "nudge" }, spot.note === "quota" ? "오늘 받을 수 있는 횟수를 다 썼습니다. 나머지 기간은 내일 받습니다." : spot.note === "apply" ? "이 키로는 실거래가 신청이 아직 승인되지 않았습니다" : spot.note ? spot.note : `국토교통부에서 10년 치를 받는 중입니다. ${(spot.total || spot.months) - spot.left}/${spot.total || spot.months}개월`);
  const more = !need && spot.short && el("p", { class: "nudge" }, `최근 1년 거래입니다. 이 지역의 10년 치는 자동으로 채우는 중입니다(전국 230곳 가운데 ${spot.ten || 0}곳 완료). 바로 보려면 ‘내 정보 → 외부 서비스 연결 키’에 내 공공데이터포털 키를 넣으세요.`);
  if (!spot.apt) return box.replaceChildren(...[head, need, wait, !need && !spot.left && el("p", {}, spot.n ? "최근 1년에 전용 59·84·114㎡ 거래가 없어 견줄 만한 단지가 없습니다." : "최근 1년 동안 신고된 아파트 매매가 없습니다.")].filter(Boolean));
  const a = spot.apt, kinds = {};
  for (const d of a.deals) (kinds[Math.floor(d[2])] ||= []).push(d);
  const many = Object.entries(kinds).sort((x, y) => y[1].length - x[1].length);
  if (!many.length) return box.replaceChildren(...[head, need, wait].filter(Boolean));
  if (!kinds[size]) size = +(many.find(([k]) => Math.abs(k - spot.area) <= 4) || many[0])[0];
  const deals = [...kinds[size]].sort((x, y) => (x[0] < y[0] ? -1 : 1)), last = deals[deals.length - 1], high = deals.reduce((m, d) => (d[1] > m[1] ? d : m)), now = spot.at || last[0], back = (y) => `${+now.slice(0, 4) - y}${now.slice(4, 10)}`;
  const best = spot.tops[spot.area], band = { 59: "57~61", 84: "82~86", 114: "112~118" }[spot.area];
  const recent = deals.filter((d) => d[0] >= back(1)), first = deals.filter((d) => d[0] < `${+deals[0][0].slice(0, 4) + 1}${deals[0][0].slice(4)}`), mid = recent.length ? middle(recent.map((d) => d[1])) : null, was = middle(first.map((d) => d[1]));
  const day = (d) => d.replaceAll("-", "."), tile = (l, v, n) => el("div", { class: "tile" }, el("span", {}, l), el("strong", {}, v), el("span", {}, n));
  const wide = box.querySelector("details.read")?.open;
  box.replaceChildren(...[head, need, wait, more, spot.only && el("p", { class: "nudge" }, "대장아파트가 아닌 단지는 최근 1년 거래만 보여 줍니다."),
    best && el("section", {}, el("h3", {}, `전용 ${spot.area}㎡ 대장아파트 TOP ${best.list.length}`),
      el("div", { class: "chips", role: "group", "aria-label": "순위를 매길 전용면적" }, Object.keys(spot.tops).sort((x, y) => x - y).map((k) => el("button", { type: "button", class: "chip", "aria-pressed": String(k === spot.area), onclick: () => { area = k; apt = ""; size = 0; loadMarket(); } }, `${k}㎡ 기준`))),
      el("ol", { class: "rank" }, best.list.map((t, i) => el("li", {}, el("button", { type: "button", "aria-pressed": String(t.key === a.key), onclick: () => { apt = t.key; size = 0; loadMarket(); } }, el("b", {}, i + 1), el("span", {}, t.name, el("small", {}, [t.dong, t.built && `${t.built}년`, `${t.n}건`].filter(Boolean).join(" · "))), el("strong", {}, won(t.price))))))),
    el("div", { class: "apt" }, el("h3", {}, a.name), el("p", {}, [`${a.dong}`, a.built && `${a.built}년 준공`, `전용 ${size}㎡ 최근 1년 ${recent.length}건 거래`].filter(Boolean).join(" · "))),
    el("div", { class: "chips", role: "group", "aria-label": "전용면적" }, many.slice(0, 6).sort((x, y) => x[0] - y[0]).map(([k, v]) => el("button", { type: "button", class: "chip", "aria-pressed": String(+k === size), onclick: () => { size = +k; drawSpot(); } }, `전용 ${k}㎡`, el("small", {}, `${v.length}건`)))),
    el("div", { class: "tiles" }, tile("최근 1년 중위가", mid ? won(Math.round(mid)) : "거래 없음", mid ? `${recent.length}건` : ""), tile("마지막 거래", won(last[1]), `${day(last[0])} · ${last[3]}층`), tile(`${spot.months / 12}년 안 최고가`, won(high[1]), `${day(high[0])} · ${high[3]}층`),
      tile("처음 1년과 비교", mid && deals[0][0] < back(2) ? `${mid >= was ? "+" : "−"}${Math.abs(Math.round((mid / was - 1) * 100))}%` : "비교할 기간이 짧음", `${deals[0][0].slice(0, 4)}년부터 1년 중위가 ${won(Math.round(was))}`)),
    el("figure", {}, el("figcaption", {}, el("b", {}, `전용 ${size}㎡ 매매 실거래가`), el("span", {}, el("i", { class: "k-line" }), "분기 중위가"), el("span", {}, el("i", { class: "k-dot" }), "거래 한 건")), el("div", { id: "m-chart" })),
    yearTable(deals),
    fitHomes(),
    el("p", { class: "links" }, el("button", { type: "button", onclick: async (e) => { window.open("https://kbland.kr/", "_blank", "noopener"); try { await navigator.clipboard.writeText(`${name} ${a.name}`); e.target.textContent = "단지 이름을 복사했습니다. KB부동산 검색창에 붙여 넣으세요"; } catch { e.target.textContent = `KB부동산에서 ‘${a.name}’을 검색하세요`; } } }, "KB부동산에서 시세 보기")),
    best && el("p", { class: "hint" }, `대장아파트는 이 지역에서 전용 ${spot.area}㎡(${band}㎡) 거래만 모아, 최근 1년에 ${best.need}건 이상 거래된 단지를 중위가가 높은 순으로 고른 것입니다. 해제된 거래와 직거래${a.direct ? `(이 단지 ${a.direct}건)` : ""}는 뺐습니다. 자료: 국토교통부 아파트 매매 실거래가. KB부동산이 보여 주는 실거래가도 같은 신고 자료이고, KB시세는 별도로 조사한 값입니다.`)].filter(Boolean));
  if (wide) box.querySelector("details.read").open = true;
  chart(deals);
  if (aim && a.key === apt) { aim = false; box.querySelector(".apt").scrollIntoView({ block: "start" }); }
}
/** 이 지역에서 내 예산으로 살 수 있는 단지. 비싼 순 5곳 */
function fitHomes() {
  if (!rules || !spot.homes?.length || !spot.area) return null;
  fitFill();
  const title = el("h3", {}, `내 예산 안의 전용 ${spot.area}㎡ 단지`);
  if (FIT.cash === "" || !(Number(FIT.cash) >= 0)) return el("section", {}, title, el("p", {}, "보유 현금을 넣으면 이 지역에서 살 수 있는 단지를 골라 보여 줍니다. "), el("button", { type: "button", onclick: () => $("#open-config").click() }, "내 정보 넣기"));
  const [s, n] = M.k.split("|"), l = fitLoan(), z = zoneAt(s, n === s ? "" : n), cash = Number(FIT.cash) / 1e4, rows = spot.homes.filter((h) => h[3][spot.area]?.[1] >= 3).map((h) => { const [p, count] = h[3][spot.area], x = planOf(l, z, p / 1e4, spot.area); return { h, p, count, ...x, left: cash - x.need }; });
  const ok = rows.filter((x) => x.left >= 0).sort((a, b) => b.p - a.p || b.count - a.count), low = !ok.length && [...rows].sort((a, b) => b.left - a.left)[0];
  if (!rows.length) return null;
  return el("section", { class: "fit-homes" }, title, el("p", {}, `1년에 3건 넘게 거래된 ${rows.length}곳 가운데 ${ok.length}곳이 예산 안입니다.${ok.length > 5 ? " 비싼 순으로 5곳입니다." : ""}`),
    ok.length > 0 && el("ol", { class: "rank" }, ok.slice(0, 5).map((x, i) => { const [dong] = x.h[0].split("|"), name = x.h[0].split("|").slice(2).join("|"); return el("li", {}, el("button", { type: "button", "aria-pressed": String(x.h[0] === spot.apt?.key), onclick: () => { apt = x.h[0]; size = 0; aim = true; loadMarket(); } }, el("b", {}, i + 1),
      el("span", {}, name, el("small", {}, [dong, x.h[1] && `${x.h[1]}년`, `${x.count}건`, x.loan > 0 ? `대출 ${shortWon(x.loan * 1e4)}` : "대출 없이", `내 돈 ${shortWon(Math.ceil(x.need * 1e4))}`].filter(Boolean).join(" · "))), el("strong", {}, won(x.p)))); })),
    low && el("p", {}, `가장 가까운 단지는 ${low.h[0].split("|").slice(2).join("|")}(${won(low.p)})이고 약 ${shortEok(-low.left)}이 모자랍니다.`),
    el("p", { class: "hint" }, `${l.name} 최대 한도와 취득세·중개보수를 넣은 어림값입니다. 매수 권유가 아닙니다.`));
}
/* ---------- 단지 이름 찾기 ---------- */
let names1 = null, findTimer = 0, aim = false; // aim: 고른 단지의 설명으로 화면을 옮긴다
async function findApt() {
  const plain = (t) => t.toLowerCase().replace(/[\s()·,.-]/g, ""), q = plain($("#m-text").value), words = $("#m-text").value.trim().split(/\s+/).map(plain).filter(Boolean), box = $("#m-found"); // 지역·동·이름을 띄어 적으면 모두 맞는 곳만 찾는다
  if (q.length < 2) return box.replaceChildren();
  if (!names1) { box.replaceChildren(el("p", {}, "단지 이름을 불러오는 중…")); try { names1 = Object.entries(await api("/api/homes") || {}).flatMap(([k, list]) => list.map((key) => { const [dong] = key.split("|"), name = key.split("|").slice(2).join("|"), [s, n] = k.split("|"); return { k, s, key, name, dong, at: s === n ? s : `${s} ${n}`, plain: plain(name), full: plain(`${s}${n}${dong}${name}`) }; })); } catch { names1 = null; return box.replaceChildren(el("p", {}, "단지 이름을 불러오지 못했습니다. 잠시 뒤 다시 입력해 주세요.")); } }
  if (plain($("#m-text").value) !== q) return;
  const score = (x) => (x.plain === q ? 0 : x.plain.startsWith(q) ? 1 : x.plain.includes(q) ? 2 : 3), hits = names1.filter((x) => x.full.includes(q) || words.every((w) => x.full.includes(w))).sort((a, b) => score(a) - score(b)), MANY = 12;
  box.replaceChildren(el("p", {}, hits.length ? `${hits.length.toLocaleString()}곳${hits.length > MANY ? `. 앞의 ${MANY}곳만 보여 줍니다. 지역이나 동을 함께 적으면 좁혀집니다` : ""}` : "최근 1년에 거래된 단지 가운데 찾지 못했습니다."),
    el("ul", { class: "plain found" }, hits.slice(0, MANY).map((x) => el("li", {}, el("button", { type: "button", onclick: () => { $("#m-text").value = ""; box.replaceChildren(); aim = true; goto(x.s, x.k, x.key); } }, el("b", {}, x.name), ` ${x.at} ${x.dong}`)))));
}
$("#m-text").oninput = () => { clearTimeout(findTimer); findTimer = setTimeout(findApt, 250); };
function yearTable(deals) {
  const by = {}; for (const d of deals) (by[d[0].slice(0, 4)] ||= []).push(d[1]);
  return el("details", { class: "read" }, el("summary", {}, "연도별 표로 보기"), el("div", { class: "scroll" }, table(["연도", "거래", "중위가", "최저", "최고"], Object.entries(by).reverse().map(([y, v]) => [y, `${v.length}건`, won(Math.round(middle(v))), won(Math.min(...v)), won(Math.max(...v))]))));
}
/** 10년 실거래가. 점은 거래, 선은 분기 중위가 */
function chart(deals) {
  const box = $("#m-chart"), W = Math.max(280, box.clientWidth), H = W < 500 ? 260 : 330, L = 54, Rr = 12, T = 14, B = 28;
  const t = (d) => +d.slice(0, 4) + (+d.slice(5, 7) - 1 + (+d.slice(8, 10) - 1) / 31) / 12, from = +spot.from.slice(0, 4) + (+spot.from.slice(4) - 1) / 12, to10 = from + spot.months / 12;
  const ps = deals.map((d) => d[1]), lo = Math.min(...ps), hi = Math.max(...ps), raw = Math.max(hi - lo, hi * 0.1) / 4, mag = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 2.5, 5, 10].map((x) => x * mag).find((x) => x >= raw);
  const y0 = Math.max(0, Math.floor(lo / step) * step), y1 = Math.ceil(hi / step) * step + (hi === lo ? step : 0), X = (v) => L + ((v - from) / (to10 - from)) * (W - L - Rr), Y = (p) => H - B - ((p - y0) / (y1 - y0)) * (H - B - T);
  const by = {}; for (const d of deals) (by[`${d[0].slice(0, 4)}.${Math.floor((+d[0].slice(5, 7) - 1) / 3) + 1}`] ||= []).push(d[1]);
  const q = Object.keys(by).sort().map((k) => ({ k, x: Math.min(to10, Math.max(from, +k.slice(0, 4) + (+k.slice(5) - 0.5) / 4)), v: middle(by[k]), n: by[k].length, lo: Math.min(...by[k]), hi: Math.max(...by[k]) }));
  const grid = []; for (let p = y0; p <= y1 + step / 2; p += step) grid.push(sv("line", { x1: L, x2: W - Rr, y1: Y(p), y2: Y(p), class: "grid" }), sv("text", { x: L - 7, y: Y(p) + 5, "text-anchor": "end" }, shortWon(p)));
  const every = W < 500 ? 2 : 1; for (let y = Math.ceil(from); y <= to10; y += 1) if ((y - Math.ceil(from)) % every === 0) grid.push(sv("text", { x: X(y), y: H - 8, "text-anchor": "middle" }, W < 700 ? `’${String(y).slice(2)}` : y));
  const cross = sv("line", { y1: T, y2: H - B, class: "cross", visibility: "hidden" }), dot = sv("circle", { r: 5, class: "now", visibility: "hidden" }), tip = el("div", { class: "tip", hidden: true });
  let at = -1;
  const point = (i) => { at = Math.max(0, Math.min(q.length - 1, i)); const p = q[at], x = X(p.x); for (const [k, v] of [["x1", x], ["x2", x], ["visibility", "visible"]]) cross.setAttribute(k, v); for (const [k, v] of [["cx", x], ["cy", Y(p.v)], ["visibility", "visible"]]) dot.setAttribute(k, v);
    tip.replaceChildren(el("b", {}, won(Math.round(p.v))), el("span", {}, `${p.k.slice(0, 4)}년 ${p.k.slice(5)}분기 · ${p.n}건`), p.n > 1 ? el("span", {}, `${shortWon(p.lo)}~${shortWon(p.hi)}`) : ""); tip.hidden = false; tip.style.left = `${x > W / 2 ? Math.max(0, x - 172) : x + 12}px`; tip.style.top = `${T}px`; };
  const off = () => { at = -1; tip.hidden = true; cross.setAttribute("visibility", "hidden"); dot.setAttribute("visibility", "hidden"); };
  box.replaceChildren(sv("svg", { width: W, height: H, viewBox: `0 0 ${W} ${H}`, tabindex: 0, role: "img", "aria-label": `전용 ${size}㎡ 분기 중위가. ${q[0].k.slice(0, 4)}년 ${won(Math.round(q[0].v))}에서 ${q[q.length - 1].k.slice(0, 4)}년 ${won(Math.round(q[q.length - 1].v))}. 좌우 화살표로 분기를 옮깁니다.`,
    onpointermove: (e) => { const x = e.clientX - box.getBoundingClientRect().left; point(q.reduce((m, p, i) => (Math.abs(X(p.x) - x) < Math.abs(X(q[m].x) - x) ? i : m), 0)); }, onpointerleave: off, onblur: off,
    onkeydown: (e) => { const s = { ArrowLeft: -1, ArrowRight: 1 }[e.key]; if (s) { e.preventDefault(); point(at < 0 ? q.length - 1 : at + s); } } },
    grid, deals.map((d) => sv("circle", { cx: X(t(d[0])).toFixed(1), cy: Y(d[1]).toFixed(1), r: 2.5, class: "deal" })), sv("path", { d: q.map((p, i) => `${i ? "L" : "M"}${X(p.x).toFixed(1)} ${Y(p.v).toFixed(1)}`).join(""), class: "trend" }), cross, dot), tip);
}
function clearMarket() { clearTimeout(marketTimer); map = over = spot = names1 = null; $("#m-text").value = ""; $("#m-found").replaceChildren(); apt = area = ""; for (const x of ["#m-svg", "#m-names", "#m-key", "#m-spot"]) $(x).replaceChildren(); $("#m-tip").hidden = true; $("#m-state").textContent = ""; }
$("#m-back").onclick = () => goto("");
let wide = 0; new ResizeObserver(() => { const w = $("#m-chart")?.clientWidth || 0; if (w && w !== wide) { wide = w; drawSpot(); } }).observe($("#m-spot"));