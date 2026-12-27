"""규제지역·대출·전매제한 같은 수치 기준. 정부 발표문과 법령 원문을 직접 읽어 옮긴 값이다.

여기 있는 값은 CHECKED 날에 확인한 시작값이다. 그 뒤에 바뀐 값은 rulesup.py 가 원문을 다시 읽어 data/rules.json 에 적고, view() 가 덮어쓴다."""
import re

CHECKED = "2026-12-26"

SRC = {
    "zone": ("국토교통부 2026.12.18 규제지역 유지·토지거래허가구역 연장", "https://www.korea.kr/briefing/pressReleaseView.do?newsId=156794486"),
    "faq": ("금융위원회 2026.6.30 규제지역 대출규제 문답", "https://www.korea.kr/briefing/pressReleaseView.do?newsId=156768901"),
    "keep": ("금융위원회 2026.8.13 금융 종합대책", "https://www.fsc.go.kr/no040101?cnId=3374"),
    "stress": ("금융위원회 2026.12.10 가계부채 점검회의", "https://www.korea.kr/briefing/pressReleaseView.do?newsId=156793168"),
    "cap": ("금융위원회 2025.10.15 대출수요 관리 방안", "https://www.fsc.go.kr/no010101/85432"),
    "june": ("금융위원회 2025.6.27 가계부채 관리 강화 방안", "https://www.fsc.go.kr/no010101/84824"),
    "bank": ("은행업감독규정 별표 6", "https://www.law.go.kr/행정규칙/은행업감독규정"),
    "octfaq": ("금융위원회 2025.10.15 대출수요 관리 방안 문답", "https://www.fsc.go.kr/no010101/85432"),
    "office": ("금융위원회 비주택담보대출 LTV 설명", "https://www.fsc.go.kr/po020201/85466"),
    "hf": ("한국주택금융공사 보금자리론", "https://www.hf.go.kr/ko/sub01/sub01_01_01.do"),
    "fund": ("주택도시기금 상품 안내", "https://nhuf.molit.go.kr"),
    "resale": ("주택법 시행령 별표 3", "https://www.law.go.kr/법령/주택법시행령"),
    "live": ("주택법 시행령 제60조의2", "https://www.law.go.kr/법령/주택법시행령/제60조의2"),
    "again": ("주택공급에 관한 규칙 제54조", "https://www.law.go.kr/법령/주택공급에관한규칙/제54조"),
    "rank": ("주택공급에 관한 규칙 제28조", "https://www.law.go.kr/법령/주택공급에관한규칙/제28조"),
    "gain": ("소득세법 제104조", "https://www.law.go.kr/법령/소득세법/제104조"),
    "hold": ("종합부동산세법 제8조", "https://www.law.go.kr/법령/종합부동산세법/제8조"),
}

# 투기과열지구이면서 조정대상지역인 곳. 구가 None 이면 시 전체
ZONES = [["서울", None, None]] + [["경기", c, g] for c, g in (
    ("수원시", "장안구"), ("수원시", "팔달구"), ("수원시", "영통구"), ("성남시", "분당구"), ("성남시", "수정구"), ("성남시", "중원구"),
    ("용인시", "수지구"), ("용인시", "기흥구"), ("안양시", "동안구"), ("화성시", "동탄구"),
    ("광명시", None), ("과천시", None), ("의왕시", None), ("하남시", None), ("구리시", None))]
PERMIT = [["서울 전역, 경기 12곳(수원 장안·팔달·영통, 성남 분당·수정·중원, 용인 수지, 안양 동안, 광명, 과천, 의왕, 하남)", "2027-06-30"],
          ["화성 동탄, 용인 기흥, 구리", "2027-12-31"]]

# 지역 구분: reg 규제지역, cap 수도권 비규제지역, etc 지방 비규제지역
BUYERS = [["none", "무주택(처분조건부 1주택 포함)"], ["first", "생애최초"], ["real", "서민·실수요자"], ["multi", "2주택 이상이거나 기존 집을 안 파는 1주택"]]
LTV = {"none": {"reg": 40, "cap": 70, "etc": 70}, "first": {"reg": 70, "cap": 70, "etc": 80},
       "real": {"reg": 60, "cap": 70, "etc": 70}, "multi": {"reg": 0, "cap": 0, "etc": None}}
CAPS = [[15, 6], [25, 4], [None, 2]]        # 집값(억) 이하 → 대출 상한(억). 수도권·규제지역의 구입 목적 대출
STRESS = {"reg": 3.0, "cap": 3.0, "etc": 0.75}

