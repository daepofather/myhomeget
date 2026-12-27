"""수치 기준 자동 갱신. 공식 원문을 다시 읽어 지금 값과 비교한다.

법령·감독규정·주택도시기금 상품 안내는 값이 있는 자리가 정해져 있어 바뀌면 바로 고친다.
보도자료는 문장이 매번 달라 잘못 읽을 수 있으므로 '바뀐 것으로 보이는 값'으로 보여 주고, 사용자가 눌러야 적용한다.
읽지 못한 값은 지우지 않고 이전 값을 그대로 둔다.
"""
import html
import io
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import collector as c
import regions
import rules

LAW = "https://www.law.go.kr/"
FUND = "https://nhuf.molit.go.kr/FP/FP05/"
HOSTS = ("www.law.go.kr", "www.korea.kr", "nhuf.molit.go.kr")


def flat(h):
    return c.text(c.clean(h))


def pdf(url):
    """공식 사이트의 PDF 를 받아 글자만 읽는다"""
    req = urllib.request.Request(url, headers={"User-Agent": c.UA})
    with urllib.request.urlopen(req, timeout=40, context=c._ctx) as r:
        if urllib.parse.urlparse(r.url).hostname not in HOSTS:
            raise c.ParseError("허용하지 않은 주소")
        raw = r.read(20_000_001)
    if len(raw) > 20_000_000 or raw[:4] != b"%PDF":
        raise c.ParseError("PDF 를 받지 못했습니다")
    sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
    import pdfplumber
    with pdfplumber.open(io.BytesIO(raw)) as f:
        return "\n".join(p.extract_text() or "" for p in f.pages[:60])


def pick(t, pattern, keys, form="{}"):
    m = re.search(pattern, t, re.S)
    if not m:
        raise c.ParseError("값이 있던 문장을 찾지 못했습니다: " + keys[0])
    return {k: form.format(v) for k, v in zip(keys, m.groups())}


# ---------- 문장에서 값 읽기 ----------

def read_live(t):
    t = t[t.index("제60조의2("):][:1500]
    k = [f"row:live:{r[0]}" for r in rules.table("live")["rows"]]
    return pick(t, r"80퍼센트 미만인 주택: (\d+)년.*?100퍼센트 미만인 주택: (\d+)년.*?80퍼센트 미만인 주택: (\d+)년.*?100퍼센트 미만인 주택: (\d+)년"
                   r".*?토지임대부 분양주택의 경우: (\d+)년", k, "{}년")


def read_supply(t):
    a, b = t[t.index("제28조(민영주택의 일반공급)"):][:5200], t[t.index("제54조(재당첨 제한)"):][:1500]
    return {**pick(a, r"가입하여 (\d+)년이 지나고", ["row:rank:수도권 통장 가입"], "{}년"),
            **pick(a, r"나\. 수도권 외의 지역.*?가입하여 (\d+)개월이", ["row:rank:지방 통장 가입"], "{}개월"),
            **pick(a, r"투기과열지구 또는 청약과열지역: .*?가입하여 (\d+)년이 지난", ["row:rank:규제지역 통장 가입"], "{}년"),
            **pick(a, r"1\. 60제곱미터 이하인.*?경우: (\d+)퍼센트.*?2\. 60제곱미터 초과.*?경우: (\d+)퍼센트.*?3\. 투기과열지구: (\d+)퍼센트",
                   [f"row:rank:규제지역 가점제: {x}" for x in ("60㎡ 이하", "60~85㎡", "85㎡ 초과")], "{}%"),
            **pick(b, r"제6호에 해당하는 경우: 당첨일부터 (\d+)년간.*?당첨일부터 (\d+)년간.*?당첨일부터 (\d+)년간",
                   [f"row:again:{r[0]}" for r in rules.table("again")["rows"][:3]], "{}년")}


