"""공고 목록·상세·경쟁률 수집. 표준 라이브러리만 사용한다.

목록 함수는 공고 dict 리스트를 돌려준다. 페이지 구조가 바뀌어 한 건도 못 읽으면
빈 목록 대신 ParseError 를 내서 화면의 '수집 상태'에 드러나게 한다.
"""
import html
import json
import re
import ssl
import urllib.parse
import urllib.request
from datetime import date, timedelta

UA = "Mozilla/5.0 (compatible; HousingNoticeBoard/1.0; personal use)"
AH = "https://www.applyhome.co.kr/ai/aia/"
LH = "https://apply.lh.or.kr/lhapply/apply/wt/wrtanc/"

_ctx = ssl.create_default_context()
# 전북개발공사 서버는 구형 암호 방식만 지원한다. 인증서 검증은 그대로 유지한다.
_old_ctx = ssl.create_default_context()
_old_ctx.set_ciphers("DEFAULT@SECLEVEL=1")


class ParseError(Exception):
    pass


def fetch(url, data=None, timeout=25):
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    req = urllib.request.Request(url, body, {"User-Agent": UA})
    ctx = _old_ctx if "jbdc.co.kr" in url else _ctx
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
        raw = r.read()
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp949", "replace")


# ---------- HTML 도우미 ----------

def clean(h):
    return re.sub(r"(?s)<!--.*?-->|<script.*?</script>|<style.*?</style>", "", h)


def text(h):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", h))).strip()


def rows(h):
    """[(행 원문, [셀 글자])]. 닫는 태그가 빠진 td 도 처리한다."""
    out = []
    for r in re.findall(r"(?s)<tr\b.*?</tr>", clean(h)):
        cells = [text("<td" + c) for c in re.split(r"<t[dh]\b", r)[1:]]
        out.append((r, cells))
    return out


def piped(h):
    t = html.unescape(re.sub(r"<[^>]+>", "|", clean(h)))
    t = re.sub(r"[|\s]*\|[|\s]*", "|", t)
    return re.sub(r"[ \t\r\n]+", " ", t)


def day(s):
    m = re.search(r"(20\d\d)[.\-/]\s?(\d{1,2})[.\-/]\s?(\d{1,2})", s or "")
    if m:
        return "%s-%02d-%02d" % (m[1], int(m[2]), int(m[3]))
    m = re.fullmatch(r"(20\d\d)(\d\d)(\d\d)", (s or "").strip())
    return "-".join(m.groups()) if m else None


def num(s):
    m = re.search(r"\d[\d,]*(?:\.\d+)?", s or "")
    return float(m[0].replace(",", "")) if m else None


def span(s):
    d = re.findall(r"20\d\d[.\-]\d{1,2}[.\-]\d{1,2}", s or "")
    return (day(d[0]), day(d[-1])) if d else (None, None)


SIDO = {
    "서울": "서울", "경기": "경기", "인천": "인천", "대전": "대전", "세종": "세종",
    "충남": "충남", "충청남": "충남", "충북": "충북", "충청북": "충북",
    "전북": "전북", "전라북": "전북", "전남": "전남", "전라남": "전남", "광주광역": "광주",
    "경북": "경북", "경상북": "경북", "경남": "경남", "경상남": "경남",
    "부산": "부산", "대구": "대구", "울산": "울산", "강원": "강원", "제주": "제주", "전국": "전국",
}


def sido(s):
    s = (s or "").strip()
    for k in sorted(SIDO, key=len, reverse=True):
        if s.startswith(k):
            return SIDO[k]
    return None


def city(addr):
    """'경기도 안산시 단원구 …' -> '안산시', 광역시는 구·군."""
    m = re.match(r"\s*\S+\s+([가-힣]+(?:시|군|구))(?=\s|$|\()", addr or "")
    return m[1] if m else None


def place_in(title):
    """제목에 적힌 '경기도 김포시' 같은 지역. 목록의 지역 칸이 '전국'일 때 쓴다."""
    m = re.search(r"((?:서울|부산|대구|인천|광주|대전|울산|세종)(?:특별자치|특별|광역)?시|[가-힣]{2,4}(?:특별자치)?도)\s+[가-힣]+(?:시|군|구)(?![가-힣])", title)
    return (sido(m[0]), city(m[0])) if m and sido(m[0]) else (None, None)


# 모집과 무관한 게시물
NOISE = re.compile(
    r"당첨|발표|결과|추첨|서류제출|계약체결|계약안내|계약일정|상가|점포|택지|토지\s?(?:분양|공급|매각)|용지|"
    r"입주안내|출시|공개$|입찰|매각|브로슈어|채용|위원|중단|소유권|개찰|납부|어린이집|주차|운영기관 선정|하자|점검|이전등기|경쟁률")
WANTED = re.compile(r"모집|공고")


def is_housing(title):
    return bool(WANTED.search(title)) and not NOISE.search(title)


def sale_kind(title):
    """분양 게시판에 섞여 올라오는 무순위·전세 공고를 구분한다."""
    return "무순위" if re.search("무순위|잔여세대", title) else "공공임대" if re.search("전세|임차인|임대주택", title) else "공공분양"