DSR = {"bank": 40, "second": 50}
DTI = {"reg": 40, "cap": 60, "first": 60}       # 아파트 담보. 지방 비규제지역은 정해진 비율이 없다
ZONE_NAME = {"reg": "규제지역", "cap": "수도권 비규제지역", "etc": "지방 비규제지역"}
BUYER_NAME = {"none": "무주택", "first": "생애최초", "real": "서민·실수요자", "multi": "다주택"}
# 감독규정에 적힌 비율. 금융당국이 10%p 안에서 낮춰 운영할 수 있어 실제 적용 비율(LTV)과 다를 수 있다
RULE = {"cap": 70, "reg": 50, "real": 20, "first": 80}
RULED = {"rule:cap": ("none", "cap"), "rule:reg": ("none", "reg"), "rule:real": ("real", "reg"), "rule:first": ("first", "etc")}
OFFICE = {"reg": 70, "cap": 70, "etc": 70}      # 40%는 비주택까지 묶은 토지거래허가구역만(금융위 2025.10 설명). 지금 허가구역은 아파트 대상이다
REAL = {"price": 8, "income": 9000}                # 서민·실수요자: 집값(억) 이하, 부부 연소득(만원) 이하

# 대출 종류. ltv 가 "table" 이면 위의 구입자별 LTV, "office" 면 OFFICE, 수면 모든 지역의 비율(first 는 지방 생애최초)
# dti·dsr 가 None 이면 적용하지 않는다. max 는 최대 금액(억), price 는 살 수 있는 집값(억)
# income 은 부부 연소득 한도(만원), income_first 는 생애최초, income_max 는 가장 넓은 한도이고 who 는 그 한도를 쓰는 가구. income_one 은 신혼이 한도를 넘어도 되는 신청인 소득
LOANS = [
    {"id": "bank", "kind": "buy", "name": "은행 주택담보대출·잔금대출", "ltv": "table", "dti": "table", "dsr": "bank", "max": "caps", "src": ["bank", "faq"],
     "note": "DSR은 총대출이 1억원을 넘을 때 적용합니다."},
    {"id": "second", "kind": "buy", "name": "제2금융권 주택담보대출", "ltv": "table", "dti": "table", "dsr": "second", "max": "caps", "src": ["faq"], "note": "보험사, 상호금융, 저축은행 등입니다."},
    {"id": "hf", "kind": "buy", "name": "보금자리론(아파트)", "ltv": 70, "ltv_reg": 60, "dti": 60, "dti_reg": 50, "dsr": None, "max": 3.6, "max_first": 4.2, "price": 6.0, "income": 7000, "income_max": 10000, "who": "신혼이거나 자녀가 있는 가구", "src": ["faq", "hf"],
     "note": "생애최초와 실수요자는 규제지역에서도 LTV 70%, DTI 60%입니다. 부부 연소득은 7천만원 이하이고, 신혼·자녀 가구는 최대 1억원까지 늘어납니다."},
    {"id": "didim", "kind": "buy", "name": "디딤돌대출", "ltv": 70, "ltv_first": 80, "dti": 60, "dsr": None, "max": 2.0, "max_first": 2.4, "price": 5.0, "income": 6000, "income_first": 7000, "income_max": 7000, "who": "생애최초이거나 자녀가 2명 이상인 가구", "rate": "2.85~4.15%", "src": ["fund"],
     "note": "부부 연소득 6천만원 이하(생애최초·2자녀 7천만원)입니다. 만 30세 이상 미혼 단독세대주는 한도와 집 조건이 더 좁습니다."},
    {"id": "didim2", "kind": "buy", "name": "디딤돌대출(신혼·2자녀 이상)", "ltv": 70, "ltv_first": 80, "dti": 60, "dsr": None, "max": 3.2, "price": 6.0, "income": 8500, "income_one": 6000, "rate": "2.85~4.15%", "src": ["fund"], "note": "신혼가구는 부부 연소득 8천5백만원 이하이고, 넘어도 신청하는 사람 소득이 6천만원 이하면 됩니다. 신혼이 아닌 2자녀 이상 가구는 7천만원 이하입니다."},
    {"id": "wed", "kind": "buy", "name": "신혼부부 전용 구입자금", "ltv": 80, "ltv_near": 70, "dti": 60, "dsr": None, "max": 3.2, "price": 6.0, "income": 8500, "income_one": 6000, "rate": "2.55~3.85%", "only": "first", "src": ["fund"], "note": "생애최초로 집을 사는 신혼부부만 됩니다."},
    {"id": "baby", "kind": "buy", "name": "신생아 특례 디딤돌", "ltv": 70, "ltv_first": 80, "dti": 60, "dsr": None, "max": 4.0, "price": 9.0, "income": 13000, "income_max": 20000, "who": "맞벌이 가구", "rate": "1.8~4.5%", "src": ["fund"], "note": "2년 안에 출산한 가구, 부부 연소득 1억3천만원(맞벌이 2억원) 이하입니다."},
    {"id": "dream", "kind": "buy", "name": "청년 주택드림 디딤돌(미혼)", "ltv": 70, "ltv_first": 80, "dti": 60, "dsr": None, "max": 3.0, "price": 6.0, "rate": "2.4~4.15%", "src": ["fund"], "note": "청년 주택드림 청약통장으로 당첨된 경우입니다. 신혼은 4억원까지입니다."},
    {"id": "mid", "kind": "buy", "name": "분양 중도금대출", "ltv": "table", "dti": None, "dsr": None, "max": None, "src": ["bank", "octfaq"], "note": "DSR과 금액 상한을 적용하지 않지만, 잔금대출로 바꿀 때는 적용합니다."},
    {"id": "move", "kind": "buy", "name": "재건축·재개발 이주비대출", "ltv": "table", "dti": None, "dsr": None, "max": 6.0, "src": ["bank", "octfaq"], "note": "금액 상한은 수도권·규제지역 기준입니다."},
    {"id": "office", "kind": "buy", "name": "오피스텔 담보대출", "ltv": "office", "dti": None, "dsr": "bank", "max": None, "src": ["bank", "office"], "note": "아파트만 묶은 지금의 토지거래허가구역에서는 낮아지지 않습니다. 상가·오피스텔까지 묶은 허가구역에서만 LTV가 40%입니다."},
    {"id": "rent", "kind": "rent", "name": "버팀목 전세", "dsr": None, "max": 1.2, "max_etc": 0.8, "part": "보증금의 70%", "rate": "2.5~3.5%", "src": ["fund"], "note": "부부 연소득 5천만원 이하입니다."},
    {"id": "rent_youth", "kind": "rent", "name": "청년 버팀목 전세", "dsr": None, "max": 1.5, "part": "보증금의 80%", "rate": "2.2~3.3%", "src": ["fund"], "note": "만 19~34세, 부부 연소득 5천만원 이하, 보증금 3억원 이하입니다."},
    {"id": "rent_wed", "kind": "rent", "name": "신혼부부 전세", "dsr": None, "max": 2.5, "max_etc": 1.6, "part": "보증금의 80%", "rate": "1.9~3.3%", "src": ["fund"], "note": "부부 연소득 7천5백만원 이하입니다."},
    {"id": "rent_baby", "kind": "rent", "name": "신생아 특례 버팀목", "dsr": None, "max": 2.4, "part": "보증금의 80%", "rate": "1.3~4.3%", "src": ["fund"], "note": "2년 안에 출산한 가구, 부부 연소득 1억3천만원(맞벌이 2억원) 이하입니다."},
    {"id": "rent_bank", "kind": "rent", "name": "은행 전세대출", "dsr": "rent", "max": None, "part": "보증기관 기준", "src": ["octfaq", "keep"], "note": "무주택자는 DSR을 적용하지 않습니다. 1주택자가 수도권·규제지역에서 받으면 이자만 DSR에 넣습니다."},
]
LOAN = {x["id"]: x for x in LOANS}
# 값이 정해진 기간이 있는 표. [항목, 값, 덧붙임]
TABLES = [
    {"id": "dsr", "title": "주택담보대출 조건", "src": ["june"], "rows": [
        ["대출 만기", "30년 이내", "수도권·규제지역"],
        ["전입 의무", "6개월 안", "수도권·규제지역에서 구입 대출을 받을 때"],
        ["생활안정자금 대출", "최대 1억원", "수도권·규제지역 1주택. 2주택 이상은 금지"]]},
    {"id": "resale", "title": "분양권 전매제한", "src": ["resale"], "rows": [
        ["규제지역: 수도권", "3년", "당첨자로 선정된 날부터"],
        ["규제지역: 지방", "1년", "지금 지방에는 규제지역이 없음"],
        ["공공택지 분양가상한제: 수도권", "3년", ""],
        ["공공택지 분양가상한제: 지방", "1년", ""],
        ["그 밖의 민간택지: 과밀억제권역", "1년", ""],
        ["그 밖의 민간택지: 성장관리·자연보전권역", "6개월", ""],
        ["그 밖의 민간택지: 지방 광역시 도시지역", "6개월", ""],
        ["그 밖의 민간택지: 그 외 지방", "없음", ""],
        ["토지임대부 분양", "10년", ""]]},
    {"id": "live", "title": "거주의무(수도권 분양가상한제)", "src": ["live"], "rows": [
        ["공공택지, 시세의 80% 미만", "5년", ""],
        ["공공택지, 시세의 80~100%", "3년", ""],
        ["민간택지, 시세의 80% 미만", "3년", ""],
        ["민간택지, 시세의 80~100%", "2년", ""],
        ["토지임대부 분양", "5년", ""]]},
    {"id": "again", "title": "재당첨 제한", "src": ["again"], "rows": [
        ["투기과열지구, 분양가상한제 당첨", "10년", "세대 전체에 적용"],
        ["청약과열지역 당첨", "7년", ""],
        ["토지임대부, 투기과열지구 정비사업 조합원", "5년", ""],
        ["그 밖의 제한 대상", "1~5년", "면적과 과밀억제권역 여부에 따라 다름"]]},
    {"id": "rank", "title": "민영주택 청약 1순위", "src": ["rank"], "rows": [
        ["규제지역 통장 가입", "2년", "세대주, 5년 안에 당첨된 세대원 없음, 2주택 이상 제외"],
        ["수도권 통장 가입", "1년", "시·도가 24개월까지 늘릴 수 있음"],
        ["지방 통장 가입", "6개월", "시·도가 12개월까지 늘릴 수 있음"],
        ["규제지역 가점제: 60㎡ 이하", "40%", "나머지는 추첨"],
        ["규제지역 가점제: 60~85㎡", "70%", ""],
        ["규제지역 가점제: 85㎡ 초과", "80%", "투기과열지구 기준"]]},
    {"id": "tax", "title": "세금", "src": ["gain", "hold"], "until": "2026-12-31", "rows": [
        ["양도세 중과: 규제지역 2주택", "+20%p", "기본세율에 더함"],
        ["양도세 중과: 규제지역 3주택 이상", "+30%p", ""],
        ["종부세 공제: 1세대 1주택", "12억원", "공시가격 합계에서 뺌"],
        ["종부세 공제: 그 밖", "9억원", ""]]},
]