def read_resale(t):
    k = [f"row:resale:{r[0]}" for r in rules.table("resale")["rows"]]
    t = t[t.index("전매행위 제한기간(제73조"):]
    return {**pick(t, r"투기과열지구에서 건설.*?가\. 수도권: (\d+)년\s*나\. 수도권 외의 지역: (\d+)년", k[:2], "{}년"),
            **pick(t, r"분양가상한제 적용주택\).*?1\) 수도권: (\d+)년\s*2\) 수도권 외의 지역: (\d+)년", k[2:4], "{}년"),
            **pick(t, r"제한기간\s*가\. 수도권 1\).*?\n(\d+)년\n[^\n]*과밀억제권역", k[4:5], "{}년"),
            **pick(t, r"\n(\d+)개월\n[^\n]*성장관리권역.*?도시지역 (\d+)개월", k[5:7], "{}개월"),
            **pick(t, r"토지임대부 분양주택\): (\d+)년", k[8:9], "{}년")}


def read_gain(t):
    return pick(t, r"⑦ 다음 각 호의 어느 하나에 해당하는 주택.{0,120}?세율에 100분의 (\d+)\([^)]*100분의 (\d+)\)을 더한",
                [f"row:tax:{r[0]}" for r in rules.table("tax")["rows"][:2]], "+{}%p")


def read_hold(t):
    return pick(t[t.index("제8조(과세표준)"):][:900], r"1세대 1주택자”라 한다\): (\d+)억원.*?아니하는 자: (\d+)억원",
                [f"row:tax:{r[0]}" for r in rules.table("tax")["rows"][2:]], "{}억원")


def read_bank(t):
    t = re.sub(r"\s+", "", t)           # PDF 는 낱말 가운데서도 줄이 바뀐다
    dsr = t[t.index("제4장총부채원리금상환비율"):]
    if "분양주택에대한중도금대출,재건축ㆍ재개발주택에대한이주비대출" not in dsr:
        raise c.ParseError("중도금·이주비 대출의 DSR 제외 조항을 찾지 못했습니다")
    v = {**pick(t, r"담보인정비율을(\d+)%\(규제지역의경우(\d+)%\)이내에서취급하여야한다\.이경우", ["rule:cap", "rule:reg"]),
         **pick(t, r"정한담보인정비율에(\d+)%p이내로가산", ["rule:real"]), **pick(t, r"생애최초주택구매자의주택구입목적주택담보대출의경우에는담보인정비율을(\d+)%이내", ["rule:first"]),
         **pick(t, r"총부채상환비율\d+%이내(\d+)%이내\d+%이내(\d+)%이내", ["dti:reg", "dti:cap"]),
         **pick(t, r"서민ㆍ실수요자의주택구입목적주택담보대출을취급하는경우총부채상환비율(\d+)%", ["dti:first"]),
         **pick(t, r"총부채원리금상환비율이(\d+)%를초과하지", ["dsr:bank"]),
         **pick(t, r"비주택담보대출\(비주택부동산관련수익증권담보대출을포함한다\)을취급하는경우담보인정비율을(\d+)%", ["ltv:office:cap"]),
         **pick(t, r"토지거래허가구역에서비주택담보대출을취급하는경우담보인정비율을(\d+)%", ["ltv:office:reg"])}
    v["ltv:office:etc"] = v["ltv:office:cap"]
    return {k: float(x) for k, x in v.items()}

def summary(t):
    """상품 안내 맨 위의 요약 칸: 대출대상 ~ 대출기간"""
    m = re.search(r"대출대상 (?:(?!대출대상 ).){5,900}?대출금리 (?:(?!대출대상 ).){5,500}?대출기간", t)
    if not m:
        raise c.ParseError("상품 요약을 찾지 못했습니다")
    return m[0]


def read_fund(i, amount):
    def go(t):
        top, k = summary(t), f"loan:{i}:"
        v = pick(top, r"대출금리 (?:연 ?)?([\d.]+)%? ?[~∼] ?(?:연 ?)?([\d.]+)%", ["a", "b"])
        out = {k + "rate": f"{v['a']}~{v['b']}%"}
        out |= {k + n: float(x) for n, x in pick(top[top.index("대출한도"):], *amount).items()}
        for word, name in (("DTI", "dti"), ("LTV", "ltv")):
            if name in rules.LOAN[i]:
                out[k + name] = float(pick(top, word + r" (\d+)%", [name])[name])
        for name, form in (("ltv_first", r"생애최초 주택구입자는 LTV (\d+)%"), ("ltv_near", r"규제지역은 LTV (\d+)%")):
            if name in rules.LOAN[i]:
                out[k + name] = float(pick(top, form, [name])[name])
        if "price" in rules.LOAN[i]:
            out[k + "price"] = float(pick(t, amount_price(i), ["p"])["p"])
        return out
    return go