def rent_type(title):
    for k in ("행복주택", "국민임대", "영구임대", "통합공공임대", "장기전세", "미리내집", "전세임대",
              "매입임대", "희망하우징", "공공임대", "특화주택", "청년주택", "안심주택"):
        if k in title:
            return k
    return "임대"


def notice(source, key, agency, title, kind, **kw):
    n = dict(id=f"{source}:{key}", source=source, agency=agency, title=title.strip(), kind=kind,
             sub=None, sido=None, city=None, posted=None, start=None, end=None, state=None, url=None)
    n.update(kw)
    return n


def need(items, seen_rows, name):
    if not seen_rows:
        raise ParseError(f"{name}: 목록을 읽지 못했습니다 (페이지 구조가 바뀌었을 수 있음)")
    return items


# ---------- 청약홈 ----------

def _applyhome(path, pages, make):
    out = []
    for p in range(1, pages + 1):
        n = 0
        for r, c in rows(fetch(f"{AH}{path}?pageIndex={p}")):
            m = re.search(r'data-pbno="(\d+)"\s+data-hmno="(\d+)"(?:\s+data-hsecd="(\d+)")?', r)
            if m:
                n += 1
                out.append(make(c, m[1], m[2], m[3]))
        if p == 1:
            need(out, n, "청약홈")
        if n < 10:
            break
    return out


def applyhome_apt(pages=2):
    def make(c, pb, hm, _):
        rent = "임대" in c[2]
        public = c[1] != "민영"
        kind = "공공임대" if rent and public else "민간임대" if rent else "공공분양" if public else "민간분양"
        a, b = span(c[7])
        q = f"houseManageNo={hm}&pblancNo={pb}"
        return notice("ah1", hm, "청약홈", c[3], kind, sub=f"{c[1]} {c[2]}", sido=sido(c[0]), posted=day(c[6]),
                      start=a, end=b, result=day(c[8]), builder=c[4],
                      url=f"{AH}selectAPTLttotPblancDetail.do?{q}", comp_url=f"{AH}selectAPTCompetitionPopup.do?{q}")
    return _applyhome("selectAPTLttotPblancListView.do", pages, make)


def applyhome_remain(pages=2):
    def make(c, pb, hm, se):
        a, b = span(c[5])
        q = f"houseManageNo={hm}&pblancNo={pb}&houseSecd={se}"
        return notice("ah2", hm, "청약홈", c[2], "무순위", sub=c[1], sido=sido(c[0]), posted=day(c[4]),
                      start=a, end=b, result=day(c[6]), builder=c[3],
                      url=f"{AH}selectAPTRemndrLttotPblancDetailView.do?{q}",
                      comp_url=f"{AH}selectAPTRemndrCompetitionPopup.do?{q}")
    return _applyhome("selectAPTRemndrLttotPblancListView.do", pages, make)


def applyhome_other(pages=2):
    def make(c, pb, hm, se):
        a, b = span(c[6])
        q = f"houseManageNo={hm}&pblancNo={pb}&houseSecd={se}"
        return notice("ah3", hm, "청약홈", c[2], "민간임대" if "임대" in c[1] else "민간분양", sub=c[1],
                      sido=sido(c[0]), posted=day(c[5]), start=a, end=b, result=day(c[7]), builder=c[3],
                      url=f"{AH}selectPRMOLttotPblancDetailView.do?{q}",
                      comp_url=f"{AH}selectPRMOCompetitionPopup.do?{q}")
    return _applyhome("selectOtherLttotPblancListView.do", pages, make)


# ---------- LH ----------

def _lh(mi, sale):
    out, n = [], 0
    for r, c in rows(fetch(f"{LH}selectWrtancList.do?mi={mi}")):
        m = re.search(r'data-id1="(\w*)" data-id2="(\w*)" data-id3="(\w*)" data-id4="(\w*)"', r)
        if not m or len(c) < 8:
            continue
        n += 1
        title = re.sub(r"\s*(\d+일전|오늘|NEW)\s*$", "", c[2])
        if re.search(r"상가|토지|용지|어린이집", c[1] + title):
            continue
        where, town = sido(c[3]), None
        if where in (None, "전국"):
            named, town = place_in(title)
            where = named or where
        out.append(notice(
            "lh", m[1], "LH", title, "공공분양" if sale else "공공임대", sub=c[1], sido=where, city=town,
            posted=day(c[5]), end=day(c[6]), state=c[7],
            url=f"{LH}selectWrtancInfo.do?panId={m[1]}&ccrCnntSysDsCd={m[2]}&uppAisTpCd={m[3]}&aisTpCd={m[4]}&mi={mi}"))
    return need(out, n, "LH")


def lh_rent():
    return _lh(1026, False)


def lh_sale():
    return _lh(1027, True)


# ---------- 지방공사 ----------

def _sh(board, seq, sale):
    base = f"https://www.i-sh.co.kr/app/lay2/program/{board}/"
    out, n = [], 0
    for r, c in rows(fetch(f"{base}list.do?multi_itm_seq={seq}")):
        m = re.search(r"getDetailView\('(\d+)'\)", r)
        if m:
            n += 1
            if is_housing(c[1]):
                out.append(notice("sh", m[1], "SH 서울주택도시개발공사", c[1], sale_kind(c[1]) if sale else "공공임대",
                                  sub="분양" if sale else rent_type(c[1]), sido="서울", posted=day(c[3]),
                                  url=f"{base}view.do?seq={m[1]}&multi_itm_seq={seq}"))
    return need(out, n, "SH")


