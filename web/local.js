"use strict";
/* 공유용 사이트의 저장과 계산. 서버가 없으므로 개인 정보는 이 브라우저에만 남는다.
   밖으로 나가는 값: 직장 위치 글자와 좌표(지도·경로 서비스), 내가 넣은 API 키(그 키를 발급한 서비스). 그 밖은 보내지 않는다. */
if (window.top !== window.self) document.documentElement.hidden = true; // 다른 사이트가 이 화면을 몰래 끼워 넣지 못하게 한다
window.localApi = (() => {
  const NAME = { car: "자차", transit: "대중교통" }, STEPS = ["신청 예정", "신청함", "서류 제출", "발표 대기", "당첨", "예비 당첨", "탈락"];
  const OTHERS = ["filters2", "detail1", "news1", "market1", "policy1", "rules1", "view", "mode"];
  const get = (k, d) => { try { return JSON.parse(localStorage.getItem("home." + k)) ?? d; } catch { return d; } };
  const put = (k, v) => { try { localStorage.setItem("home." + k, JSON.stringify(v)); } catch { throw new Error("이 브라우저에 저장하지 못했습니다. 비공개 창이거나 저장 공간이 찼는지 확인해 주세요."); } };
  const people = () => get("people", [{ name: "본인", mode: "car" }]), keys = () => get("keys", {});
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms)), round = judge.round, r1 = (x) => Math.round(x * 10) / 10;
  const korea = () => new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Seoul" }).format(new Date());

  /* ----- 모아 둔 공개 자료 ----- */
  const files = new Map();
  function file(name, again) {
    if (again || !files.has(name)) {
      const got = fetch(`data/${name}.json`, { cache: "no-cache" }).catch(() => { throw new Error("인터넷 연결을 확인해 주세요."); }).then((r) => { if (r.status === 404) return null; if (!r.ok) throw new Error("자료를 불러오지 못했습니다. 잠시 뒤 다시 열어 주세요."); return r.json(); });
      got.catch(() => files.delete(name)); files.set(name, got);
    }
    return files.get(name);
  }

  /* ----- 내 정보 ----- */
  const DATES = ["birth", "married_on", "homeless_since", "account_open", "spouse_account_open"], NUMS = ["payments", "deposit", "dependents", "houses", "family", "own_income", "income", "asset", "car"], YES = ["homeless", "householder", "married", "engaged", "won_5y"];
  function clean(list) {
    if (!Array.isArray(list) || !list.length || list.length > 4) throw new Error("사람 정보 형식이 올바르지 않습니다");
    return list.map((r) => {
      const p = { name: String(r.name || "").trim().slice(0, 30) || "이름 없음", mode: r.mode === "transit" ? "transit" : "car" }, none = (v) => v === null || v === undefined || v === "";
      for (const k of ["sido", "city"]) if (!none(r[k])) p[k] = String(r[k]).trim().slice(0, 30);
      if (!none(r.work)) p.work = String(r.work).replace(/\s+/g, " ").trim().slice(0, 80);
      for (const k of DATES) if (!none(r[k])) { if (!/^\d{4}-\d\d-\d\d$/.test(r[k]) || Number.isNaN(Date.parse(r[k]))) throw new Error("날짜를 확인해 주세요"); p[k] = r[k]; }
      for (const k of NUMS) if (!none(r[k])) { const v = Math.trunc(Number(r[k])); if (!(v >= 0 && v <= 1e6)) throw new Error("숫자는 0부터 1,000,000까지 넣을 수 있습니다"); p[k] = v; }
      for (const k of YES) if (!none(r[k])) p[k] = Boolean(r[k]);
      return p;
    });
  }
  let lastAsk = 0;
  async function search(q) {
    await sleep(Math.max(0, 1500 - (Date.now() - lastAsk))); lastAsk = Date.now();
    const r = await fetch("https://nominatim.openstreetmap.org/search?" + new URLSearchParams({ q, format: "jsonv2", limit: 1, countrycodes: "kr", "accept-language": "ko" })).catch(() => null);
    if (!r?.ok) throw new Error("지도 서비스가 지금 위치 검색을 받지 않아 직장 위치를 찾지 못했습니다. 나중에 다시 저장해 주세요. 직장 위치를 비우면 다른 정보는 저장됩니다.");
    return (await r.json())[0];
  }
  async function findPlace(text) {
    const a = text.replace(/\(.*$/, " ").replace(/\s+/g, " ").trim(), tries = [[text, "입력한 이름"], [/^(.*?[가-힣\d]+(?:로|길))\s*\d/.exec(a)?.[1], "도로명 기준"], [/^(.*?\s[가-힣]+\d?(?:동|읍|면|리)(?:\d가)?)(?=\s|$)/.exec(a)?.[1], "동 기준"]];
    const seen = new Set();
    for (const [q, how] of tries) {
      if (!q || seen.has(q)) continue;
      seen.add(q); const hit = await search(q);
      if (hit) return { lat: +hit.lat, lon: +hit.lon, how, label: hit.display_name.split(", ").filter((x) => x !== "대한민국" && !/^\d{5}$/.test(x)).reverse().join(" ") };
    }
    return null;
  }
  async function saveConfig(j) {
    const old = people(), was = new Map(old.filter((p) => p.work && p.work_at).map((p) => [p.work, p.work_at])), next = clean(j.people), k = keys();
    for (const p of next) if (p.work) {
      p.work_at = was.get(p.work) || await findPlace(p.work);
      if (!p.work_at) throw new Error(`${p.name}의 직장 위치를 찾지 못했습니다. ‘인천광역시 남동구 …로 12’처럼 도로명 주소나 가까운 역 이름으로 적어 주세요.`);
    }
    for (const x of ["odsay", "myhome"]) if (j.keys?.[x]) k[x] = String(j.keys[x]).trim().slice(0, 300);
    const moved = JSON.stringify(old.map((p) => [p.work_at, p.mode])) !== JSON.stringify(next.map((p) => [p.work_at, p.mode])) || Boolean(j.keys?.odsay);
    put("people", next); put("keys", k);
    if (j.keys?.myhome) stopJob();
    if (j.keys?.odsay) { odsayRest = 0; restNote = ""; }
    if (moved) fillTrips();
    return { ok: true, trips: moved };
  }

  /* ----- 공고에 내 정보 얹기 ----- */
  const tripKey = (p, w, mode) => `${p.lat.toFixed(5)},${p.lon.toFixed(5)}>${w.lat.toFixed(5)},${w.lon.toFixed(5)}:${mode}`;
  function phase(n, now) { // 자료를 모은 뒤 날짜가 지났으면 상태를 바로잡는다
    if (n.status === "마감") return n.status;
    if (n.end && n.end < now) return "마감";
    return n.status === "접수 예정" && n.start <= now ? (n.end ? "접수 중" : "일정 확인") : n.status;
  }
  async function notices() {
    const raw = await file("notices"), now = korea(), who = people(), stars = get("stars", {}), notes = get("notes", {}), trips = get("trips", {});
    const list = raw.notices.map((x) => {
      const n = { ...x, status: phase(x, now) }, open = n.status !== "마감";
      n.star = n.ids.some((i) => stars[i]);
      n.mine = n.ids.map((i) => notes[i]).filter(Boolean).sort((a, b) => (a.at < b.at ? 1 : -1))[0] || null;
      n.people = open ? who.map((p) => { const r = judge.rank(p, x, who.find((q) => q !== p), now); return { name: p.name, ...r, outlook: judge.outlook(r, x.chance) }; }) : [];
      n.sites = { ...x.sites, list: x.sites.list.map((s) => ({ ...s, t: who.map((p) => (p.work_at ? trips[tripKey(s, p.work_at, p.mode)] || (p.mode === "transit" ? estimate(straight(s, p.work_at)) : null) : null)) })) };
      return n;
    });
    if (!tripping && who.some((p) => p.work_at)) fillTrips();
    return { at: raw.at, notices: list, today: now, steps: STEPS, naver: false, to: who.map((p) => ({ who: p.name, mode: p.mode, name: p.work, lat: p.work_at?.lat, lon: p.work_at?.lon })) };
  }

  /* ----- 이동 거리와 시간 ----- */
  let tripping = false, tripStep = "", tripError = "", odsayRest = 0, restNote = "";
  function straight(a, b) {
    const r = Math.PI / 180, h = Math.sin((b.lat - a.lat) * r / 2) ** 2 + Math.cos(a.lat * r) * Math.cos(b.lat * r) * Math.sin((b.lon - a.lon) * r / 2) ** 2;
    return 12742 * Math.asin(Math.sqrt(h));
  }
  const estimate = (km) => ({ km: r1(km * 1.25), min: round((km <= 60 ? 20 + 1.8 * km : 107 + 0.35 * km) / 5) * 5, est: true });
  class Rest extends Error {}
  const legs = new Map();
  async function odsay(a, b, key) {
    const id = [a.lon, a.lat, b.lon, b.lat].map((x) => x.toFixed(4)).join();
    if (legs.has(id)) return legs.get(id);
    await sleep(250);
    const r = await fetch("https://api.odsay.com/v1/api/searchPubTransPathT?" + new URLSearchParams({ SX: a.lon, SY: a.lat, EX: b.lon, EY: b.lat, apiKey: key })), j = await r.json(), e = JSON.stringify(j.error || "");
    if (e.includes('"429"')) throw new Rest("오늘 호출 한도가 차서 일부는 추정값입니다");
    if (/ApiKey|authentication/i.test(e)) throw new Rest(`ODsay 키가 맞지 않습니다. ODsay 화면에 이 사이트 주소(${location.origin})를 등록했는지 확인해 주세요`);
    const q = j.result || {}, inter = q.searchType === 1; let paths = q.path || [];
    if (!paths.length && straight(a, b) < 0.8) { const km = straight(a, b) * 1.3; paths = [{ info: { totalTime: round(km * 15), totalDistance: km * 1000 } }]; }
    const out = { inter: inter && paths.length > 0, paths }; legs.set(id, out); return out;
  }
  const quick = (paths) => paths.reduce((m, x) => (x.info.totalTime < m.totalTime ? x.info : m), paths[0].info);
  async function leg(a, b, key) {
    const { inter, paths } = await odsay(a, b, key);
    if (inter || !paths.length) { const e = estimate(straight(a, b)); return [e.min, e.km, true]; }
    const i = quick(paths); return [i.totalTime, i.totalDistance / 1000, false];
  }
  async function transit(p, to, key) {
    const { inter, paths } = await odsay(p, to, key);
    if (!paths.length) return { ...estimate(straight(p, to)), done: true };
    if (!inter) { const i = quick(paths); return { km: r1(i.totalDistance / 1000), min: i.totalTime, est: false }; }
    const trunk = paths.map((x) => {
      const s = x.subPath || [{}], a = { lon: s[0].startX, lat: s[0].startY }, b = { lon: s[s.length - 1].endX, lat: s[s.length - 1].endY };
      return { x, a, b, rough: x.info.totalTime + estimate(straight(p, a)).min + estimate(straight(b, to)).min };
    }).reduce((m, t) => (t.rough < m.rough ? t : m));
    const i = trunk.x.info, l1 = await leg(p, trunk.a, key), l2 = await leg(trunk.b, to, key), how = { 11: "기차", 12: "버스" }[trunk.x.pathType] || "기차·버스", guess = (l) => (l[2] ? "(추정)" : "");
    return { min: l1[0] + i.totalTime + l2[0], km: r1(l1[1] + i.totalDistance / 1000 + l2[1]), est: l1[2] || l2[2], done: true,
      via: `${i.firstStartStation}까지 ${l1[0]}분${guess(l1)} → ${i.lastEndStation}행 ${how} ${i.totalTime}분 → 직장까지 ${l2[0]}분${guess(l2)}. 차를 기다리는 시간은 빠져 있습니다.` };
  }
  let again = false;
  async function fillTrips() {
    if (tripping) { again = true; return; }
    tripping = true; tripError = Date.now() < odsayRest && keys().odsay && people().some((p) => p.work_at && p.mode === "transit") ? restNote : "";
    try {
      const raw = await file("notices"), now = korea(), open = raw.notices.filter((n) => phase(n, now) !== "마감" && n.sites.list.length), trips = get("trips", {}), used = new Set();
      for (const p of people().filter((x) => x.work_at)) {
        const w = p.work_at, points = new Map(); for (const n of open) for (const s of n.sites.list) points.set(tripKey(s, w, p.mode), s);
        for (const k of points.keys()) used.add(k);
        if (p.mode === "car") {
          const lack = [...points.keys()].filter((k) => !trips[k]);
          for (let i = 0; i < lack.length; i += 90) {
            tripStep = `자차 시간 계산 중 ${i}/${lack.length}곳`; if (i) await sleep(1200);
            const part = lack.slice(i, i + 90), at = [...part.map((k) => points.get(k)), w].map((s) => `${s.lon.toFixed(6)},${s.lat.toFixed(6)}`).join(";");
            const r = await fetch(`https://router.project-osrm.org/table/v1/driving/${at}?destinations=${part.length}&annotations=duration,distance`).catch(() => null);
            if (!r?.ok) { tripError = "도로 경로 서비스가 응답하지 않습니다. 새로고침하면 다시 계산합니다"; break; }
            const j = await r.json(); part.forEach((k, x) => { if (j.durations[x][0] !== null) trips[k] = { km: r1(j.distances[x][0] / 1000), min: round(j.durations[x][0] / 60), est: false, by: "osrm" }; });
            put("trips", trips);
          }
        } else if (keys().odsay && Date.now() > odsayRest) {
          const todo = new Map(); // 하루 한도가 있어 공고마다 가까운 단지만 실제 경로를 찾는다
          for (const n of open) for (const s of [...n.sites.list].sort((a, b) => straight(a, w) - straight(b, w)).slice(0, ["서울", "경기", "인천"].includes(n.sido) ? 3 : 1)) todo.set(tripKey(s, w, p.mode), s);
          let i = 0;
          for (const [k, s] of todo) { i += 1; if (trips[k]) continue; tripStep = `대중교통 경로 찾는 중 ${i}/${todo.size}`; trips[k] = await transit(s, w, keys().odsay); put("trips", trips); }
        }
      }
      for (const k of Object.keys(trips)) if (!used.has(k)) delete trips[k];
      put("trips", trips);
    } catch (e) {
      if (e instanceof Rest) { odsayRest = Date.now() + 2.5 * 3600e3; restNote = e.message; }
      tripError = e instanceof Rest ? e.message : "이동 시간을 계산하지 못했습니다";
    }
    tripping = false; tripStep = "";
    if (again) { again = false; fillTrips(); }
  }

  /* ----- 시세: 내 키로 10년 치 받기 ----- */
  const months = (n) => { const [y, m] = korea().split("-").map(Number), k = y * 12 + m - 1; return Array.from({ length: n }, (_, i) => `${Math.floor((k - i) / 12)}${String((k - i) % 12 + 1).padStart(2, "0")}`); };
  let base = null, job = null, op = 0, gate = 0;
  const OPS = ["RTMSDataSvcAptTradeDev", "RTMSDataSvcAptTrade"];
  const store = () => (base ||= new Promise((ok, no) => { const r = indexedDB.open("home", 1); r.onupgradeneeded = () => r.result.createObjectStore("trades"); r.onsuccess = () => ok(r.result); r.onerror = () => { base = null; no(new Error("이 브라우저에 실거래가를 저장할 수 없습니다")); }; }));
  const ask = (r) => new Promise((ok, no) => { r.onsuccess = () => ok(r.result); r.onerror = () => no(r.error); });
  class Stop extends Error {}
  function parse(text) {
    const x = new DOMParser().parseFromString(text, "text/xml"), one = (e, k) => e.getElementsByTagName(k)[0]?.textContent.trim() || "", code = one(x, "resultCode") || one(x, "returnReasonCode");
    if (code.replace(/0/g, "")) throw new Stop(["20", "30", "31", "32"].includes(code) ? "apply" : code === "22" ? "quota" : `실거래가 응답 오류 ${code}`);
    if (!one(x, "totalCount")) throw new Stop("실거래가 응답을 읽지 못했습니다");
    const items = [...x.getElementsByTagName("item")], rows = [];
    for (const e of items) {
      const price = one(e, "dealAmount").replace(/,/g, ""), area = one(e, "excluUseAr");
      if (one(e, "cdealType") !== "O" && price && area) rows.push([one(e, "aptSeq"), one(e, "aptNm"), one(e, "umdNm"), one(e, "jibun"), +one(e, "buildYear") || 0, Math.round(area * 100) / 100, +price, +one(e, "dealDay") || 1, +one(e, "floor") || 0, one(e, "dealingGbn") === "직거래" ? 1 : 0]);
    }
    return { total: +one(x, "totalCount"), rows, seen: items.length };
  }
  async function download(code, ym, page, j) {
    const key = keys().myhome || ""; let plain = key; try { plain = decodeURIComponent(key); } catch { /* 이미 풀린 키 */ }
    for (let left = 4; ; left -= 1) {
      if (j.stop || j.halt) throw new Stop("");
      const now = Date.now(); gate = Math.max(gate, now) + 200; await sleep(gate - now);
      const r = await fetch(`https://apis.data.go.kr/1613000/${OPS[op]}/get${OPS[op]}?` + new URLSearchParams({ serviceKey: plain, LAWD_CD: code, DEAL_YMD: ym, numOfRows: 1000, pageNo: page })).catch(() => null);
      if (r?.status === 429) { if (r.headers.get("X-RateLimit-Remaining") === "0" || !left) throw new Stop("quota"); gate += 3000; await sleep(3000); continue; }
      const text = r ? await r.text() : "";
      if (text.includes("resultCode") || text.includes("returnReasonCode")) {
        try { return parse(text); } catch (e) { if (e.message === "apply" && op === 0) { op = 1; continue; } if (e.message === "apply") op = 0; throw e; }
      }
      if (r && [401, 403].includes(r.status)) throw new Stop("apply");
      if (left < 3) throw new Stop("실거래가 서버에 연결하지 못했습니다");
      await sleep(1500);
    }
  }
  function lack(j, span) {
    const out = [];
    span.forEach((ym, i) => {
      const old = new Date(Date.now() - (i < 3 ? 3 : i < 13 ? 60 : 9999) * 864e5).toISOString(), want = j.now.filter((c) => (j.have.get(`${c}:${ym}`)?.at || "") < old);
      if (want.length || !j.old.length || j.now.some((c) => j.have.get(`${c}:${ym}`).rows.length)) out.push(...want.map((c) => [c, ym]));
      else out.push(...j.old.filter((c) => !j.have.has(`${c}:${ym}`)).map((c) => [c, ym]));
    });
    return out;
  }
  async function run(j) {
    j.busy = true; j.halt = false; j.note = "";
    try {
      const db = await store();
      for (const span of [months(12), months(120)]) for (let turn = 0; turn < 2; turn += 1) {
        const todo = lack(j, span);
        await Promise.all([0, 1, 2, 3].map(async () => {
          while (todo.length && !j.stop && !j.halt) {
            const [code, ym] = todo.shift(), rows = []; let seen = 0, page = 1, got;
            do { got = await download(code, ym, page, j); rows.push(...got.rows); seen += got.seen; page += 1; } while (seen < got.total && got.seen);
            const v = { at: new Date().toISOString(), rows }; j.have.set(`${code}:${ym}`, v); j.rows.delete(ym); if (j.year.includes(ym)) j.sum = null;
            await ask(db.transaction("trades", "readwrite").objectStore("trades").put(v, `${code}:${ym}`));
          }
        }).map((p) => p.catch((e) => { j.halt = true; throw e; })));
      }
      j.note = "";
    } catch (e) { if (!(e instanceof Stop && !e.message)) j.note = e instanceof Stop ? e.message : "실거래가를 받지 못했습니다"; j.wait = Date.now() + (j.note === "quota" ? 30 : 1) * 60e3; }
    j.busy = false;
  }
  function stopJob() { if (job) job.stop = true; job = null; }
  async function open(k, spec, codes) {
    if (job?.k === k) { if (!job.busy && job.note && Date.now() > job.wait) run(job); return job; } // 멈춘 지역은 쉬었다가 이어서 받는다
    stopJob(); const j = job = { k, now: spec.now, old: spec.old, have: new Map(), rows: new Map(), year: months(12), sum: null, note: "", stop: false, halt: false, busy: true, wait: 0, split: codes.split };
    const s = (await store()).transaction("trades").objectStore("trades");
    await Promise.all([...j.now, ...j.old].map(async (c) => { const range = IDBKeyRange.bound(`${c}:`, `${c}:a`), [ks, vs] = await Promise.all([ask(s.getAllKeys(range)), ask(s.getAll(range))]); ks.forEach((x, i) => j.have.set(x, vs[i])); }));
    j.busy = false; if (!j.stop) run(j);
    return j;
  }
  function modern(split, code, dong) {
    const name = split.names[code];
    return name === "중구" ? (new RegExp(split.yeongjong).test(dong) ? "영종구" : "제물포구") : name === "서구" ? (new RegExp(split.geomdan).test(dong) ? "검단구" : "서해구") : "제물포구";
  }
  function deals(j, span) {
    const out = [], gu = j.k.split("|")[1];
    for (const ym of span) {
      if (j.rows.has(ym)) { for (const x of j.rows.get(ym)) out.push(x); continue; } // 바뀌지 않은 달은 다시 계산하지 않는다
      const part = []; j.rows.set(ym, part);
      const has = (c) => j.have.get(`${c}:${ym}`)?.rows.length, now = j.now.filter(has);
      for (const c of now.length ? now : j.old.filter(has)) for (const d of [...j.have.get(`${c}:${ym}`).rows].sort((a, b) => b[7] - a[7])) if (!j.split.names[c] || modern(j.split, c, d[2]) === gu) part.push([ym, d]);
      for (const x of part) out.push(x);
    }
    return out;
  }
  const median = (a) => { const s = [...a].sort((x, y) => x - y), h = s.length >> 1; return s.length % 2 ? s[h] : (s[h - 1] + s[h]) / 2; };
  const SIZES = [["84", 82, 86], ["59", 57, 61], ["114", 112, 118]];
  function ranking(rows, lo, hi) {
    const homes = new Map(); for (const [, d] of rows) if (!d[9] && d[5] >= lo && d[5] < hi) { const k = d[0] || [d[2], d[3], d[1]].join("|"); if (!homes.has(k)) homes.set(k, []); homes.get(k).push(d); }
    const most = (n) => [...homes.values()].filter((v) => v.length >= n), need = [3, 2, 1].find((n) => most(n).length >= 5) || 1;
    return { need, list: most(need).map((v) => { const l = v[0]; return { key: [l[2], l[3], l[1]].join("|"), name: l[1], dong: l[2], built: l[4] || null, n: v.length, price: round(median(v.map((d) => d[6]))) }; }).sort((a, b) => b.price - a.price || b.n - a.n).slice(0, 5) };
  }
  function summary(rows) {
    const unit = rows.filter(([, d]) => !d[9]).map(([, d]) => d[6] / d[5]);
    if (!unit.length) return { n: 0, p84: null, order: [], tops: {} };
    const tops = {}, order = []; for (const [k, lo, hi] of SIZES) { const t = ranking(rows, lo, hi); if (t.list.length) { tops[k] = t; order.push(k); } }
    return { n: unit.length, p84: round(median(unit) * 84), order, tops };
  }
  function tradesOf(pick, rows) {
    const [dong, jibun] = pick.key.split("|"), name = pick.key.split("|").slice(2).join("|"), same = (d) => d[2] === dong && d[3] === jibun && d[1] === name;
    const seq = new Set(rows.filter(([, d]) => d[0] && same(d)).map(([, d]) => d[0])), mine = rows.filter(([, d]) => seq.has(d[0]) || same(d));
    return { ...pick, direct: mine.filter(([, d]) => d[9]).length, deals: mine.filter(([, d]) => !d[9]).map(([ym, d]) => [`${ym.slice(0, 4)}-${ym.slice(4)}-${String(d[7]).padStart(2, "0")}`, d[6], d[5], d[8]]) };
  }
  async function market(k, apt, area) {
    const codes = await file("codes");
    if (!k) { const m = await file("market"), mine = get("market", {}); const regions = { ...mine, ...m.regions }; return { regions, total: codes.list.length, now: "", note: keys().myhome || Object.keys(m.regions).length ? "" : "nokey" }; }
    const at = codes.list.findIndex((x) => x.k === k), spec = codes.list[at];
    if (!spec) throw new Error("없는 지역입니다");
    const got = await file(`m/${at}`), size = (tops) => (tops[area] ? area : SIZES.map((x) => x[0]).find((x) => tops[x]) || null), choose = (tops) => { const l = tops[size(tops)]?.list || []; return l.find((t) => t.key === apt) || l[0]; };
    if (!keys().myhome) {
      if (!got) return { k, left: 1, months: 12, tops: {}, n: 0, apt: null, note: "이 지역 시세는 아직 모으지 못했습니다. ‘내 정보’에 내 공공데이터포털 키를 넣으면 바로 볼 수 있습니다." };
      const { apts, ...rest } = got, pick = choose(got.tops); return { k, ...rest, area: size(got.tops), left: 0, short: got.months < 120, note: "", apt: pick ? apts[pick.key] : null };
    }
    const j = await open(k, spec, codes), span = months(120), left = new Set(lack(j, span).map((x) => x[1])).size;
    if (!j.sum && !lack(j, months(12)).length) { j.sum = summary(deals(j, months(12))); if (j.sum.order.length) put("market", { ...get("market", {}), [k]: { p84: j.sum.p84, n: j.sum.n, top: j.sum.tops[j.sum.order[0]].list[0].name } }); }
    const sum = j.sum || got || { n: 0, p84: null, tops: {} }, pick = choose(sum.tops), at0 = korea();
    return { k, at: at0, left, months: 120, from: span[119], n: sum.n, p84: sum.p84, tops: sum.tops, area: size(sum.tops), note: j.note, apt: pick ? (j.sum ? tradesOf(pick, deals(j, span)) : got.apts[pick.key]) : null };
  }

  /* ----- 화면이 부르는 이름 ----- */
  const routes = {
    "/api/auth": () => ({ ready: true, open: true }),
    "/api/regions": () => file("regions"), "/api/map": () => fetch("map.json").then((r) => r.json()), "/api/news": () => file("news"), "/api/notices": notices,
    "/api/config": (j) => (j ? saveConfig(j) : { people: people(), keys: { odsay: Boolean(keys().odsay), myhome: Boolean(keys().myhome) } }),
    "/api/status": async () => {
      const s = await file("status", true), was = await (files.get("notices") || Promise.resolve(null));
      if (was && was.at !== s.at) for (const n of ["notices", "news", "market", "codes", ...[...files.keys()].filter((x) => x.startsWith("m/"))]) files.delete(n);
      return { ...s, today: korea(), busy: tripping, step: tripStep, sources: [...s.sources, ...(tripError ? [{ name: "이동 시간 계산", count: 0, ok_at: null, error: tripError }] : [])] };
    },
    "/api/refresh": () => { files.clear(); fillTrips(); return { ok: true }; },
    "/api/star": (j) => { const s = get("stars", {}); if (j.on) s[j.id] = 1; else for (const i of j.ids) delete s[i]; put("stars", s); return { ok: true }; },
    "/api/mine": (j) => {
      const all = get("notes", {}), step = STEPS.includes(j.step) ? j.step : "", memo = String(j.memo || "").trim().slice(0, 1000);
      for (const i of j.ids) delete all[i];
      if (step || memo) all[j.id] = { id: j.id, at: new Date().toISOString(), step, who: String(j.who || "").slice(0, 30), memo };
      put("notes", all); return { ok: true };
    },
    "/api/market": (j, q) => { if (j) { files.delete("market"); stopJob(); return { ok: true }; } return market(q.get("k"), q.get("apt"), q.get("area")); },
  };

  /* ----- 내 자료 옮기기와 지우기 ----- */
  document.addEventListener("DOMContentLoaded", () => {
    const $ = (s) => document.querySelector(s), say = (t) => { $("#keep-msg").textContent = t; };
    $("#keep-save").onclick = () => {
      const a = document.createElement("a"), url = URL.createObjectURL(new Blob([JSON.stringify({ app: "내집마련", people: people(), stars: get("stars", {}), notes: get("notes", {}) })], { type: "application/json" }));
      a.href = url; a.download = `내집마련-${korea()}.json`; a.click(); setTimeout(() => URL.revokeObjectURL(url), 5000); say("파일로 저장했습니다. 개인 정보가 들어 있으니 다른 사람에게 보내지 마세요. API 키는 넣지 않았습니다.");
    };
    $("#keep-load").onchange = async (e) => {
      try {
        const j = JSON.parse(await e.target.files[0].text()); if (j.app !== "내집마련") throw new Error();
        const at = j.people.map((p) => p.work_at), next = clean(j.people).map((p, i) => (p.work && Number.isFinite(at[i]?.lat) && Number.isFinite(at[i]?.lon) ? { ...p, work_at: { lat: at[i].lat, lon: at[i].lon, how: String(at[i].how || ""), label: String(at[i].label || "") } } : p));
        const notes = {}; for (const [i, m] of Object.entries(j.notes || {})) notes[i] = { id: i, at: String(m.at || ""), step: STEPS.includes(m.step) ? m.step : "", who: String(m.who || "").slice(0, 30), memo: String(m.memo || "").slice(0, 1000) };
        if (!confirm("이 기기에 저장된 내 정보·관심·기록을 파일 내용으로 바꿀까요?")) return;
        put("people", next); put("stars", Object.fromEntries(Object.keys(j.stars || {}).map((i) => [i, 1]))); put("notes", notes); location.reload();
      } catch { say("이 사이트에서 저장한 파일이 아닙니다."); } finally { e.target.value = ""; }
    };
    $("#keep-clear").onclick = () => {
      if (!confirm("이 기기에 저장된 내 정보, 관심 공고, 신청 기록, API 키를 모두 지웁니다. 되돌릴 수 없습니다. 지울까요?")) return;
      stopJob(); for (const k of Object.keys(localStorage)) if (k.startsWith("home.") || OTHERS.includes(k)) localStorage.removeItem(k);
      const done = () => location.reload(), close = base ? base.then((d) => d.close(), () => {}) : Promise.resolve(); close.then(() => { const r = indexedDB.deleteDatabase("home"); r.onsuccess = r.onerror = r.onblocked = done; });
    };
    $("#person-add").onclick = () => { const box = $("#people"), n = box.children.length; if (n < 4) box.append(personFields({ name: n === 1 ? "배우자" : `${n + 1}번째`, mode: "car" }, Date.now())); };
    $("#key-clear").onclick = () => { put("keys", {}); stopJob(); for (const x of document.querySelectorAll("[name=odsay], [name=myhome]")) { x.value = ""; x.placeholder = "없음"; } say("API 키를 지웠습니다."); };
  });
  return async (path, body) => { const [name, q] = path.split("?"); if (!routes[name]) throw new Error("이 사이트에서는 쓸 수 없는 기능입니다"); return routes[name](body, new URLSearchParams(q)); };
})();