def amount_price(i):
    return r"평가액이 [\d.]+억원\(신혼가구 (?:또는|및) 2자녀 이상 가구 ([\d.]+)억원\)" if i == "didim2" else r"평가액이 ([\d.]+)억원"


# (이름, 원문 주소, 읽는 방법)
FUNDS = [
    ("디딤돌대출", "didim", "FP0503/FP05030101.jsp", (r"일반 ([\d.]+)억원\(생애최초 일반 ([\d.]+)억원\)", ["max", "max_first"])),
    ("디딤돌대출(신혼·2자녀)", "didim2", "FP0503/FP05030101.jsp", (r"2자녀 이상 가구 ([\d.]+)억원", ["max"])),
    ("신생아 특례 디딤돌", "baby", "FP0503/FP05030801.jsp", (r"최대 ([\d.]+)억원", ["max"])),
    ("신혼부부 구입자금", "wed", "FP0503/FP05030601.jsp", (r"최대 ([\d.]+)억원", ["max"])),
    ("청년 주택드림", "dream", "FP0503/FP05030901.jsp", (r"미혼 ([\d.]+)억원", ["max"])),
    ("버팀목 전세", "rent", "FP0502/FP05020101.jsp", (r"수도권 ([\d.]+)억원, 수도권 외 ([\d.]+)억원", ["max", "max_etc"])),
    ("신혼부부 전세", "rent_wed", "FP0502/FP05020401.jsp", (r"수도권 ([\d.]+)억원, 수도권 ?외 ([\d.]+)억원", ["max", "max_etc"])),
    ("청년 버팀목 전세", "rent_youth", "FP0502/FP05020301.jsp", (r"최대 ([\d.]+)억원", ["max"])),
    ("신생아 특례 버팀목", "rent_baby", "FP0502/FP05021401.jsp", (r"최대 ([\d.]+)억원", ["max"])),
]
LAWS = [("주택법 시행령", "법령/주택법시행령", (read_live,), read_resale), ("주택공급에 관한 규칙", "법령/주택공급에관한규칙", (read_supply,), None),
        ("소득세법", "법령/소득세법", (read_gain,), None), ("종합부동산세법", "법령/종합부동산세법", (read_hold,), None)]


def law(path):
    """지금 시행 중인 법령의 본문. 연결 번호는 개정될 때마다 바뀌므로 매번 다시 찾는다."""
    h = c.fetch(LAW + urllib.parse.quote(path))
    seq, day = re.search(r"lsiSeq\W+(\d+)", h), re.search(r"efYd\W+(\d{8})", h)
    if not seq or not day:
        raise c.ParseError("법령을 찾지 못했습니다")
    time.sleep(.3)
    body = c.fetch(f"{LAW}LSW/lsInfoR.do?lsiSeq={seq[1]}&chrClsCd=010202&urlMode=lsInfoP&efYd={day[1]}&ancYnChk=0", timeout=60)
    if len(body) < 20000:
        raise c.ParseError("법령 본문을 읽지 못했습니다")
    return body


def annex(body, name):
    """별표의 PDF 주소. 한글 파일 다음에 PDF 가 온다."""
    i = body.index(name)
    urls = re.findall(r'href="(flDownload\.do\?[^"]+)"[^>]*>\s*<img[^>]*alt="PDF', body[i:i + 6000])
    if not urls:
        raise c.ParseError(name + " 파일을 찾지 못했습니다")
    return LAW + "LSW/" + re.sub(r"&flNm=[^&]*", "", html.unescape(urls[0]))