def sh_rent():
    return _sh("S48T1581C563/www/brd/m_247", 2, False)


def sh_sale():
    return _sh("S48T1581C561/www/brd/m_244", 1, True)


_SD = r"(?:[‘'’`]\s?(\d)\s?(\d)\s?\.\s?|(?<!\d)(\d\d)\.\s?(?=\d{1,2}\.\s?\d{1,2}\s?\.))?(\d{1,2})\.\s?(\d{1,2})\s?\."


def soco_days(s, first=None):
    """'‘26. 12. 30. (수) 09:00 ~ 01. 02. (토)' → (시작, 끝). '~ ‘26. 12. 31.' 처럼 끝만 적힌 줄은 (None, 끝)"""
    out, y = [], int(first[:4]) if first else None
    for a, b, c0, m, d in re.findall(_SD, s):
        yy = a + b or c0
        if yy:
            y = 2000 + int(yy)
        elif not y:
            continue
        elif out and out[-1][5:] > "%02d-%02d" % (int(m), int(d)):
            y += 1                                  # 해를 적지 않고 12월에서 1월로 넘어가는 기간
        try:
            out.append(date(y, int(m), int(d)).isoformat())
        except ValueError:
            continue
    if not out:
        return None, None
    return (None if re.match(r"\s*~", s) else out[0]), out[1] if len(out) > 1 else out[0]


def soco_body(content):
    """본문의 '■주택위치', '■공급호수', '■청약신청', '■서류심사 대상자 발표', '■서류사본제출' 줄을 읽는다."""
    p = re.sub(r"\s+", " ", piped(content or "").replace("|", " "))
    d = {"units": [], "areas": []}
    m = re.search(r"주택위치\s*:\s*([^■]+)", p)
    if m:
        d["address"] = re.sub(r"^서울시?\s", "서울특별시 ", m[1].strip())
    m = re.search(r"공급호수\s*:\s*([^■]+)", p)
    d["total"] = m[1].strip() if m else None
    m = re.search(r"청약신청\s*:\s*[‘'’]?(\d\d)\.\s?(\d{1,2})\.\s?(\d{1,2})\.([^■]*)", p)
    if m:
        y = 2000 + int(m[1])
        d["start"] = d["end"] = "%d-%02d-%02d" % (y, int(m[2]), int(m[3]))
        e = re.search(r"~\s*(?:[‘'’]?(\d\d)\.\s?)?(\d{1,2})\.\s?(\d{1,2})\.", m[4])
        if e:
            y2 = 2000 + int(e[1]) if e[1] else y + (int(e[2]) < int(m[2]))
            d["end"] = "%d-%02d-%02d" % (y2, int(e[2]), int(e[3]))
    m = re.search(r"서류\s?심사\s?대상자\s?발표\s*:\s*([^■]+)", p)
    if m:                                           # 당첨 발표가 아니라 서류를 낼 사람을 알리는 날이다
        d["paper"] = soco_days(m[1])[0]
    m = re.search(r"서류\s?(?:사본)?\s?[제세]출\s?(?:\([^)]*\))?\s*:\s*([^■]+)", p)
    if m:
        a, b = soco_days(m[1], d.get("paper") or d.get("start"))
        if b and b >= (d.get("paper") or d.get("end") or b):
            d["submit"] = [a or d.get("paper") or b, b]
    return d


def soco():
    out = []
    base = "https://soco.seoul.go.kr/youth/"
    for p in (1, 2):
        d = json.loads(fetch(base + "pgm/home/yohome/bbsListJson.json", {"bbsId": "BMSR00015", "pageIndex": p}))
        for x in d["resultList"]:
            public = x.get("optn2") == "1"
            if not NOISE.search(x["nttSj"]):
                out.append(notice("soco", x["boardId"], "서울 청년안심주택", x["nttSj"],
                                  "공공임대" if public else "민간임대", sub="청년안심주택", sido="서울",
                                  posted=day(x.get("optn1")), start=day(x.get("optn4")), builder=x.get("optn3"),
                                  inline=soco_body(x.get("content")),
                                  url=f"{base}bbs/BMSR00015/view.do?boardId={x['boardId']}&menuNo=400008"))
    return need(out, len(out), "청년안심주택")


def gh():
    out, n = [], 0
    for code in ("sr7150", "sr7155"):
        for p in (1, 2):
            for r, c in rows(fetch(f"https://apply.gh.or.kr/sb/sr/{code}/selectPbancRentHouseList.do?pageIndex={p}")):
                m = re.search(r'data-previewYn="(\w*)"\s+data-pbancNo="(\d+)"\s+data-pbancKndCd="(\w+)"', r)
                if not m:
                    continue
                n += 1
                if re.search(r"상가|매각", c[2]):
                    continue
                out.append(notice(
                    "gh", m[2], "GH 경기주택도시공사", c[2], "공공임대", sub=c[1], sido="경기",
                    city=c[3] if re.search("[시군]$", c[3]) else None, posted=day(c[5]), end=day(c[6]),
                    state=c[7] if c[7] != "-" else None,
                    url=f"https://apply.gh.or.kr/sb/sr/{code}/selectPbancDetailView.do"
                        f"?pbancNo={m[2]}&pbancKndCd={m[3]}&previewYn={m[1]}"))
    return need(out, n, "GH")