# 앞으로 바뀌는 것. sure 가 거짓이면 언론 보도로만 확인한 것
NEXT = [
    {"date": "2027-01-01", "text": "1주택자 전세대출 보증비율이 수도권·규제지역 80%에서 70%로 낮아지고, 그 밖의 지역은 80%가 됩니다", "src": "keep", "sure": True},
    {"date": "2027-01-01", "text": "소득이 20% 넘게 늘었으면 최근 2년, 30% 넘게 늘었으면 최근 3년 평균 소득으로 DSR을 계산합니다", "src": "keep", "sure": True},
    {"date": "2027-01-01", "text": "양도세 중과가 2027년에 2주택 +5%p, 3주택 이상 +10%p로 낮아지고 실거주 1주택 종부세 공제가 14억원으로 오릅니다", "src": None, "sure": False},
    {"date": "2027-06-30", "text": "서울과 경기 12곳의 토지거래허가구역 기간이 끝납니다. 연장 여부가 그 전에 발표됩니다", "src": "zone", "sure": True},
    {"date": "2027-06-30", "text": "지방 주택담보대출에 낮은 스트레스 금리를 적용하는 기간이 끝납니다", "src": "stress", "sure": True},
    {"date": "2027-12-31", "text": "화성 동탄, 용인 기흥, 구리의 토지거래허가구역 기간이 끝납니다", "src": "zone", "sure": True},
]

