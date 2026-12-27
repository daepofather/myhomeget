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
    const a = JSON.stringify([over, M]), b = JSON.stringify([spot, over.note, M]); // 달라진 것이 없으면 보던 화면을 그대로 둔다
    if (a !== drawnMap) { drawMap(); drawnMap = a; }
    if (b !== drawnSpot) { drawSpot(); drawnSpot = b; }
  } catch (e) { if (turn !== asking) return; drawnSpot = ""; $("#m-spot").replaceChildren(el("p", { class: "nudge" }, e.message)); }
  if (view === "market" && !document.body.classList.contains("locked")) marketTimer = setTimeout(loadMarket, spot?.left && !spot.note && !over?.note ? 2500 : over?.now ? 20000 : 60000);
}
function goto(sido, k = "") {
  if (sido === "세종") k = "세종|세종"; // 세종은 아래에 시·군·구가 없다
  if (k !== M.k) { apt = area = ""; size = 0; spot = null; }
  Object.assign(M, { sido, k }); localStorage.setItem("market1", JSON.stringify(M));
  drawMap(); drawSpot(); drawnSpot = ""; loadMarket();
  if (k && matchMedia("(max-width: 900px)").matches) $("#m-spot").scrollIntoView({ behavior: "smooth" });
}
/** 값이 있는 지역을 다섯 단계로 나눈다 */
function steps5() {
  const v = Object.values(over.regions).map((r) => r.p84).filter(Boolean).sort((a, b) => a - b);
  return v.length < 10 ? [] : [0.2, 0.4, 0.6, 0.8].map((q) => v[Math.floor(q * v.length)]);
}
function drawMap() {
  if (!map || !over) return;
  const cut = steps5(), val = (r) => over.regions[`${r.s}|${r.n}`]?.p84, cls = (r) => { const v = val(r); return v && cut.length ? "q" + cut.filter((c) => v >= c).length : "q-"; };
  const [x0, y0, x1, y1] = M.sido ? map.sido[M.sido].b : map.box, pad = Math.max(x1 - x0, y1 - y0) * 0.04;
  const w = x1 - x0 + 2 * pad, h = y1 - y0 + 2 * pad, unit = Math.max(w, h * 0.85) / 560, font = (matchMedia("(max-width: 640px)").matches ? 24 : 15) * unit;
  const tip = $("#m-tip"), hover = (r) => ({ onpointermove: (e) => { const box = $("#m-map").getBoundingClientRect(), v = val(r);
    tip.replaceChildren(el("b", {}, nameOf(r)), el("span", {}, v ? `84㎡ 환산 ${shortWon(v)}` : "아직 받은 값 없음"), over.regions[`${r.s}|${r.n}`]?.top && el("span", {}, `대장 ${over.regions[`${r.s}|${r.n}`].top}`) || "");
    tip.hidden = false; tip.style.left = `${Math.min(e.clientX - box.left + 14, box.width - 190)}px`; tip.style.top = `${e.clientY - box.top + 14}px`; }, onpointerleave: () => { tip.hidden = true; } });
  const shape = (r, extra = {}) => sv("path", { d: r.d, class: `area ${cls(r)}`, ...extra, ...hover(r) });
  const kids = [], labels = [], inside = map.regions.filter((r) => r.s === M.sido);
  if (!M.sido) {
    for (const s in map.sido) kids.push(sv("g", { class: "sido", "aria-label": s, ...pressable(() => goto(s)) }, map.regions.filter((r) => r.s === s).map((r) => shape(r)), sv("path", { d: map.sido[s].d, class: "edge" })));
    for (const s in map.sido) labels.push([s, ...map.sido[s].c, 1.1]);
  } else {
    kids.push(...Object.entries(map.sido).filter(([s]) => s !== M.sido).map(([, s]) => sv("path", { d: s.d, class: "far" })));
    for (const r of inside) { const k = `${r.s}|${r.n}`; kids.push(shape(r, { "aria-label": nameOf(r), "aria-pressed": String(k === M.k), ...pressable(() => goto(r.s, k)) })); }
    const on = inside.find((r) => `${r.s}|${r.n}` === M.k); if (on) kids.push(sv("path", { d: on.d, class: "edge on" }));
    for (const r of [...inside].sort((a, b) => (b === on) - (a === on) || (b.b[2] - b.b[0]) * (b.b[3] - b.b[1]) - (a.b[2] - a.b[0]) * (a.b[3] - a.b[1]))) labels.push([r.n, ...r.c, 1]);
  }
  const put = [], text = [];
  for (const [t, x, y, k] of labels) { // 겹치는 이름은 큰 지역만 적는다. 나머지는 아래 단추에 있다
    const f = font * k, b = [x - t.length * f * 0.5, y - f * 0.6, x + t.length * f * 0.5, y + f * 0.6];
    if (put.some((p) => b[0] < p[2] && b[2] > p[0] && b[1] < p[3] && b[3] > p[1])) continue;
    put.push(b); text.push(sv("text", { x, y: y + f * 0.35, "font-size": f, "stroke-width": f * 0.22, "text-anchor": "middle" }, t));
  }
  const focus = document.activeElement?.closest?.("#m-map") ? document.activeElement.getAttribute("aria-label") : null;
  $("#m-svg").replaceChildren(sv("svg", { viewBox: `${x0 - pad} ${y0 - pad} ${w} ${h}`, role: "group", "aria-label": M.sido ? `${M.sido} 시·군·구 지도` : "전국 시·도 지도" }, kids, sv("g", { class: "names", "aria-hidden": "true" }, text)));
  if (focus) [...$("#m-svg").querySelectorAll("[tabindex]")].find((x) => x.getAttribute("aria-label") === focus)?.focus();
  $("#m-title").textContent = M.sido ? `${M.sido} 지도` : "전국 지도";
  $("#m-back").hidden = !M.sido;
  $("#m-names").replaceChildren(...(M.sido ? inside.map((r) => { const k = `${r.s}|${r.n}`; return el("button", { type: "button", class: "chip", "aria-pressed": String(k === M.k), onclick: () => goto(r.s, k) }, r.n); })
    : Object.keys(map.sido).map((s) => el("button", { type: "button", class: "chip", onclick: () => goto(s) }, s))));
  $("#m-key").replaceChildren(...(cut.length ? [el("span", {}, "84㎡ 환산 중위가"), ...["", ...cut].map((c, i) => el("span", { class: "key" }, el("i", { class: "q" + i }), i ? `${shortWon(c)}~` : `~${shortWon(cut[0])}`))] : []));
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
  const best = spot.tops[spot.area];
  const recent = deals.filter((d) => d[0] >= back(1)), first = deals.filter((d) => d[0] < `${+deals[0][0].slice(0, 4) + 1}${deals[0][0].slice(4)}`), mid = recent.length ? middle(recent.map((d) => d[1])) : null, was = middle(first.map((d) => d[1]));
  const day = (d) => d.replaceAll("-", "."), tile = (l, v, n) => el("div", { class: "tile" }, el("span", {}, l), el("strong", {}, v), el("span", {}, n));
  const wide = box.querySelector("details.read")?.open;
  box.replaceChildren(...[head, need, wait, more,
    el("section", {}, el("h3", {}, `전용 ${spot.area}㎡ 대장아파트 TOP ${best.list.length}`),
      el("div", { class: "chips", role: "group", "aria-label": "순위를 매길 전용면적" }, Object.keys(spot.tops).sort((x, y) => x - y).map((k) => el("button", { type: "button", class: "chip", "aria-pressed": String(k === spot.area), onclick: () => { area = k; apt = ""; size = 0; loadMarket(); } }, `${k}㎡ 기준`))),
      el("ol", { class: "rank" }, best.list.map((t, i) => el("li", {}, el("button", { type: "button", "aria-pressed": String(t.key === a.key), onclick: () => { apt = t.key; size = 0; loadMarket(); } }, el("b", {}, i + 1), el("span", {}, t.name, el("small", {}, [t.dong, t.built && `${t.built}년`, `${t.n}건`].filter(Boolean).join(" · "))), el("strong", {}, won(t.price))))))),
    el("div", { class: "apt" }, el("h3", {}, a.name), el("p", {}, [`${a.dong}`, a.built && `${a.built}년 준공`, `전용 ${spot.area}㎡ 최근 1년 ${a.n}건 거래`].filter(Boolean).join(" · "))),
    el("div", { class: "chips", role: "group", "aria-label": "전용면적" }, many.slice(0, 6).sort((x, y) => x[0] - y[0]).map(([k, v]) => el("button", { type: "button", class: "chip", "aria-pressed": String(+k === size), onclick: () => { size = +k; drawSpot(); } }, `전용 ${k}㎡`, el("small", {}, `${v.length}건`)))),
    el("div", { class: "tiles" }, tile("최근 1년 중위가", mid ? won(Math.round(mid)) : "거래 없음", mid ? `${recent.length}건` : ""), tile("마지막 거래", won(last[1]), `${day(last[0])} · ${last[3]}층`), tile(`${spot.months / 12}년 안 최고가`, won(high[1]), `${day(high[0])} · ${high[3]}층`),
      tile("처음 1년과 비교", mid && deals[0][0] < back(2) ? `${mid >= was ? "+" : "−"}${Math.abs(Math.round((mid / was - 1) * 100))}%` : "비교할 기간이 짧음", `${deals[0][0].slice(0, 4)}년부터 1년 중위가 ${won(Math.round(was))}`)),
    el("figure", {}, el("figcaption", {}, el("b", {}, `전용 ${size}㎡ 매매 실거래가`), el("span", {}, el("i", { class: "k-line" }), "분기 중위가"), el("span", {}, el("i", { class: "k-dot" }), "거래 한 건")), el("div", { id: "m-chart" })),
    yearTable(deals),
    el("p", { class: "links" }, el("button", { type: "button", onclick: async (e) => { window.open("https://kbland.kr/", "_blank", "noopener"); try { await navigator.clipboard.writeText(`${name} ${a.name}`); e.target.textContent = "단지 이름을 복사했습니다. KB부동산 검색창에 붙여 넣으세요"; } catch { e.target.textContent = `KB부동산에서 ‘${a.name}’을 검색하세요`; } } }, "KB부동산에서 시세 보기")),
    el("p", { class: "hint" }, `대장아파트는 이 지역에서 전용 ${spot.area}㎡(${{ 59: "57~61", 84: "82~86", 114: "112~118" }[spot.area]}㎡) 거래만 모아, 최근 1년에 ${best.need}건 이상 거래된 단지를 중위가가 높은 순으로 고른 것입니다. 해제된 거래${a.direct ? `와 직거래 ${a.direct}건` : "와 직거래"}는 뺐습니다. 자료: 국토교통부 아파트 매매 실거래가. KB부동산이 보여 주는 실거래가도 같은 신고 자료이고, KB시세는 별도로 조사한 값입니다.`)].filter(Boolean));
  if (wide) box.querySelector("details.read").open = true;
  chart(deals);
}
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
function clearMarket() { clearTimeout(marketTimer); map = over = spot = null; apt = area = ""; for (const x of ["#m-svg", "#m-names", "#m-key", "#m-spot"]) $(x).replaceChildren(); $("#m-tip").hidden = true; $("#m-state").textContent = ""; }
$("#m-back").onclick = () => goto("");
let wide = 0; new ResizeObserver(() => { const w = $("#m-chart")?.clientWidth || 0; if (w && w !== wide) { wide = w; drawSpot(); } }).observe($("#m-spot"));