def dcco():
    out, n = [], 0
    for mid, sale in ((43, False), (37, True)):
        for r, c in rows(fetch(f"https://www.dcco.kr/web/board/list.do?mId={mid}")):
            m = re.search(r"brdIdx=(\d+)", r)
            if not m:
                continue
            n += 1
            i = 1 if sale else 2
            title = re.sub(r"^(\[[^\]]*\]\s*)+", "", c[i])
            if is_housing(title) and "산업" not in title:
                out.append(notice("dcco", m[1], "대전도시공사", title, sale_kind(title) if sale else "공공임대",
                                  sub="분양" if sale else rent_type(title), sido="대전", posted=day(c[i + 3]),
                                  state=None if sale else c[1] or None,
                                  url=f"https://www.dcco.kr/web/board/view.do?mId={mid}&brdIdx={m[1]}"))
    return need(out, n, "대전도시공사")


def jeonbuk_city(title):
    m = re.search(r"익산|군산|전주|정읍|남원|김제|완주|고창|부안|임실|순창|진안|무주|장수", title)
    if not m:
        return "전주시" if re.search(r"만성|혁신", title) else None
    return m[0] + ("시" if m[0] in ("익산", "군산", "전주", "정읍", "남원", "김제") else "군")


def jbdc():
    out, n = [], 0
    for r, c in rows(fetch("https://www.jbdc.co.kr/sale_lease/sale_lease.do")):
        m = re.search(r"setView\('(\d+)'\)", r)
        if m:
            n += 1
            if is_housing(c[2]):
                sale = c[1] == "분양"
                out.append(notice("jbdc", m[1], "전북개발공사", c[2], sale_kind(c[2]) if sale else "공공임대",
                                  sub="분양" if sale else rent_type(c[2]), sido="전북",
                                  city=jeonbuk_city(c[2]), posted=day(c[4]),
                                  url="https://www.jbdc.co.kr/notice/notice.do?bbsId=BBSMSTR_000000000011"
                                      f"&mode=view&nttId={m[1]}"))
    return need(out, n, "전북개발공사")


def ih():
    out, n = [], 0
    for path, sale in (("notice.jsp", False), ("board/house_notice.jsp", True)):
        h = clean(fetch("https://www.ih.co.kr/main/sale_lease/" + path))
        for li in re.split(r'<p class="title"', h)[1:]:
            m = re.search(r'(?s)href="(/main/bbs/bbsMsgDetail\.do\?msg_seq=(\d+)[^"]*)"\s*>(.*?)</a>', li)
            if not m:
                continue
            n += 1
            title = text(m[3])
            if is_housing(title):
                out.append(notice("ih", ("s" if sale else "r") + m[2], "iH 인천도시공사", title,
                                  sale_kind(title) if sale else "공공임대", sub="분양" if sale else rent_type(title),
                                  sido="인천", posted=day(text(li)),
                                  url="https://www.ih.co.kr" + html.unescape(m[1])))
    return need(out, n, "iH")


def ih_api(key):
    """홈페이지에 접속되지 않는 곳(공유용 사이트)에서 쓰는 인천도시공사 공식 API. data.go.kr 15149725 활용신청이 필요하다."""
    out, n, today = {}, 0, date.today()
    for page in range(1, 11):                        # 오래된 글부터 주므로 끝까지 읽는다
        q = urllib.parse.urlencode({"serviceKey": urllib.parse.unquote(key), "pageNo": page, "numOfRows": 30, "sj": "모집",
                                    "startCrtrYmd": today - timedelta(days=180), "endCrtrYmd": today})
        try:
            res = json.loads(fetch("https://apis.data.go.kr/B552831/ih_v2/slls-posts_v2?" + q))
            res = res.get("response", res)
            posts, total = res["body"].get("posts") or [], int(res["body"]["totalCount"])
        except urllib.error.HTTPError as e:
            raise ParseError("iH API: 활용신청이 아직 반영되지 않았습니다" if e.code in (401, 403) else f"iH API: 오류 {e.code}") from None
        except (ValueError, KeyError, AttributeError, TypeError):
            raise ParseError("iH API: 응답 형식이 바뀌었습니다") from None
        for x in posts:
            n += 1
            title, link = text(x.get("sj") or ""), html.unescape(x.get("link") or "")
            home = "bcd=sale_lease" in link           # 분양 게시판. 같은 공고가 일반 게시판(notice)에도 올라오면 이쪽만 남긴다
            sale, m = home or "분양" in (x.get("seNm") or ""), re.search(r"msg_seq=(\d+)", link)
            same = (title, day(x.get("crtYmd")))
            if m and is_housing(title) and re.search(r"모집", title) and re.search(r"주택|아파트|입주자|임차인", title) and "공모" not in title and (home or same not in out):
                out[same] = (notice("ih", ("s" if home else "r") + m[1], "iH 인천도시공사", title,
                                  sale_kind(title) if sale else "공공임대", sub="분양" if sale else rent_type(title),
                                  sido="인천", posted=day(x.get("crtYmd")),
                                  url=urllib.parse.urljoin("https://www.ih.co.kr/", link)))
        if page * 30 >= total:
            break
    return need(list(out.values()), n, "iH")