def one_law(name, path, readers, extra):
    body = law(path)
    t, out = flat(body), {}
    for r in readers:
        out |= r(t)
    if extra:
        out |= extra(pdf(annex(body, "[별표 3]")))
    return out


def one_bank():
    h = c.fetch(LAW + urllib.parse.quote("행정규칙/은행업감독규정"))
    seq = re.search(r"admRulSeq\W+(\d+)", h)
    if not seq:
        raise c.ParseError("은행업감독규정을 찾지 못했습니다")
    return read_bank(pdf(annex(c.fetch(f"{LAW}LSW/admRulInfoR.do?admRulSeq={seq[1]}", timeout=60), "[별표 6]")))


# 주택도시기금 사이트는 해외 서버(공유용 사이트의 수집)에서 열리지 않는다. 같은 내용을 싣는 국토교통부 마이홈포털에서 대신 읽는다
MYHOME = "https://www.myhome.go.kr/hws/portal/cont/select"
SAME = {"didim": "SteppingStoneLoanView.do", "didim2": "SteppingStoneLoanView.do", "baby": "BabySpecialCaseStepStoneLoneView.do",
        "rent": "SupLeaseLoanView.do", "rent_baby": "BabySpecialCaseCrutchLoneView.do"}
_via, _down = {}, []             # 대신 읽은 주소, 기금 사이트가 열리지 않은 때


def one_fund(i, path, amount):
    _via.pop(i, None)
    try:
        if _down and time.monotonic() - _down[-1] < 900:         # 안 열리는 사이트를 상품마다 기다리지 않는다
            raise OSError("쉬는 중")
        return read_fund(i, amount)(flat(c.fetch(FUND + path)))
    except OSError:
        if not (_down and time.monotonic() - _down[-1] < 900):
            _down.append(time.monotonic())
        if i not in SAME:
            raise
    t = re.sub(r"최고 (\d+)천만원 이내\(수도권은 ([\d.]+)억원 이내\)", lambda m: f"수도권 {m[2]}억원, 수도권 외 {int(m[1]) / 10}억원", flat(c.fetch(MYHOME + SAME[i])))
    got = read_fund(i, amount)(t)
    _via[i] = MYHOME + SAME[i]
    return got


# ---------- 보도자료에서 바뀐 값 찾기 ----------

ARROW = re.compile(r"(\d+(?:\.\d+)?)\s*(%p|%|억원?)?\s*(?:→|⇒|➡|➔)\s*(\d+(?:\.\d+)?)\s*(%p|%|억원?)")


def candidates(t, v):
    """지금 값과 같은 수에서 다른 수로 바뀐다고 적힌 문장, 그리고 규제지역으로 지정되거나 풀리는 곳. v 는 rules.view()"""
    lines, out = [re.sub(r"\s+", " ", x).strip() for x in t.split("\n")], {}

    def add(key, label, old, new, quote):
        out.setdefault((key, str(new)), {"key": key, "label": label, "old": old, "new": new, "quote": quote[:220]})
    for i, x in enumerate(lines):
        near = " ".join(lines[max(0, i - 1):i + 2])
        for m in ARROW.finditer(x):
            old, new, unit = float(m[1]), float(m[3]), m[4]
            if old == new or m[2] and m[2][:1] != unit[:1]:
                continue
            if unit.startswith("%") and "스트레스" in near:
                for z in (["etc"] if "지방" in near and "수도권" not in near else ["reg", "cap"]):
                    if v["stress"][z] == old:
                        add(f"stress:{z}", f"스트레스 금리({rules.ZONE_NAME[z]})", old, new, near)
            elif unit == "%" and "DSR" in near and "LTV" not in x:
                for k, who in (("bank", "은행"), ("second", "제2금융권")):
                    if v["dsr"][k] == old:
                        add(f"dsr:{k}", f"{who} DSR", old, new, near)
            elif unit == "%" and "LTV" in near and "지정" not in near:
                b = "first" if "생애최초" in near else "real" if "실수요" in near else "none"
                for z in (["reg"] if re.search("(?<!비)규제지역", near) else ["etc"] if "지방" in near else ["cap"]):
                    if v["ltv"][b][z] == old:
                        add(f"ltv:{b}:{z}", f"LTV {rules.BUYER_NAME[b]}({rules.ZONE_NAME[z]})", old, new, near)
            elif unit.startswith("억") and re.search("주담대|주택담보대출", near) and "한도" in near and "정책" not in near:
                for n, (_, cap) in enumerate(v["caps"]):
                    if cap == old:
                        add(f"cap:{n}", f"주담대 금액 상한({rules.cap_name(v['caps'], n)})", old, new, near)
    for s in re.split(r"(?<=다\.)\s|[□ㅇ▪▴※]", re.sub(r"\s+", " ", t)):
        if not re.search("규제지역|투기과열|조정대상", s) or re.search("검토|가능성|지정될 경우|지정 시", s):
            continue
        off = "해제" in s
        if not off and not re.search("(?:추가|신규|새로|로) ?지정", s):
            continue
        for sido, city, gu in places(s):
            have = [z for z in v["zones"] if z[0] == sido and z[1] in (None, city) and z[2] in (None, gu)]
            if off == bool(have):
                add("zone:" + "|".join([sido, city or "", gu or ""]), " ".join(filter(None, (sido, city, gu))), "규제지역" if off else "비규제지역", "비규제지역" if off else "규제지역", s)
    return list(out.values())