_WORDS = re.compile(r"규제지역|투기과열|조정대상|토지거래허가|LTV|DSR|DTI|주담대|주택담보대출|가계부채|가계대출|대출\s?규제|전매|실거주|거주의무|재당첨"
                    r"|디딤돌|보금자리론|양도세|양도소득세|종부세|종합부동산세|취득세|분양가\s?상한|주택시장 안정|금융 종합대책")


def about(title):
    """수치 기준을 바꿀 만한 발표인가"""
    return bool(_WORDS.search(title or ""))


def zone(sido, city=None, gu=None):
    """규제지역이면 reg, 아니면 수도권 cap, 지방 etc. 시만 골랐는데 일부 구만 규제지역이면 part"""
    hits = [z for z in ZONES if z[0] == sido and z[1] in (None, city)]
    if any(z[2] in (None, gu) for z in hits):
        return "reg"
    if hits and not gu:
        return "part"
    return "cap" if sido in ("서울", "경기", "인천") else "etc"


def loan(price, where, buyer):
    """집값(억원)으로 구한 구입 대출 상한(억원). 소득(DSR)은 반영하지 않는다. 정해진 비율이 없으면 None"""
    rate = LTV[buyer][where]
    if rate is None:
        return None
    top = price * rate / 100
    return top if where == "etc" else min(top, next(c for p, c in CAPS if p is None or price <= p))


