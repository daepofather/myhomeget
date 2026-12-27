"""두 사람의 예상 순위·가점과 당첨 참고 정보.

기준은 청약홈 '청약제도안내'(청약자격·청약통장·당첨자 선정, 2026-12-26 확인)이다.
실제 자격은 공고문이 우선하므로 결과는 모두 '예상'이고, 정보가 없으면 추측하지 않고
무엇이 필요한지 돌려준다.

level: ok(신청 가능) / warn(조건부·2순위) / no(신청 어려움) / need(정보 필요) / info(공고문 확인)
"""
import re
from datetime import date
from statistics import median

GROUPS = [{"서울", "인천", "경기"}, {"대전", "세종", "충남"}, {"충북"}, {"광주", "전남"}, {"전북"},
          {"대구", "경북"}, {"부산", "울산", "경남"}, {"강원"}, {"제주"}]
CAPITAL = GROUPS[0]
METRO = {"인천", "대전", "광주", "대구", "울산"}
DEPOSIT = [(85, (300, 250, 200)), (102, (600, 400, 300)), (135, (1000, 700, 400)), (9999, (1500, 1000, 500))]


def _d(s):
    try:
        return date.fromisoformat(s) if s else None
    except ValueError:
        return None


def years(a, b):
    return b.year - a.year - ((b.month, b.day) < (a.month, a.day))


def months(a, b):
    return (b.year - a.year) * 12 + b.month - a.month - (b.day < a.day)


def same_city(typed, city):
    """직접 적은 거주 시·군이 공고의 시·군과 같은지. ‘수원’, ‘수원시 영통구’도 수원시로 본다."""
    t = (typed or "").split()
    return bool(t) and (t[0] == city or t[0] == re.sub("[시군]$", "", city))


def local(p, n):
    """'해당지역' / '기타지역' / None(신청 불가 지역)"""
    s, c = n.get("sido"), n.get("city")
    if p.get("sido") == s:
        if s in ("경기", "전북", "충남", "충북", "강원") and c and not same_city(p.get("city"), c):
            return "기타지역"
        return "해당지역"
    return "기타지역" if any(s in g and p.get("sido") in g for g in GROUPS) else None