# ---------- 마이홈 공식 API (선택: 인증키 필요) ----------

def _myhome_pages(key, op):
    begin = (date.today() - timedelta(days=60)).strftime("%Y%m")
    seen = set()
    for page in range(1, 11):
        q = urllib.parse.urlencode({"serviceKey": urllib.parse.unquote(key), "numOfRows": 500, "pageNo": page, "yearMtBegin": begin})
        raw = fetch(f"https://apis.data.go.kr/1613000/HWSPR02/{op}?{q}")
        try:
            res = json.loads(raw)["response"]
        except (ValueError, KeyError):
            raise ParseError("마이홈 API: 인증키가 맞는지, 활용신청이 승인됐는지 확인해 주세요")
        if res["header"].get("resultCode") not in ("00", "03"):
            raise ParseError("마이홈 API: " + str(res["header"].get("resultMsg")))
        body = res.get("body") or {}
        items = body.get("item") or (body.get("items") or {}).get("item") or []
        new = [x for x in ([items] if isinstance(items, dict) else items) if json.dumps(x, sort_keys=True) not in seen]
        if not new:
            return
        seen.update(json.dumps(x, sort_keys=True) for x in new)
        yield from new


def myhome(key):
    """시·군 도시공사까지 모으는 국토교통부 API(전국). data.go.kr 인증키가 있을 때만 쓴다."""
    out, replaced = {}, set()
    for op, kind in (("rsdtRcritNtcList", "공공임대"), ("ltRsdtRcritNtcList", "공공분양")):
        for x in _myhome_pages(key, op):
            pid, town = f"{x['pblancId']}", (x.get("signguNm") or "").split(" ")[0]
            address = (x.get("fullAdres") or "").strip() or None
            if x.get("beforePblancId"):
                replaced.add(f"{x['beforePblancId']}")
            n = out.get(pid)
            if not n:
                lh = re.search(r"apply\.lh\.or\.kr.*panId=(\w+)", x.get("url") or "")
                n = out[pid] = notice("myhome", pid, x.get("suplyInsttNm") or "마이홈", x["pblancNm"], kind,
                                      sub=x.get("suplyTyNm") or "분양주택", sido=sido(x.get("brtcNm")),
                                      posted=day(x.get("rcritPblancDe")), start=day(x.get("beginDe")),
                                      end=day(x.get("endDe")), result=day(x.get("przwnerPresnatnDe")),
                                      url=x.get("url") or x.get("pcUrl"), twin=f"lh:{lh[1]}" if lh else None)
                n["inline"] = {"units": [], "areas": [], "complexes": [], "price_label": "분양가"}
                if x.get("beforePblancId"):
                    n["before"] = f"myhome:{x['beforePblancId']}"      # 이 공고가 대신하는 앞 공고
            d = n["inline"]
            won = lambda v: round(float(v) / 10000) if v and float(v) else None
            price = sum(float(x.get(k) or 0) for k in ("enty", "prtpay", "surlus")) if kind == "공공분양" else 0
            u = {"type": x.get("hsmpNm") or x.get("houseTyNm"), "count": x.get("sumSuplyCo") or None,
                 "deposit": won(x.get("rentGtn")), "rent": won(x.get("mtRntchrg")), "price": won(price), "address": address}
            if u not in d["units"]:
                d["units"].append(u)
            if town and town not in d["areas"]:
                d["areas"].append(town)
            if address and address not in d["complexes"]:
                d["complexes"].append(address)
    for n in out.values():
        d = n["inline"]
        d["address"] = d["complexes"][0] if d["complexes"] else None
        n["city"] = d["areas"][0] if len(d["areas"]) == 1 else None
    return [n for pid, n in out.items() if pid not in replaced]


SOURCES = {
    "청약홈 아파트": applyhome_apt, "청약홈 무순위·잔여세대": applyhome_remain, "청약홈 오피스텔·민간임대": applyhome_other,
    "LH 임대": lh_rent, "LH 분양": lh_sale, "SH 임대": sh_rent, "SH 분양": sh_sale, "서울 청년안심주택": soco,
    "GH 경기": gh, "대전도시공사": dcco, "전북개발공사": jbdc, "iH 인천": ih,
}


# ---------- 상세 ----------

SPECIAL = ["다자녀", "신혼부부", "생애최초", "청년", "노부모", "신생아", "기관추천", "이전기관", "기타"]


def area_of(t):
    m = re.match(r"0*(\d+(?:\.\d+)?)", t or "")
    return float(m[1]) if m else None