def places(s):
    """문장에 나온 시·군·구. 구가 있는 시는 구까지 적힌 것만 센다."""
    out = []
    for sido, cities in regions.TREE.items():
        for city in cities:
            for gu in regions.GU.get(city, []):
                if re.search("(?<![가-힣])" + gu, s) and re.sub("시$", "", city) in s:
                    out.append((sido, city, gu))
            if not regions.GU.get(city) and len(city) > 2 and re.search("(?<![가-힣])" + city, s) and (sido in s or sum(city in x for x in regions.TREE.values()) == 1):
                out.append((sido, city, None))
    return out


def press_text(url):
    h = c.fetch(url)
    links = [html.unescape(u) for u, n in re.findall(r'(?s)href="([^"]*/common/download\.do\?[^"]+)"[^>]*>(.*?)</a>', h) if c.text(n).lower().endswith(".pdf")]
    if not links:
        raise c.ParseError("첨부 PDF 가 없습니다")
    return "\n".join(pdf(urllib.parse.urljoin("https://www.korea.kr/", u)) for u in dict.fromkeys(links[:3]))


# ---------- 비교하고 저장하기 ----------

def sane(old, new):
    """단위가 어긋난 값은 받지 않는다"""
    if isinstance(old, str) or isinstance(new, str):
        return re.sub(r"[\d.]+", "", str(old)) == re.sub(r"[\d.]+", "", str(new)) or {re.sub(r"[\d.]+", "", str(x)) for x in (old, new)} <= {"년", "개월"}
    return old is None or 0 <= new and (old == 0 or 1 / 4 <= max(new, .01) / old <= 4)


def compare(state, name, url, got, now):
    """읽은 값을 지금 값과 견주어 다르면 고친다. (바뀐 것, 확인이 필요한 것)"""
    changed, held = [], []
    for key, new in got.items():
        old = rules.value(state, key)
        if old == new:
            continue
        item = {"key": key, "label": rules.label(key), "old": old, "new": new, "from": name, "url": url, "at": now}
        if not sane(old, new):
            held.append({**item, "quote": "값의 단위나 크기가 크게 달라 자동으로 바꾸지 않았습니다."})
        elif key.startswith("rule:"):
            state["set"][key] = new
            b, z = rules.RULED[key]
            now_ltv = rules.value(state, f"ltv:{b}:{z}")
            real = rules.value(state, "rule:reg") + rules.value(state, "rule:real") if key == "rule:real" else new
            # 금융당국이 규정보다 낮춰 운영하는 비율이 있어, 규정이 그 아래로 내려온 때만 따라 바꾼다
            if real < now_ltv:
                state["set"][f"ltv:{b}:{z}"] = real
                changed.append({**item, "key": f"ltv:{b}:{z}", "label": rules.label(f"ltv:{b}:{z}"), "old": now_ltv, "new": real})
            else:
                held.append({**item, "key": "", "quote": "감독규정의 비율이 바뀌었습니다. 금융당국이 실제로 적용하는 비율은 따로 확인해 주세요."})
        else:
            state["set"][key] = new
            changed.append(item)
    return changed, held