def score(p, on):
    """가점(84점 만점). 계산에 필요한 정보가 없으면 None."""
    birth, opened = _d(p.get("birth")), _d(p.get("account_open"))
    if not birth or not opened or p.get("homeless") is None:
        return None
    start = None
    if p["homeless"]:
        at30 = date(birth.year + 30, birth.month, min(birth.day, 28))
        wed = _d(p.get("married_on")) if p.get("married") else None
        start = min(at30, wed) if wed else at30
        since = _d(p.get("homeless_since"))
        start = max(start, since) if since else start
    home = min(32, 2 * (years(start, on) + 1)) if start and start <= on else 0
    fam = min(35, 5 + 5 * int(p.get("dependents") or 0))
    m = months(opened, on)
    acc = 1 if m < 6 else 2 if m < 12 else min(17, m // 12 + 2)
    if p.get("married") and _d(p.get("spouse_account_open")):
        sm = months(_d(p["spouse_account_open"]), on)
        acc = min(17, acc + (3 if sm >= 24 else 2 if sm >= 12 else 1))
    return {"total": home + fam + acc, "home": home, "family": fam, "account": acc}


def _missing(p, fields):
    names = {"sido": "거주지", "birth": "생년월일", "homeless": "무주택 여부", "account_open": "청약통장 가입일",
             "payments": "납입 횟수", "deposit": "통장 납입금액", "householder": "세대주 여부"}
    return [names[f] for f in fields if p.get(f) in (None, "")]


def _res(level, rank, why, **kw):
    return dict(level=level, rank=rank, why=why, **kw)


HEAD = 579278       # 6인을 넘으면 한 사람마다 더하는 도시근로자 월평균소득(원)
MONEY = {"ok": "소득·자산 충족", "part": "소득·자산은 유형별로 다름", "over": "소득·자산 초과", "need": "소득·자산 입력 필요"}


def purse(p, n, mate=None):
    """공고가 보는 단위(가구, 청년 본인, 예비부부)로 추린 소득과 자산. rough 는 가구 자산밖에 몰라 실제보다 클 수 있다는 뜻."""
    t, fam = n["title"] + (n.get("sub") or ""), p.get("family")
    own = p.get("own_income") if p.get("own_income") is not None else p.get("income") if fam == 1 else None
    house = {"family": fam, "income": p.get("income") if p.get("income") is not None else own if fam == 1 else None,
             "asset": p.get("asset"), "car": p.get("car"), "who": "가구"}
    if "신혼" in t and p.get("engaged") and not p.get("married") and mate:
        his = mate.get("own_income") if mate.get("own_income") is not None else mate.get("income") if mate.get("family") == 1 else None
        both = lambda k, f: f(p[k], mate[k]) if p.get(k) is not None and mate.get(k) is not None else None
        return {"family": 2, "income": own + his if own is not None and his is not None else None, "asset": both("asset", lambda a, b: a + b),
                "car": both("car", max), "who": "두 사람", "rough": fam != 1 or mate.get("family") != 1}
    birth = _d(p.get("birth"))
    young = birth and 19 <= years(birth, _d(n.get("posted")) or date.today()) <= 39 and not p.get("married") and not p.get("householder")
    if young and (fam or 2) > 1 and own is not None and ("청년" in t or "행복주택" in t or "안심주택" in t):
        return {"family": 1, "income": own, "asset": p.get("asset"), "car": p.get("car"), "who": "본인", "rough": True}
    return house


def money(p, n, mate=None):
    """공고문에 적힌 소득·자산 기준과 견준 결과 {state, label, lines}. 기준을 읽지 못한 공고는 None.
    공고문에는 유형·순위별 기준이 여럿이라, 가장 낮은 기준 이하면 충족, 가장 높은 기준을 넘으면 초과, 그 사이는 '유형별로 다름'이다."""
    lim = n.get("limits") or {}
    if n["kind"] not in ("공공임대", "민간임대") or not any(lim.get(k) for k in ("income", "asset", "car", "free")):
        return None
    w, states, lines, lack = purse(p, n, mate), [], [], []
    man = lambda v: f"{int(v // 10000)}억" + (f" {int(v % 10000):,}만원" if v % 10000 else "원") if v >= 10000 else f"{v:,.0f}만원"

    def put(state, text):
        states.append(state)
        lines.append(text)
    if not lim.get("income"):
        put(*("ok", "소득을 보지 않는 자격완화 공고입니다") if lim.get("free") else ("part", "소득 기준은 공고문에서 자동으로 읽지 못했습니다. 원본에서 확인하세요"))
    for base, table in list((lim.get("income") or {}).items())[:1]:
        if w["income"] is None or not w["family"]:
            lack += ["가구원 수"] * (not w["family"]) + ["월소득"] * (w["income"] is None)
            continue
        size = w["family"]
        key = str(size) if str(size) in table else next((k for k in sorted(table, key=lambda k: abs(int(k) - size)) if int(k) >= 3 and size >= 3), None)
        if not key:
            put("part", f"공고문에서 {size}인 가구의 소득 기준을 찾지 못했습니다")
            continue
        p0, w0 = table[key][0]
        full = w0 / p0 * 100                          # 표에 적힌 금액을 비율로 나눠 100% 금액을 되돌린다
        if size > int(key):
            if key != "6" or base.startswith("기준"):
                put("part", f"{size}인 가구의 소득 기준은 공고문에서 확인하세요")
                continue
            full += HEAD * (size - 6)
        rate, tiers = w["income"] * 1e6 / full, [x[0] for x in table[key]]
        text = f"{w['who']} 월소득 {man(w['income'])}은 {size}인 {base}의 약 {rate:.0f}%"
        low, high = ("가장 낮은 기준", "가장 높은 기준") if len(tiers) > 1 else ("기준", "기준")
        steps = "·".join(f"{x}" for x in tiers) + "%" if len(tiers) <= 4 else f"{tiers[0]}~{tiers[-1]}%"
        if rate <= tiers[0]:
            put("ok", f"{text}로, 공고문의 {low}({tiers[0]}%, {man(round(full * tiers[0] / 1e6))}) 이하입니다")
        elif rate > tiers[-1]:
            put("over", f"{text}로, 공고문의 {high}({tiers[-1]}%, {man(round(full * tiers[-1] / 1e6))})을 넘습니다")
        else:
            put("part", f"{text}입니다. 공고문의 기준({steps}) 가운데 어느 것이 적용되는지는 유형·순위·맞벌이 여부에 따라 다릅니다")
    for k, name in (("asset", "총자산"), ("car", "자동차가액")):
        have = lim.get(k)
        if not have:
            continue
        if w[k] is None:
            lack.append(name)
            continue
        mine, steps = f"{name} {man(w[k])}", "·".join(man(x) for x in have) if len(have) <= 3 else f"{man(have[0])} ~ {man(have[-1])}"
        if k == "car" and w[k] == 0:
            put("ok", "자동차 없음")
        elif w[k] <= have[0]:
            put("ok", f"{mine} (기준 {steps} 이하)")
        elif w[k] > have[-1] and not w.get("rough"):
            put("over", f"{mine}은 기준 {man(have[-1])}을 넘습니다")
        else:
            put("part", f"{mine}. 공고문의 기준은 {steps}입니다" + (". 가족 재산이 섞였다면 심사 대상자의 몫만 따로 확인하세요" if w.get("rough") else "로 유형마다 다릅니다"))
    if lack:
        lines.append("입력 필요: " + ", ".join(dict.fromkeys(lack)))
    state = "over" if "over" in states else "need" if lack else "part" if "part" in states else "ok"
    label = MONEY[state]
    if state == "part" and not lim.get("income") and states.count("part") == 1:
        label = "소득 기준 확인 필요"
    if not lim.get("asset") and not lim.get("free"):
        lines.append("총자산 기준은 공고문에서 자동으로 읽지 못했습니다. 원본에서 확인하세요")
        label = "소득 충족·자산 확인" if state == "ok" else label
    return {"state": state, "label": label, "lines": lines}


def rank(p, n, mate=None):
    """공고 하나에 대한 한 사람의 예상 순위. mate: 함께 등록한 사람(예비부부 합산에 쓴다)"""
    r, m = _rank(p, n), money(p, n, mate)
    if not m or r["level"] in ("no", "need"):
        return r
    r["money"] = m
    if m["state"] != "over":
        return r
    if n["kind"] == "민간임대":                       # 특별공급에만 소득 기준이 있어 일반공급은 가능할 수 있다
        return {**r, "level": "warn", "rank": "소득·자산 확인", "why": r["why"] + ["특별공급의 소득·자산 기준을 넘습니다. 일반공급 요건은 공고문에서 확인하세요"]}
    if "완화" in n["title"]:
        return {**r, "level": "warn", "rank": "소득·자산 확인", "why": r["why"] + ["자격완화 공고라 순위에 따라 기준을 넘어도 신청할 수 있는 경우가 있습니다"]}
    return {**r, "level": "no", "rank": "소득·자산 초과"}


def _rank(p, n):
    if not p.get("sido"):
        return _res("need", "정보 필요", ["거주지를 입력해 주세요"])
    on = _d(n.get("posted")) or date.today()
    kind, sub, title = n["kind"], n.get("sub") or "", n["title"]
    birth = _d(p.get("birth"))
    age = years(birth, on) if birth else None
    if age is not None and age < 19:
        return _res("no", "신청 어려움", ["만 19세 이상 성년자부터 신청할 수 있습니다"])
    loc = local(p, n)
    here = f"{p['sido']} {p.get('city') or ''}".strip()

    if kind == "무순위":
        if "임의" in sub:
            return _res("ok", "순위 없음·추첨", ["임의공급은 보통 청약통장·거주지 제한이 없습니다", "세부 자격은 공고문 확인"])
        why = ["청약통장이 필요 없고 추첨으로 뽑습니다"]
        if p.get("homeless") is None:
            return _res("need", "정보 필요", why + ["무주택 여부를 입력해 주세요"])
        if not p["homeless"]:
            return _res("no", "신청 어려움", ["무순위·재공급은 무주택자만 신청하는 공고가 일반적입니다"])
        if loc == "해당지역":
            return _res("ok", "순위 없음·추첨", why + [f"{here} 거주로 지역 조건도 맞을 가능성이 큽니다"])
        if "불법행위" in sub:
            return _res("no", "신청 어려움", ["불법행위 재공급은 해당 시·군 거주자로 제한되는 것이 일반적입니다", "공고문에서 거주 요건 확인"])
        return _res("warn", "거주 요건 확인", why + ["거주지 제한은 지자체가 정하므로 공고문의 거주 요건을 확인하세요"])

    if kind == "민간분양" and n["source"] == "ah3":
        why = ["청약통장 없이 만 19세 이상이면 신청하고 추첨으로 뽑습니다"]
        if loc != "해당지역":
            why.append("지역 우선 물량이 있으면 해당 시·군 거주자가 먼저입니다")
        return _res("ok", "순위 없음·추첨", why)

    if kind == "민간임대":
        why = ["청약통장이 필요 없고 유형별 추첨이 일반적입니다"]
        if p.get("homeless") is None:
            return _res("need", "정보 필요", why + ["무주택 여부를 입력해 주세요"])
        if not p["homeless"]:
            return _res("no", "신청 어려움", ["공공지원 민간임대는 무주택자가 대상입니다"])
        return _res("ok", "순위 없음·추첨", why + _youth(p, age) + ["소득·차량 기준은 공고문 확인"])

    if kind == "공공임대":
        if p.get("homeless") is None:
            return _res("need", "정보 필요", ["무주택 여부를 입력해 주세요"])
        if not p["homeless"]:
            return _res("no", "신청 어려움", ["공공임대는 무주택세대구성원이 대상입니다"])
        why = _youth(p, age)
        t = title + sub
        if "신혼" in t and not p.get("married") and not p.get("engaged"):
            return _res("no", "신청 어려움", ["신혼부부·예비신혼부부 대상 공고입니다", "결혼 예정이면 내 정보에서 표시해 주세요"])
        if ("청년" in t and "신혼" not in t) and age is not None and not 19 <= age <= 39:
            return _res("no", "신청 어려움", ["만 19~39세 청년 대상 공고입니다"])
        if loc == "해당지역":
            why.append(f"{here} 거주로 지역 우선순위에 유리합니다")
        elif loc:
            why.append("다른 시·군 거주자는 후순위이거나 직장 소재지로 인정받아야 할 수 있습니다")
        else:
            why.append("거주지가 달라 직장·학교가 해당 지역이 아니면 후순위일 수 있습니다")
        why.append("같은 조건이면 순위는 공고문의 순위표에 따라 정해집니다")
        return _res("ok" if loc == "해당지역" else "info", "공고문 순위표 확인", why)

    # 여기부터 청약통장 순위가 있는 일반 분양
    if "선착순" in title:
        return _res("ok", "순위 없음·선착순", ["선착순 계약은 청약 순위와 무관합니다", "무주택·거주 요건은 공고문 확인"])
    if not loc:
        return _res("no", "신청 어려움", [f"{n.get('sido')} 일반 분양은 해당·인근 지역 거주자만 신청할 수 있습니다 (현재 {here})",
                                       "혁신도시 등 전국 청약이 가능한 예외 단지는 공고문에 표시됩니다"])
    public = kind == "공공분양"
    lack = _missing(p, ["birth", "homeless", "account_open", "payments" if public else "deposit", "householder"])
    if lack:
        return _res("need", f"정보 필요 ({loc})", ["입력 필요: " + ", ".join(lack)], loc=loc)

    flags = n.get("flags") or ""
    hot = "투기과열" in flags or "청약과열" in flags
    cap = n.get("sido") in CAPITAL
    need_m = 24 if hot else 12 if cap else 6
    m = months(_d(p["account_open"]), on)
    bad, why = [], []
    if public and not p["homeless"]:
        return _res("no", "신청 어려움", ["공공분양(국민주택)은 세대원 모두 무주택이어야 합니다"], loc=loc)
    if m < need_m:
        bad.append(f"통장 가입 {m}개월 (1순위 {need_m}개월 필요)")
    else:
        why.append(f"통장 가입 {m}개월 (기준 {need_m}개월 충족)")
    max_area = None
    if public:
        need_p = 24 if hot else 12 if cap else 6
        k = int(p["payments"])
        (bad if k < need_p else why).append(f"납입 {k}회 (기준 {need_p}회)")
    else:
        col = 0 if p["sido"] in ("서울", "부산") else 1 if p["sido"] in METRO else 2
        amt = float(p["deposit"])
        fit = [a for a, v in DEPOSIT if amt >= v[col]]
        max_area = fit[-1] if fit else 0
        small = min([u["area"] for u in n.get("units") or [] if u.get("area")] or [0])
        if not fit:
            bad.append(f"예치금 {amt:.0f}만원 ({here} 기준 85㎡ 이하 {DEPOSIT[0][1][col]}만원 필요)")
        elif small > max_area:
            bad.append(f"예치금 {amt:.0f}만원은 {max_area}㎡ 이하까지만 가능")
        else:
            why.append(f"예치금 {amt:.0f}만원 → " + ("모든 면적" if max_area == 9999 else f"{max_area}㎡ 이하") + " 신청 가능")
    if hot:
        if not p["householder"]:
            bad.append("규제지역 1순위는 세대주만 가능")
        if p.get("won_5y"):
            bad.append("규제지역은 5년 내 당첨 세대 1순위 제한")
        if not public and int(p.get("houses") or 0) >= 2:
            bad.append("규제지역은 2주택 이상 1순위 제한")
        why.append("규제지역은 해당지역 인정에 일정 기간 이상 거주가 필요할 수 있습니다")
    if loc == "기타지역":
        why.append("해당 지역 거주자에게 먼저 공급된 뒤 남은 물량을 받습니다")
    sc = None if public else score(p, on)
    if bad:
        return _res("warn", f"2순위 ({loc})", bad + why, loc=loc, score=sc, max_area=max_area)
    return _res("ok", f"1순위 ({loc})", why, loc=loc, score=sc, max_area=max_area)


def _names(n):
    """공고의 특별공급 유형별 세대수. LH 처럼 이름만 있고 수를 모르면 None."""
    out = {}
    for u in n.get("units") or []:
        for k, v in (u.get("special_by") or {}).items():
            out[k] = out.get(k, 0) + v
    for r in n.get("schedule") or []:
        for k in r.get("names") or []:
            k = "노부모" if k.startswith("노부모") else "신생아" if k.startswith("신생아") else k
            if k in ("다자녀", "신혼부부", "생애최초", "노부모", "신생아", "청년"):
                out.setdefault(k, None)
    return out


def special(p, n, r):
    """특별공급 가운데 내 정보로 보아 확인해 볼 만한 유형 [{kind, count, fit, why}]. fit: True 해당, False 해당 안 됨, None 내 정보만으로는 모름."""
    if n["kind"] not in ("민간분양", "공공분양", "무순위") or r["level"] == "no" or not p.get("sido"):
        return []
    on, public, out = _d(n.get("posted")) or date.today(), n["kind"] == "공공분양", []
    birth, wed = _d(p.get("birth")), _d(p.get("married_on"))
    age, home, kids = years(birth, on) if birth else None, p.get("homeless"), p.get("kids") or 0
    for k, c in _names(n).items():
        fit, why = False, None
        if k == "신혼부부":
            if p.get("married") and (not wed or years(wed, on) < 7):
                fit, why = True, "혼인 7년 이내" if wed else "혼인신고일이 7년 이내인지 확인"
            elif p.get("engaged") and not p.get("married"):
                fit, why = public, "결혼 예정(예비신혼부부)" if public else "민영주택은 혼인신고를 해야 합니다"
            else:
                why = "혼인 7년 이내인 부부 대상"
        elif k == "생애최초":
            fit = p.get("first")
            why = "세대원 모두 집을 가진 적이 없음. 소득세 5년 납부도 확인" if fit else "세대원 모두 집을 가진 적이 없어야 합니다"
        elif k == "신생아":
            fit, why = p.get("baby"), "2세 미만 자녀(임신 포함)" if p.get("baby") else "2세 미만 자녀(임신 포함)가 있어야 합니다"
        elif k == "다자녀":
            fit, why = None if p.get("kids") is None else kids >= 2, f"미성년 자녀 {kids}명" if kids >= 2 else "미성년 자녀 2명 이상 대상"
        elif k == "청년":
            fit = False if p.get("married") else None if age is None else 19 <= age <= 39
            why = "만 19~39세 미혼" + ("" if fit else " 대상")
        elif k == "노부모":
            fit = None
            why = "만 65세 이상 부모를 3년 이상 모신 무주택 세대주 대상"
        else:
            fit = None
            why = "기관의 추천이나 별도 자격이 필요합니다"
        if home is False:
            fit, why = False, "세대원 모두 무주택이어야 합니다"
        elif fit and home is None:
            fit, why = None, "세대원 모두 무주택이어야 합니다"
        out.append({"kind": k, "count": c, "fit": fit, "why": why})
    return sorted(out, key=lambda x: 0 if x["fit"] else 1 if x["fit"] is None else 2)


def when(p, n, r):
    """접수 일정표에서 이 사람이 신청하는 날 {who, start, end}. 고를 수 없으면 None(화면은 전체 기간을 쓴다)."""
    table = {x["who"]: x for x in n.get("schedule") or []}
    row = table.get(r["rank"][:3]) if re.match("[12]순위", r["rank"]) else None
    row = row or (table.get("일반공급") if r["level"] in ("ok", "warn") else None)
    if not row:
        return None
    days = row["days"]
    if r.get("loc") == "해당지역" or len(days) == 1:
        pick = days[0]
    elif r.get("loc") == "기타지역":
        pick = next((x for x in days if p.get("sido") == "경기" and x[0] == "기타경기"), days[-1])
    else:
        pick = ["", min(x[1] for x in days), max(x[2] for x in days)]
    return {"who": row["who"], "start": pick[1], "end": pick[2]}


def _youth(p, age):
    if age is None:
        return ["생년월일을 입력하면 청년 유형(만 19~39세) 해당 여부를 알려드립니다"]
    out = []
    if 19 <= age <= 39 and not p.get("married"):
        out.append(f"만 {age}세 미혼 → 청년 유형 해당")
    if p.get("engaged") and not p.get("married"):
        out.append("결혼 예정 → 예비신혼부부 유형도 가능")
    if p.get("married"):
        out.append("혼인 7년 이내면 신혼부부 유형 가능")
    return out


def _band(a):
    return None if not a else 0 if a <= 60 else 1 if a <= 85 else 2


def _tier(rate):
    return "높음" if rate <= 1 else "보통" if rate <= 5 else "낮음" if rate <= 30 else "매우 낮음"


def comparables(n, history):
    """같은 유형의 마감 공고 중 같은 시·군·구를 먼저, 부족하면 같은 시·도로 넓힌다."""
    def alike(h):
        if h["id"] == n["id"] or h["source"] != n["source"] or h["kind"] != n["kind"] or h.get("sido") != n.get("sido"):
            return False
        return n["kind"] != "무순위" or h.get("sub") == n.get("sub")
    pool = [h for h in history if alike(h)]
    near = [h for h in pool if n.get("city") and h.get("city") == n["city"]]
    return (near, n["city"]) if len(near) >= 2 else (pool, n.get("sido"))


def chance_rent(n, results, kind):
    """LH·SH 가 게시한 같은 유형 임대의 지난 경쟁률. 같은 시·군·구를 먼저, 없으면 같은 시·도(2건 이상)."""
    pool = [r for r in results if kind and r["type"] == kind and r["sido"] == n.get("region") and r["units"]]
    towns = {p.split()[0] for p in n.get("places") or []}
    near = [r for r in pool if towns & set(r["cities"])]
    use, where = (near, "·".join(sorted({c for r in near for c in r["cities"]} & towns)[:3])) if near else (pool, n.get("region"))
    if len(use) < (1 if near or use and use[0]["id"].startswith("sh") else 2):      # SH 는 한 번에 서울 전역을 모집한다
        return None
    whole = lambda us: all(u.get("count") and u.get("applied") for u in us)
    per = [(r, sum(u["applied"] for u in r["units"]) / sum(u["count"] for u in r["units"]) if whole(r["units"])
            else median(u["rate"] for u in r["units"] if u.get("rate"))) for r in use]
    rate = median(x for _, x in per)
    return {"where": f"{where} {kind}", "sites": len(per), "rate": round(rate, 1), "tier": _tier(rate), "rent": True,
            "examples": [{"title": r["title"], "rate": round(x, 1), "end": r["posted"], "url": r["url"]}
                         for r, x in sorted(per, key=lambda x: x[0]["posted"] or "", reverse=True)[:6]]}


def chance(n, history):
    """비슷한 마감 공고의 경쟁률 요약. 비교할 자료가 2곳 미만이면 None."""
    if n["source"] not in ("ah1", "ah2", "ah3"):
        return None
    near, where = comparables(n, history)
    if len(near) < 2:
        return None
    bands = {_band(u.get("area")) for u in n.get("units") or []} - {None}
    per = []
    for h in near:
        us = [u for u in h["comp"] if not bands or _band(u.get("area")) in bands] or h["comp"]
        cnt = sum(u["count"] for u in us)
        per.append((h, sum(u["applied"] for u in us) / cnt if cnt else 0, us))
    rate = median(r for _, r, _ in per)
    out = {"where": where, "sites": len(per), "rate": round(rate, 1), "tier": _tier(rate),
           "examples": [{"title": h["title"], "rate": round(r, 1), "end": h.get("end")}
                        for h, r, _ in sorted(per, key=lambda x: x[0].get("end") or "", reverse=True)[:6]]}
    if n["source"] == "ah1":
        sl = [u["score_local"] for _, _, us in per for u in us if u.get("score_local")]
        out["min_score"] = round(median(sl)) if sl else None
        out["other_open"] = sum(any(u.get("other_won") for u in us) for _, _, us in per)
    return out


def outlook(r, ch):
    """순위와 과거 경쟁률을 합친 한 사람의 참고 등급."""
    if r["level"] == "no":
        return {"tier": "해당 없음"}
    if not ch:
        return {"tier": "자료 없음"}
    tier, notes = ch["tier"], []
    if r["rank"].startswith("2순위") and ch["rate"] >= 1:
        tier = "매우 낮음"
        notes.append("1순위에서 마감되면 2순위는 기회가 없습니다")
    if r.get("loc") == "기타지역" and ch["rate"] > 1 and "other_open" in ch:
        notes.append(f"비교 단지 {ch['sites']}곳 중 {ch['other_open']}곳에서 기타지역까지 물량이 돌아갔습니다")
        if ch["other_open"] == 0:
            tier = "매우 낮음"
    s = r.get("score")
    if s and ch.get("min_score"):
        gap = s["total"] - ch["min_score"]
        notes.append(f"내 가점 {s['total']}점 / 비교 단지 최저 당첨가점 중앙값 {ch['min_score']}점")
        if gap >= 0 and tier in ("낮음", "보통") and r.get("loc") == "해당지역":
            tier = "높음"
    return {"tier": tier, "notes": notes}