def _detail_ah1(h):
    units, order = {}, []
    for _, c in rows(h):
        i = next((k for k in (0, 1) if len(c) > k and re.fullmatch(r"\d{3}\.\d+\w*", c[k])), None)
        if i is None:
            continue
        v = c[i:]
        u = units.get(v[0])
        if u is None:
            u = units[v[0]] = {"type": v[0].lstrip("0"), "area": area_of(v[0])}
            order.append(u)
        if len(v) >= 6 and "(" in v[5]:
            u.update(supply_area=num(v[1]), general=int(num(v[2]) or 0), special=int(num(v[3]) or 0),
                     count=int(num(v[4]) or 0))
        elif len(v) >= 11:
            u["special_by"] = {k: int(num(x) or 0) for k, x in zip(SPECIAL, v[1:10]) if num(x)}
        elif len(v) >= 2 and num(v[1]):
            u["price"] = int(num(v[1]))
    return order


def _detail_ah2(h):
    if re.search(r"\d{10}\(\d+\)", h):  # 불법행위 재공급은 일반 분양과 같은 표를 쓴다
        return _detail_ah1(h)
    out = []
    for _, c in rows(h):
        if len(c) >= 2 and re.fullmatch(r"\d{2,3}\.\d+\w*", c[0]):
            u = {"type": c[0].lstrip("0"), "area": area_of(c[0]), "count": int(num(c[1]) or 0)}
            if len(c) >= 3 and re.fullmatch(r"[\d,]+", c[2]):
                u["price"] = int(num(c[2]))
            out.append(u)
    return out


def _detail_ah3(h):
    units = {}
    for _, c in rows(h):
        if len(c) >= 4 and re.fullmatch(r"\d{10}\(\d+\)", c[-1]):
            i = next((k for k in range(1, len(c)) if re.fullmatch(r"\d{1,3}\.\d{2,4}", c[k])), None)
            if i:
                units[(c[i - 2] if i > 1 else "-", c[i - 1])] = {
                    "type": c[i - 1], "area": float(c[i]), "count": int(num(c[-2]) or 0)}
        elif len(c) >= 3 and units and num(c[-2]) is not None:
            hit = [k for k in units if k[1] == c[-3]]
            if len(hit) > 1:
                hit = [k for k in hit if k[0] == c[0]]
            for k in hit:
                units[k]["price"] = int(num(c[-2]))
    return list(units.values())


def _detail_apply(n, h):
    p = piped(h)
    d = {"units": {"ah1": _detail_ah1, "ah2": _detail_ah2, "ah3": _detail_ah3}[n["source"]](h), "areas": []}
    heads = []
    for _, c in rows(h):
        if len(c) < 2:
            continue
        if c[0] == "공급위치":
            d["address"] = c[1]
        elif c[0] == "공급규모":
            d["total"] = c[1]
        elif "구분" in c[:2] and "접수장소" in c:
            heads = c[c.index("구분") + 1:c.index("접수장소")]
        elif c[0] in ("특별공급", "일반공급", "1순위", "2순위") and day(c[1]):
            cells = [(k, *span(x)) for k, x in zip(heads or ["접수기간"], c[1:]) if day(x)]
            d.setdefault("schedule", []).append({"who": c[0], "days": [["" if k == "접수기간" else k, a, b] for k, a, b in cells]})
    m = re.search(r"특이사항\s*:\s*([^|]*)", p)
    d["flags"] = m[1].strip() if m else ""
    m = re.search(r"입주예정월\s*:\s*([\d.\-]+)", p)
    d["move_in"] = m[1] if m else None
    if n["kind"] == "민간임대":
        d["price_label"] = "임대보증금"
    return d


def lh_schedule(h, p):
    """LH 공급일정: 공공분양은 '구분|신청일시|신청방법' 표, 여러 단지 임대는 안내 글의 '신청접수일 : 단지('26.12.29 화, …)'"""
    out = []
    for _, c in rows(h):
        if len(c) == 3 and re.fullmatch(r"20\d\d\.\d\d\.\d\d \d\d:\d\d ~ 20\d\d\.\d\d\.\d\d \d\d:\d\d", c[1]):
            who = "일반공급" if re.match(r"일반|신생아 ?우선|[12]순위", c[0]) else "특별공급" if re.search("특별|기관추천|협의양도|철거|유공자|장애인", c[0]) else c[0]
            days = [["", *span(c[1])]]
            old = next((x for x in out if x["who"] == who and x["days"] == days), None)
            if not old:
                out.append(old := {"who": who, "days": days, "names": []})
            old["names"].append(re.sub(r"\s?특별(?=$|\()|\(85㎡이하\)", "", c[0]))
    if not out:
        m = re.search(r"신청\s?접수일\s*:\s*([^|]{5,400}?)(?=\s-\s|\||$)", p)
        got = re.findall(r"([가-힣][가-힣A-Za-z0-9]{2,20})\(\s*[‘'’]?(\d\d)\.\s?(\d{1,2})\.\s?(\d{1,2})\.?\s*[월화수목금토일(]", m[1]) if m else []
        if len(got) > 1:
            out = [{"who": k, "days": [["", *["20%s-%02d-%02d" % (y, int(a), int(b))] * 2]]} for k, y, a, b in got]
    return out


def _won(s):
    v = num(s) if re.search(r"\d", s or "") else None
    return round(v / 10000) if v and v >= 10000 else None