def table(i):
    return next(t for t in TABLES if t["id"] == i)


def cap_name(caps, n):
    p = caps[n][0]
    return f"{caps[n - 1][0]:g}억원 초과" if p is None else f"{caps[n - 1][0]:g}억원 초과 {p:g}억원 이하" if n else f"{p:g}억원 이하"


FIELD = {"ltv": "LTV", "ltv_first": "생애최초 LTV", "ltv_near": "수도권·규제지역 LTV", "dti": "DTI", "max": "최대 금액(억원)", "max_first": "생애최초 최대 금액(억원)", "max_etc": "지방 최대 금액(억원)", "price": "집값 조건(억원)", "rate": "금리"}


def label(key):
    k, *a = key.split(":", 2)
    if k == "row":
        return f"{table(a[0])['title']}: {a[1]}"
    if k == "loan":
        return f"{LOAN[a[0]]['name']} {FIELD[a[1]]}"
    if k == "ltv":
        return f"LTV {'오피스텔' if a[0] == 'office' else BUYER_NAME[a[0]]}({ZONE_NAME[a[1]]})"
    if k == "cap":
        return f"주담대 금액 상한({cap_name(CAPS, int(a[0]))})"
    return {"dsr": lambda: {"bank": "은행", "second": "제2금융권"}[a[0]] + " DSR", "stress": lambda: f"스트레스 금리({ZONE_NAME[a[0]]})", "zone": lambda: " ".join(filter(None, a[0].split("|"))),
            "dti": lambda: "DTI " + {"first": "생애최초·서민"}.get(a[0], ZONE_NAME.get(a[0], "")), "rule": lambda: "감독규정 LTV " + {"cap": "비규제지역", "reg": "규제지역", "real": "서민·실수요자 가산", "first": "생애최초"}[a[0]]}[k]()


def value(state, key):
    """지금 화면에 쓰는 값. 갱신된 값이 있으면 그것, 없으면 이 파일의 값"""
    if key in (state.get("set") or {}):
        return state["set"][key]
    k, *a = key.split(":", 2)
    if k == "row":
        return next(r[1] for r in table(a[0])["rows"] if r[0] == a[1])
    if k == "ltv":
        return (OFFICE if a[0] == "office" else LTV[a[0]])[a[1]]
    return LOAN[a[0]].get(a[1]) if k == "loan" else CAPS[int(a[0])][1] if k == "cap" else {"dsr": DSR, "dti": DTI, "stress": STRESS, "rule": RULE}[k][a[0]]


def view(state=None):
    s = state or {}
    v = lambda key: value(s, key)
    zones = list(ZONES)
    for k, x in (s.get("set") or {}).items():
        if k.startswith("zone:"):
            p = [y or None for y in k[5:].split("|")]
            zones = [z for z in zones if z != p] + ([p] if x == "규제지역" else [])
    return {"checked": (s.get("at") or CHECKED)[:10], "at": s.get("at"), "zones": zones, "permit": PERMIT, "buyers": BUYERS,
            "ltv": {b: {z: v(f"ltv:{b}:{z}") for z in LTV[b]} for b in LTV} | {"office": {z: v(f"ltv:office:{z}") for z in OFFICE}},
            "caps": [[p, v(f"cap:{i}")] for i, (p, _) in enumerate(CAPS)], "stress": {z: v(f"stress:{z}") for z in STRESS}, "real": REAL,
            "dsr": {k: v(f"dsr:{k}") for k in DSR}, "dti": {k: v(f"dti:{k}") for k in DTI},
            "loans": [{**x, **{f: v(f"loan:{x['id']}:{f}") for f in FIELD if f in x and not isinstance(x[f], str) and x[f] is not None or f == "rate" and f in x}} for x in LOANS],
            "tables": [{**t, "rows": [[r[0], v(f"row:{t['id']}:{r[0]}"), r[2]] for r in t["rows"]]} for t in TABLES],
            "next": NEXT, "src": {k: list(x) for k, x in SRC.items()}, "log": (s.get("log") or [])[::-1], "found": s.get("found") or [], "report": s.get("report") or []}