def update(state, releases, step=lambda s: None):
    """모든 원문을 다시 읽는다. releases 는 관련 정부 발표 [(주소, 제목, 날짜)]"""
    now = datetime.now().isoformat(timespec="minutes")
    state = {"set": dict(state.get("set") or {}), "log": list(state.get("log") or []), "found": list(state.get("found") or []), "read": dict(state.get("read") or {})}
    jobs = [(n, LAW + urllib.parse.quote(p), lambda a=(n, p, r, x): one_law(*a)) for n, p, r, x in LAWS]
    jobs += [("은행업감독규정 별표 6", LAW + urllib.parse.quote("행정규칙/은행업감독규정"), one_bank)]
    jobs += [(n, FUND + p, lambda a=(i, p, m): one_fund(*a)) for n, i, p, m in FUNDS]
    news = [r for r in releases if r[0] not in state["read"] and r[2][:10] > rules.CHECKED][:12]
    jobs += [(r[1], r[0], lambda u=r[0]: press_text(u)) for r in news]

    def run(j):
        step(f"수치 확인 중: {j[0][:24]}")
        try:
            return j[2](), ""
        except Exception as e:
            return None, (str(e) if isinstance(e, c.ParseError) else "연결 실패" if isinstance(e, OSError) else "읽는 방식이 맞지 않음")[:80]
    with ThreadPoolExecutor(3) as p:
        got = list(p.map(run, jobs))
    report, first = [], len(jobs) - len(news)
    via = {n: _via[i] for n, i, _, _ in FUNDS if i in _via}
    for (name, url, _), (v, error) in zip(jobs[:first], got):
        url = via.get(name, url)
        changed, held = compare(state, name, url, v, now) if v else ([], [])
        state["log"] += changed
        for h in held:
            if not any(f["label"] == h["label"] and f["new"] == h["new"] for f in state["found"]):
                state["found"].append(h)
        report.append({"name": name, "url": url, "n": len(v or ()), "changed": len(changed), "error": error})
    view = rules.view(state)
    for (name, url, _), (t, error) in zip(jobs[first:], got[first:]):
        if t is not None:
            state["read"][url] = now
            for f in candidates(t, view):
                if not any(g["key"] == f["key"] and g["new"] == f["new"] for g in state["found"]):
                    state["found"].append({**f, "from": name, "url": url, "at": now})
        report.append({"name": name, "url": url, "n": 0, "changed": 0, "press": True, "error": error})
    if all(r["error"] for r in report[:first]):
        raise c.ParseError("공식 사이트에 연결하지 못했습니다")
    return {**state, "log": state["log"][-40:], "found": state["found"][-20:], "report": report, "at": now}


def decide(state, key, new, take):
    """찾은 변경을 적용하거나(take) 지운다"""
    hit = next((f for f in state.get("found") or [] if f["key"] == key and str(f["new"]) == str(new)), None)
    if not hit:
        raise ValueError("이미 처리한 항목입니다")
    state = {**state, "found": [f for f in state["found"] if f is not hit]}
    if take and key:
        state["set"] = {**state.get("set", {}), key: hit["new"]}
        state["log"] = [*state.get("log", []), {**hit, "at": datetime.now().isoformat(timespec="minutes")}]
    return state


def undo(state, key, at):
    """자동으로 바꾼 값을 되돌린다"""
    hit = next((g for g in reversed(state.get("log") or []) if g["key"] == key and g["at"] == at), None)
    if not hit:
        raise ValueError("되돌릴 항목이 없습니다")
    return {**state, "set": {**state["set"], key: hit["old"]}, "log": [g for g in state["log"] if g is not hit]}


def load(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(path, state):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)