def _detail_lhgh(n, h):
    """LH·GH 상세: 단지별 소재지 + 주택형 표 + 접수 일정 + 신청 순위 표."""
    # '접수처 정보' 뒤의 주소는 접수 사무실과 본사 주소라 단지 위치로 읽으면 안 된다
    c0 = re.split(r"접수처\s?정보", clean(h))[0]
    d = {"units": [], "areas": [], "complexes": [], "ranks": []}
    addr, head = None, []
    for m in re.finditer(r"(?s)<tr\b.*?</tr>|소재지(?:\s|:|<[^>]+>)*([^<|]{6,120})", c0):
        blk = m[0]
        if not blk.startswith("<tr"):
            a = text(m[1])
            if sido(a) and "선택" not in a and len(d["complexes"]) < 30:
                addr = a
                if a not in d["complexes"]:
                    d["complexes"].append(a)
            continue
        c = [text("<td" + x) for x in re.split(r"<t[dh]\b", blk)[1:]]
        if "주택형" in c and any(x.startswith("전용면적") for x in c):
            head = [re.sub(r"\s+|\(.*", "", x) for x in c]
        at = lambda name, k: c[head.index(name)] if name in head and head.index(name) < len(c) else c[k]      # 열이 공고마다 달라 제목으로 찾는다
        if "소재지" in c and c.index("소재지") + 1 < len(c):
            a = c[c.index("소재지") + 1]
            if sido(a):
                addr = a
                if a not in d["complexes"]:
                    d["complexes"].append(a)
        elif len(c) >= 5 and re.fullmatch(r"\d{1,3}(\.\d+)?", c[1]) and 8 < float(c[1]) < 300 and re.search(r"\d", c[0]) \
                and re.search(r"형|\d\d", c[0]):
            u = {"type": re.sub(r"\.0000", "", c[0]), "area": float(c[1]), "address": addr}
            if n["kind"] == "공공분양":
                v = num(c[4]) or 0
                # LH 분양가는 공고에 따라 원 단위와 천원 단위가 섞여 있다
                u.update(count=int(num(c[3]) or 0), price=round(v / 10000 if v >= 1e7 else v / 10) or None)
            else:
                u.update(count=int(num(at("금회공급세대수", 2)) or 0), deposit=_won(at("임대보증금", 3)), rent=_won(at("월임대료", 4)))
                if "금회공급세대수" in head and "세대수" in head and num(at("세대수", 2)) != u["count"]:
                    u["homes"] = int(num(at("세대수", 2)) or 0)            # 단지의 전체 세대수
            d["units"].append(u)
        elif len(c) == 2 and re.fullmatch(r"[1-4]순위", c[0]) and len(d["ranks"]) < 8:
            d["ranks"].append([c[0], c[1][:300]])
    used = [u["address"] for u in d["units"] if u.get("address")]
    d["address"] = used[0] if used else (d["complexes"][0] if d["complexes"] else None)
    d["complexes"] = list(dict.fromkeys(used)) or d["complexes"][:1]
    p = piped(h)
    if n["source"] == "lh":
        i = p.find("|공고상태|")
        # 공급정보 표의 칸만 본다. 그 뒤와 안내 문장에는 접수처·LH 본사 주소가 섞여 있다
        body = re.split(r"\|(?:공급일정|관심공고등록)\|", p[i:])[0] if i >= 0 else ""
        d["areas"] = sorted({city(a) for a in d["complexes"]} - {None}) or sorted(set(re.findall(
            r"\|(?:[가-힣]{2,4}(?:특별자치도|특별자치시|통합특별시|특별시|광역시)|(?:경기|충청[남북]|전라[남북]|경상[남북])도|"
            r"서울|경기|인천|대전|세종|충남|충북|전북|전남|광주|경북|경남|부산|대구|울산|강원|제주) ([가-힣]{1,4}[시군구])(?=[|( ]|$)", body)))
    m = re.search(r"주택관리번호는\s*(\d{10})", p)
    d["manage_no"] = m[1] if m else None
    if n["source"] == "gh":
        m = re.search(r"온라인접수기간\s*:?\|?\s*:?\s*([\d.: ~|]+)", p)
        s = m[1] if m else ""
    else:
        i = p.find("|공급일정|")
        seg = p[i:p.find("발표", i) if p.find("발표", i) > 0 else i + 1500] if i > 0 else ""
        s = seg
    a, b = span(s)
    d["start"], d["end"] = a, b
    if n["source"] == "lh":
        d["schedule"] = lh_schedule(h, p)
        if d["schedule"]:
            all_days = [x for r in d["schedule"] for _, x, y in r["days"]] + [y for r in d["schedule"] for _, x, y in r["days"]]
            d["start"], d["end"] = min(all_days), max(all_days)
        elif len(d["complexes"]) > 1 and "단지별 공급일정은 공고문을 참조" in p:
            d["apart"] = True                       # 단지마다 접수일이 다를 수 있다
        m = re.search(r"\|서류제출\s?대상자\s?발표일\s?[:|]+(20\d\d\.\d\d\.\d\d)", p)
        d["paper"] = day(m[1]) if m else None
        m = re.search(r"\|(?:당첨자\s?)?서류\s?(?:접수|제출)\s?기간\s?[:|]+([\d. ~:]+)\|", p)
        d["submit"] = list(span(m[1])) if m and day(m[1]) else None
        if d["submit"] and (date.fromisoformat(d["submit"][1]) - date.fromisoformat(d["submit"][0])).days > 45:
            d["submit"] = None                      # LH 가 끝나는 달을 잘못 적어 둔 공고가 있다
        m = re.search(r"\|공고상태\|([^|]+)\|", p)
        d["state"] = m[1] if m else None
        m = re.search(r"\|모집인원\|합계\|([\d,]+)\|", p)
        if m and not d["units"] and num(m[1]):
            d["total"] = f"{m[1]}명 모집(예비 포함)"
    m = re.search(r"당첨자\s?발표일자?\s*\|?:?\|?\s*(20\d\d\.\d\d\.\d\d)", p)
    d["result"] = day(m[1]) if m else None
    m = re.search(r"입주예정[월일]\s*[:|]+\s*(\d{4}[년.\s]+\d{1,2}월?)", p)
    d["move_in"] = m[1] if m else None
    m = re.search(r"\|임대조건\|([^|]{5,300})", p)
    d["terms"] = m[1] if m else None
    return d


