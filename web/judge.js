"use strict";
/* 예상 순위·가점·소득 비교. judge.py 와 같은 규칙이고, 이 기기 안에서만 계산한다. 규칙을 바꾸면 두 파일을 함께 고친다. */
window.judge = (() => {
  const GROUPS = [["서울", "인천", "경기"], ["대전", "세종", "충남"], ["충북"], ["광주", "전남"], ["전북"], ["대구", "경북"], ["부산", "울산", "경남"], ["강원"], ["제주"]];
  const CAPITAL = GROUPS[0], METRO = ["인천", "대전", "광주", "대구", "울산"], HEAD = 579278;
  const DEPOSIT = [[85, [300, 250, 200]], [102, [600, 400, 300]], [135, [1000, 700, 400]], [9999, [1500, 1000, 500]]];
  const MONEY = { ok: "소득·자산 충족", part: "소득·자산은 유형별로 다름", over: "소득·자산 초과", need: "소득·자산 입력 필요" };
  const none = (v) => v === null || v === undefined, has = (v) => !none(v);
  /** 파이썬 round 와 같게 .5 는 짝수로 */
  const round = (x) => { const f = Math.floor(x), d = x - f; return d > 0.5 || (d === 0.5 && f % 2) ? f + 1 : f; };
  const comma = (v) => round(v).toLocaleString("en-US");
  const day = (s) => { const m = /^(\d{4})-(\d\d)-(\d\d)$/.exec(s || ""); return m ? { y: +m[1], m: +m[2], d: +m[3], s } : null; };
  const iso = (y, m, d) => day(`${y}-${String(m).padStart(2, "0")}-${String(d).padStart(2, "0")}`);
  const years = (a, b) => b.y - a.y - (b.m < a.m || (b.m === a.m && b.d < a.d) ? 1 : 0);
  const months = (a, b) => (b.y - a.y) * 12 + b.m - a.m - (b.d < a.d ? 1 : 0);
  const res = (level, rank, why, more) => ({ level, rank, why, ...more });

  /** 직접 적은 거주 시·군이 공고의 시·군과 같은지. ‘수원’, ‘수원시 영통구’도 수원시로 본다. */
  const sameCity = (typed, city) => { const t = (typed || "").trim().split(/\s+/)[0]; return Boolean(t) && (t === city || t === city.replace(/[시군]$/, "")); };
  function local(p, n) {
    if (p.sido === n.home) return ["경기", "전북", "충남", "충북", "강원"].includes(n.home) && n.city && !sameCity(p.city, n.city) ? "기타지역" : "해당지역";
    return GROUPS.some((g) => g.includes(n.home) && g.includes(p.sido)) ? "기타지역" : null;
  }
  function score(p, on) {
    const birth = day(p.birth), opened = day(p.account_open);
    if (!birth || !opened || none(p.homeless)) return null;
    let start = null;
    if (p.homeless) {
      const wed = p.married ? day(p.married_on) : null, since = day(p.homeless_since);
      start = iso(birth.y + 30, birth.m, Math.min(birth.d, 28));
      if (wed && wed.s < start.s) start = wed;
      if (since && since.s > start.s) start = since;
    }
    const home = start && start.s <= on.s ? Math.min(32, 2 * (years(start, on) + 1)) : 0, family = Math.min(35, 5 + 5 * (p.dependents || 0));
    const m = months(opened, on); let account = m < 6 ? 1 : m < 12 ? 2 : Math.min(17, Math.floor(m / 12) + 2);
    if (p.married && day(p.spouse_account_open)) { const s = months(day(p.spouse_account_open), on); account = Math.min(17, account + (s >= 24 ? 3 : s >= 12 ? 2 : 1)); }
    return { total: home + family + account, home, family, account };
  }
  function missing(p, fields) {
    const names = { sido: "거주지", birth: "생년월일", homeless: "무주택 여부", account_open: "청약통장 가입일", payments: "납입 횟수", deposit: "통장 납입금액", householder: "세대주 여부" };
    return fields.filter((f) => none(p[f]) || p[f] === "").map((f) => names[f]);
  }
  const ownOf = (p) => has(p.own_income) ? p.own_income : p.family === 1 && has(p.income) ? p.income : null;
  function purse(p, n, mate, now) {
    const t = n.title + (n.sub || ""), fam = p.family ?? null, own = ownOf(p);
    const house = { family: fam, income: has(p.income) ? p.income : fam === 1 ? own : null, asset: p.asset ?? null, car: p.car ?? null, who: "가구" };
    if (t.includes("신혼") && p.engaged && !p.married && mate) {
      const his = ownOf(mate), both = (k, f) => has(p[k]) && has(mate[k]) ? f(p[k], mate[k]) : null;
      return { family: 2, income: has(own) && has(his) ? own + his : null, asset: both("asset", (a, b) => a + b), car: both("car", Math.max), who: "두 사람", rough: fam !== 1 || mate.family !== 1 };
    }
    const birth = day(p.birth), age = birth && years(birth, day(n.posted) || now);
    if (birth && age >= 19 && age <= 39 && !p.married && !p.householder && (fam || 2) > 1 && has(own) && /청년|행복주택|안심주택/.test(t)) return { family: 1, income: own, asset: p.asset ?? null, car: p.car ?? null, who: "본인", rough: true };
    return house;
  }
  function money(p, n, mate, now) {
    const lim = n.limits || {}, full0 = (x) => x && (typeof x !== "object" || Object.keys(x).length > 0);
    if (!["공공임대", "민간임대"].includes(n.kind) || !["income", "asset", "car", "free"].some((k) => full0(lim[k]))) return null;
    const w = purse(p, n, mate, now), states = [], lines = [], lack = [], put = (s, t) => { states.push(s); lines.push(t); };
    const man = (v) => v >= 10000 ? `${Math.floor(v / 10000)}억${v % 10000 ? ` ${Math.trunc(v % 10000).toLocaleString("en-US")}만원` : "원"}` : `${comma(v)}만원`;
    if (!full0(lim.income)) lim.free ? put("ok", "소득을 보지 않는 자격완화 공고입니다") : put("part", "소득 기준은 공고문에서 자동으로 읽지 못했습니다. 원본에서 확인하세요");
    for (const [base, table] of Object.entries(lim.income || {}).slice(0, 1)) {
      if (none(w.income) || !w.family) { if (!w.family) lack.push("가구원 수"); if (none(w.income)) lack.push("월소득"); continue; }
      const size = w.family, key = table[size] ? String(size) : Object.keys(table).sort((a, b) => Math.abs(a - size) - Math.abs(b - size)).find((k) => +k >= 3 && size >= 3);
      if (!key) { put("part", `공고문에서 ${size}인 가구의 소득 기준을 찾지 못했습니다`); continue; }
      let full = table[key][0][1] / table[key][0][0] * 100;
      if (size > +key) {
        if (key !== "6" || base.startsWith("기준")) { put("part", `${size}인 가구의 소득 기준은 공고문에서 확인하세요`); continue; }
        full += HEAD * (size - 6);
      }
      const rate = w.income * 1e6 / full, tiers = table[key].map((x) => x[0]), last = tiers[tiers.length - 1];
      const text = `${w.who} 월소득 ${man(w.income)}은 ${size}인 ${base}의 약 ${round(rate)}%`, [low, high] = tiers.length > 1 ? ["가장 낮은 기준", "가장 높은 기준"] : ["기준", "기준"];
      const steps = tiers.length <= 4 ? tiers.join("·") + "%" : `${tiers[0]}~${last}%`;
      if (rate <= tiers[0]) put("ok", `${text}로, 공고문의 ${low}(${tiers[0]}%, ${man(round(full * tiers[0] / 1e6))}) 이하입니다`);
      else if (rate > last) put("over", `${text}로, 공고문의 ${high}(${last}%, ${man(round(full * last / 1e6))})을 넘습니다`);
      else put("part", `${text}입니다. 공고문의 기준(${steps}) 가운데 어느 것이 적용되는지는 유형·순위·맞벌이 여부에 따라 다릅니다`);
    }
    for (const [k, name] of [["asset", "총자산"], ["car", "자동차가액"]]) {
      const have = lim[k];
      if (!have || !have.length) continue;
      if (none(w[k])) { lack.push(name); continue; }
      const last = have[have.length - 1], mine = `${name} ${man(w[k])}`, steps = have.length <= 3 ? have.map(man).join("·") : `${man(have[0])} ~ ${man(last)}`;
      if (k === "car" && w[k] === 0) put("ok", "자동차 없음");
      else if (w[k] <= have[0]) put("ok", `${mine} (기준 ${steps} 이하)`);
      else if (w[k] > last && !w.rough) put("over", `${mine}은 기준 ${man(last)}을 넘습니다`);
      else put("part", `${mine}. 공고문의 기준은 ${steps}입니다` + (w.rough ? ". 가족 재산이 섞였다면 심사 대상자의 몫만 따로 확인하세요" : "로 유형마다 다릅니다"));
    }
    if (lack.length) lines.push("입력 필요: " + [...new Set(lack)].join(", "));
    const state = states.includes("over") ? "over" : lack.length ? "need" : states.includes("part") ? "part" : "ok";
    let label = MONEY[state];
    if (state === "part" && !full0(lim.income) && states.filter((x) => x === "part").length === 1) label = "소득 기준 확인 필요";
    if (!full0(lim.asset) && !lim.free) { lines.push("총자산 기준은 공고문에서 자동으로 읽지 못했습니다. 원본에서 확인하세요"); if (state === "ok") label = "소득 충족·자산 확인"; }
    return { state, label, lines };
  }
  function rank(p, n, mate, now) {
    now = day(now); const r = rank0(p, n, now), m = money(p, n, mate, now);
    if (!m || r.level === "no" || r.level === "need") return r;
    r.money = m;
    if (m.state !== "over") return r;
    if (n.kind === "민간임대") return { ...r, level: "warn", rank: "소득·자산 확인", why: [...r.why, "특별공급의 소득·자산 기준을 넘습니다. 일반공급 요건은 공고문에서 확인하세요"] };
    if (n.title.includes("완화")) return { ...r, level: "warn", rank: "소득·자산 확인", why: [...r.why, "자격완화 공고라 순위에 따라 기준을 넘어도 신청할 수 있는 경우가 있습니다"] };
    return { ...r, level: "no", rank: "소득·자산 초과" };
  }
  function rank0(p, n, now) {
    if (!p.sido) return res("need", "정보 필요", ["거주지를 입력해 주세요"]);
    const on = day(n.posted) || now, kind = n.kind, sub = n.sub || "", title = n.title, birth = day(p.birth), age = birth ? years(birth, on) : null;
    if (has(age) && age < 19) return res("no", "신청 어려움", ["만 19세 이상 성년자부터 신청할 수 있습니다"]);
    const loc = local(p, n), here = `${p.sido} ${p.city || ""}`.trim();
    if (kind === "무순위") {
      if (sub.includes("임의")) return res("ok", "순위 없음·추첨", ["임의공급은 보통 청약통장·거주지 제한이 없습니다", "세부 자격은 공고문 확인"]);
      const why = ["청약통장이 필요 없고 추첨으로 뽑습니다"];
      if (none(p.homeless)) return res("need", "정보 필요", [...why, "무주택 여부를 입력해 주세요"]);
      if (!p.homeless) return res("no", "신청 어려움", ["무순위·재공급은 무주택자만 신청하는 공고가 일반적입니다"]);
      if (loc === "해당지역") return res("ok", "순위 없음·추첨", [...why, `${here} 거주로 지역 조건도 맞을 가능성이 큽니다`]);
      if (sub.includes("불법행위")) return res("no", "신청 어려움", ["불법행위 재공급은 해당 시·군 거주자로 제한되는 것이 일반적입니다", "공고문에서 거주 요건 확인"]);
      return res("warn", "거주 요건 확인", [...why, "거주지 제한은 지자체가 정하므로 공고문의 거주 요건을 확인하세요"]);
    }
    if (kind === "민간분양" && n.source === "ah3") {
      const why = ["청약통장 없이 만 19세 이상이면 신청하고 추첨으로 뽑습니다"];
      if (loc !== "해당지역") why.push("지역 우선 물량이 있으면 해당 시·군 거주자가 먼저입니다");
      return res("ok", "순위 없음·추첨", why);
    }
    if (kind === "민간임대") {
      const why = ["청약통장이 필요 없고 유형별 추첨이 일반적입니다"];
      if (none(p.homeless)) return res("need", "정보 필요", [...why, "무주택 여부를 입력해 주세요"]);
      if (!p.homeless) return res("no", "신청 어려움", ["공공지원 민간임대는 무주택자가 대상입니다"]);
      return res("ok", "순위 없음·추첨", [...why, ...youth(p, age), "소득·차량 기준은 공고문 확인"]);
    }
    if (kind === "공공임대") {
      if (none(p.homeless)) return res("need", "정보 필요", ["무주택 여부를 입력해 주세요"]);
      if (!p.homeless) return res("no", "신청 어려움", ["공공임대는 무주택세대구성원이 대상입니다"]);
      const why = youth(p, age), t = title + sub;
      if (t.includes("신혼") && !p.married && !p.engaged) return res("no", "신청 어려움", ["신혼부부·예비신혼부부 대상 공고입니다", "결혼 예정이면 내 정보에서 표시해 주세요"]);
      if (t.includes("청년") && !t.includes("신혼") && has(age) && !(age >= 19 && age <= 39)) return res("no", "신청 어려움", ["만 19~39세 청년 대상 공고입니다"]);
      why.push(loc === "해당지역" ? `${here} 거주로 지역 우선순위에 유리합니다` : loc ? "다른 시·군 거주자는 후순위이거나 직장 소재지로 인정받아야 할 수 있습니다" : "거주지가 달라 직장·학교가 해당 지역이 아니면 후순위일 수 있습니다", "같은 조건이면 순위는 공고문의 순위표에 따라 정해집니다");
      return res(loc === "해당지역" ? "ok" : "info", "공고문 순위표 확인", why);
    }
    if (title.includes("선착순")) return res("ok", "순위 없음·선착순", ["선착순 계약은 청약 순위와 무관합니다", "무주택·거주 요건은 공고문 확인"]);
    if (!loc) return res("no", "신청 어려움", [`${n.home} 일반 분양은 해당·인근 지역 거주자만 신청할 수 있습니다 (현재 ${here})`, "혁신도시 등 전국 청약이 가능한 예외 단지는 공고문에 표시됩니다"]);
    const isPublic = kind === "공공분양", lack = missing(p, ["birth", "homeless", "account_open", isPublic ? "payments" : "deposit", "householder"]);
    if (lack.length) return res("need", `정보 필요 (${loc})`, ["입력 필요: " + lack.join(", ")], { loc });
    const flags = n.flags || "", hot = /투기과열|청약과열/.test(flags), cap = CAPITAL.includes(n.home), need = hot ? 24 : cap ? 12 : 6, m = months(day(p.account_open), on), bad = [], why = [];
    if (isPublic && !p.homeless) return res("no", "신청 어려움", ["공공분양(국민주택)은 세대원 모두 무주택이어야 합니다"], { loc });
    m < need ? bad.push(`통장 가입 ${m}개월 (1순위 ${need}개월 필요)`) : why.push(`통장 가입 ${m}개월 (기준 ${need}개월 충족)`);
    let max_area = null;
    if (isPublic) (p.payments < need ? bad : why).push(`납입 ${p.payments}회 (기준 ${need}회)`);
    else {
      const col = ["서울", "부산"].includes(p.sido) ? 0 : METRO.includes(p.sido) ? 1 : 2, amt = p.deposit, fit = DEPOSIT.filter(([, v]) => amt >= v[col]).map(([a]) => a);
      max_area = fit.length ? fit[fit.length - 1] : 0;
      const areas = (n.units || []).map((u) => u.area).filter(Boolean), small = areas.length ? Math.min(...areas) : 0;
      if (!fit.length) bad.push(`예치금 ${amt}만원 (${here} 기준 85㎡ 이하 ${DEPOSIT[0][1][col]}만원 필요)`);
      else if (small > max_area) bad.push(`예치금 ${amt}만원은 ${max_area}㎡ 이하까지만 가능`);
      else why.push(`예치금 ${amt}만원 → ${max_area === 9999 ? "모든 면적" : `${max_area}㎡ 이하`} 신청 가능`);
    }
    if (hot) {
      if (!p.householder) bad.push("규제지역 1순위는 세대주만 가능");
      if (p.won_5y) bad.push("규제지역은 5년 내 당첨 세대 1순위 제한");
      if (!isPublic && (p.houses || 0) >= 2) bad.push("규제지역은 2주택 이상 1순위 제한");
      why.push("규제지역은 해당지역 인정에 일정 기간 이상 거주가 필요할 수 있습니다");
    }
    if (loc === "기타지역") why.push("해당 지역 거주자에게 먼저 공급된 뒤 남은 물량을 받습니다");
    const more = { loc, score: isPublic ? null : score(p, on), max_area };
    return bad.length ? res("warn", `2순위 (${loc})`, [...bad, ...why], more) : res("ok", `1순위 (${loc})`, why, more);
  }
  function special(p, n, r, now) {
    if (!["민간분양", "공공분양", "무순위"].includes(n.kind) || r.level === "no" || !p.sido) return [];
    const kinds = new Map();
    for (const u of n.units || []) for (const [k, v] of Object.entries(u.special_by || {})) kinds.set(k, (kinds.get(k) || 0) + v);
    for (const row of n.schedule || []) for (const x of row.names || []) {
      const k = x.startsWith("노부모") ? "노부모" : x.startsWith("신생아") ? "신생아" : x;
      if (["다자녀", "신혼부부", "생애최초", "노부모", "신생아", "청년"].includes(k) && !kinds.has(k)) kinds.set(k, null);
    }
    const on = day(n.posted) || day(now), isPublic = n.kind === "공공분양", birth = day(p.birth), wed = day(p.married_on), age = birth ? years(birth, on) : null, kids = p.kids || 0;
    const out = [...kinds].map(([kind, count]) => {
      let fit = false, why;
      if (kind === "신혼부부") {
        if (p.married && (!wed || years(wed, on) < 7)) { fit = true; why = wed ? "혼인 7년 이내" : "혼인신고일이 7년 이내인지 확인"; }
        else if (p.engaged && !p.married) { fit = isPublic; why = isPublic ? "결혼 예정(예비신혼부부)" : "민영주택은 혼인신고를 해야 합니다"; }
        else why = "혼인 7년 이내인 부부 대상";
      } else if (kind === "생애최초") { fit = p.first ?? null; why = fit ? "세대원 모두 집을 가진 적이 없음. 소득세 5년 납부도 확인" : "세대원 모두 집을 가진 적이 없어야 합니다"; }
      else if (kind === "신생아") { fit = p.baby ?? null; why = `2세 미만 자녀(임신 포함)${fit ? "" : "가 있어야 합니다"}`; }
      else if (kind === "다자녀") { fit = none(p.kids) ? null : kids >= 2; why = fit ? `미성년 자녀 ${kids}명` : "미성년 자녀 2명 이상 대상"; }
      else if (kind === "청년") { fit = p.married ? false : none(age) ? null : age >= 19 && age <= 39; why = `만 19~39세 미혼${fit ? "" : " 대상"}`; }
      else { fit = null; why = kind === "노부모" ? "만 65세 이상 부모를 3년 이상 모신 무주택 세대주 대상" : "기관의 추천이나 별도 자격이 필요합니다"; }
      if (p.homeless === false) { fit = false; why = "세대원 모두 무주택이어야 합니다"; }
      else if (fit && none(p.homeless)) { fit = null; why = "세대원 모두 무주택이어야 합니다"; }
      return { kind, count, fit, why };
    });
    const at = (x) => (x.fit ? 0 : none(x.fit) ? 1 : 2);
    return out.sort((a, b) => at(a) - at(b));
  }
  /** 접수 일정표에서 이 사람이 신청하는 날 */
  function when(p, n, r) {
    const find = (who) => (n.schedule || []).find((x) => x.who === who);
    const row = (/^[12]순위/.test(r.rank) && find(r.rank.slice(0, 3))) || (["ok", "warn"].includes(r.level) && find("일반공급"));
    if (!row) return null;
    const days = row.days; let pick;
    if (r.loc === "해당지역" || days.length === 1) pick = days[0];
    else if (r.loc === "기타지역") pick = (p.sido === "경기" && days.find((x) => x[0] === "기타경기")) || days[days.length - 1];
    else pick = ["", days.map((x) => x[1]).sort()[0], days.map((x) => x[2]).sort().pop()];
    return { who: row.who, start: pick[1], end: pick[2] };
  }
  function youth(p, age) {
    if (none(age)) return ["생년월일을 입력하면 청년 유형(만 19~39세) 해당 여부를 알려드립니다"];
    const out = [];
    if (age >= 19 && age <= 39 && !p.married) out.push(`만 ${age}세 미혼 → 청년 유형 해당`);
    if (p.engaged && !p.married) out.push("결혼 예정 → 예비신혼부부 유형도 가능");
    if (p.married) out.push("혼인 7년 이내면 신혼부부 유형 가능");
    return out;
  }
  function outlook(r, ch) {
    if (r.level === "no") return { tier: "해당 없음" };
    if (!ch) return { tier: "자료 없음" };
    let tier = ch.tier; const notes = [];
    if (r.rank.startsWith("2순위") && ch.rate >= 1) { tier = "매우 낮음"; notes.push("1순위에서 마감되면 2순위는 기회가 없습니다"); }
    if (r.loc === "기타지역" && ch.rate > 1 && "other_open" in ch) {
      notes.push(`비교 단지 ${ch.sites}곳 중 ${ch.other_open}곳에서 기타지역까지 물량이 돌아갔습니다`);
      if (ch.other_open === 0) tier = "매우 낮음";
    }
    if (r.score && ch.min_score) {
      notes.push(`내 가점 ${r.score.total}점 / 비교 단지 최저 당첨가점 중앙값 ${ch.min_score}점`);
      if (r.score.total >= ch.min_score && ["낮음", "보통"].includes(tier) && r.loc === "해당지역") tier = "높음";
    }
    return { tier, notes };
  }
  return { rank, outlook, when, special, round };
})();