def _detail_board(n, h):
    """게시판형 공고: 본문에 적힌 접수 기간만 신뢰할 수 있을 때 읽는다."""
    p = piped(h)
    d = {"units": [], "areas": []}
    m = re.search(r"(?:청약|신청|접수)\s?(?:접수|신청)?\s?(?:기간|일정|일시|일)?[^0-9]{0,25}"
                  r"(20\d\d\.\s?\d{1,2}\.\s?\d{1,2})[^~|]{0,20}~\s*(?:(20\d\d)\.\s?)?(\d{1,2})\.\s?(\d{1,2})", p)
    if m:
        a = day(m[1])
        year = m[2] or int(a[:4]) + (int(m[3]) < int(a[5:7]))          # 해를 적지 않고 12월에서 1월로 넘어가는 기간
        b = "%s-%02d-%02d" % (year, int(m[3]), int(m[4]))
        if a <= b and (not n.get("posted") or a >= n["posted"]) and int(m[3]) <= 12:
            d["start"], d["end"] = a, b
    return d


DETAIL = 2      # 상세 읽는 법을 고치면 올린다. 마감 전 공고의 상세를 한 번 다시 읽는다.


def detail(n, alone=False):
    """alone: 마이홈 자료가 가리키는 LH 공고가 LH 목록에 없을 때. 접수 기간과 마감 여부는 LH 페이지를 따른다."""
    return {**_detail(n, alone), "v": DETAIL}


def _detail(n, alone):
    if n.get("inline"):
        d = dict(n["inline"])
        d["areas"] = sorted(set(d["areas"]))
        if alone:
            x = _detail_lhgh({**n, "source": "lh"}, fetch(n["url"]))
            d["own"] = {k: x[k] for k in ("state", "start", "end", "result") if x.get(k)}
        return d
    h = fetch(n["url"])
    if n["source"].startswith("ah"):
        d = _detail_apply(n, h)
        if not d.get("address"):
            raise ParseError("상세 내용을 읽지 못했습니다")
        return d
    if n["source"] in ("lh", "gh"):
        return _detail_lhgh(n, h)
    return _detail_board(n, h)


# ---------- 경쟁률 ----------

def competition(n):
    """주택형별 1순위 경쟁률(접수건수/공급세대수)과 당첨가점. 아직 발표 전이면 []."""
    units, last = {}, None
    for _, c in rows(fetch(n["comp_url"])):
        if n["source"] == "ah1":
            if len(c) < 6 or not re.fullmatch(r"\d{3}\.\d+\w*", c[0]) or c[2] not in ("1순위", "2순위"):
                continue
            u = units.setdefault(c[0], {"type": c[0].lstrip("0"), "area": area_of(c[0]),
                                        "count": int(num(c[1]) or 0), "applied": 0, "other_won": False})
            local = c[3] == "해당지역"
            if c[2] == "1순위":
                u["applied"] += int(num(c[4]) or 0)
                # 기타지역 경쟁률이 '-' 가 아니면 물량이 기타지역까지 넘어갔다는 뜻
                if not local and c[5] not in ("-", ""):
                    u["other_won"] = True
            if len(c) >= 11 and num(c[8]):
                u["score_local" if c[7] == "해당지역" else "score_other"] = int(num(c[8]))
                if c[7] != "해당지역":
                    u["other_won"] = True
        elif c and c[0] == "접수현황" and last:  # 불법행위 재공급: 유형별 접수건수 행
            last["applied"] += sum(int(num(x) or 0) for x in c[1:])
        elif len(c) >= 4 and re.fullmatch(r"[\d,]+", c[1]):
            last = units.setdefault(c[0], {"type": c[0].lstrip("0"), "area": area_of(c[0]) if "." in c[0] else None,
                                           "count": int(num(c[1])), "applied": 0})
            if re.fullmatch(r"[\d,]+", c[2]):
                last["applied"] += int(num(c[2]))
            elif c[2] in ("특별공급", "일반공급") and len(c) >= 6:  # 공공지원 민간임대: 공급유형별 행
                last["applied"] += int(num(c[-2]) or 0)
    out = [u for u in units.values() if u["count"]]
    for u in out:
        u["rate"] = round(u["applied"] / u["count"], 2)
    return out if any(u["applied"] for u in out) else []
