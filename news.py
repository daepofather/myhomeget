"""부동산 뉴스 수집: 언론사 공식 RSS(최신)와 언론사가 공개하는 '많이 본 부동산 기사' 순위.

조회수 숫자를 공개하는 언론사는 없어서 순위만 쓴다. 본문은 저장하지 않으며,
요약은 지역을 가려내는 데만 쓰고 화면에는 제목·언론사·시각·링크만 보여준다.
"""
import html
import re
import time
import urllib.parse
from datetime import date, datetime, timedelta
from functools import lru_cache

import regions as table
import rules
from collector import ParseError, fetch, text

KEEP_DAYS = 31
POLICY_DAYS = 180      # 정부 발표는 오래 유효해 더 길게 둔다
# 언론사: (RSS 주소, 부동산 전용 여부). 자동 수집을 막아 둔 곳(robots.txt)은 넣지 않는다
FEEDS = {
    "매일경제": ("https://www.mk.co.kr/rss/50300009/", True),
    "한국경제": ("https://www.hankyung.com/feed/realestate", True),
    "서울경제": ("https://www.sedaily.com/rss/realestate", True),
    "이데일리": ("http://rss.edaily.co.kr/realestate_news.xml", True),
    "파이낸셜뉴스": ("https://www.fnnews.com/rss/r20/fn_realnews_realestate.xml", True),
    "헤럴드경제": ("https://biz.heraldcorp.com/rss/google/realestate", True),
    "조선비즈": ("https://biz.chosun.com/arc/outboundfeeds/rss/category/real_estate/?outputType=xml", True),
    "뉴스핌": ("http://rss.newspim.com/news/category/104", True),
    "리얼캐스트": ("https://www.rcast.co.kr/rss/allArticle.xml", False),
    "국토매일": ("http://www.pmnews.co.kr/rss/rss_news.php", False),
    "뉴시스": ("https://www.newsis.com/RSS/economy.xml", False),
    "연합뉴스TV": ("http://www.yonhapnewstv.co.kr/category/news/economy/feed/", False),
    "머니투데이": ("https://rss.mt.co.kr/mt_news.xml", False),
    "이투데이": ("https://rss.etoday.co.kr/eto/etoday_news_all.xml", False),
    "시사저널이코노미": ("https://www.sisajournal-e.com/rss/allArticle.xml", False),
    "더스쿠프": ("https://www.thescoop.co.kr/rss/allArticle.xml", False),
    "조선일보": ("https://www.chosun.com/arc/outboundfeeds/rss/category/economy/?outputType=xml", False),
    "동아일보": ("https://rss.donga.com/economy.xml", False),
    "경향신문": ("https://www.khan.co.kr/rss/rssdata/economy_news.xml", False),
    "세계일보": ("https://www.segye.com/Articles/RSSList/segye_economy.xml", False),
    "SBS": ("https://news.sbs.co.kr/news/SectionRssFeed.do?sectionId=02", False),
    "MBN": ("https://www.mbn.co.kr/rss/economy/", False),
    "JTBC": ("https://news-ex.jtbc.co.kr/v1/get/rss/section/economy", False),
    "노컷뉴스": ("https://rss.nocutnews.co.kr/category/economy.xml", False),
    "오마이뉴스": ("https://rss.ohmynews.com/rss/economy.xml", False),
    "프레시안": ("https://www.pressian.com/api/v3/site/rss/section/67", False),
    "인천투데이": ("https://www.incheontoday.com/rss/allArticle.xml", False),
    "대전일보": ("https://www.daejonilbo.com/rss/allArticle.xml", False),
    "충청투데이": ("https://www.cctoday.co.kr/rss/allArticle.xml", False),
    "매일신문": ("https://www.imaeil.com/rss", False),
    "하우징헤럴드": ("https://www.housingherald.co.kr/rss/allArticle.xml", False),
    "한국주택경제": ("https://www.arunews.com/rss/allArticle.xml", False),
    "연합뉴스": ("https://www.yna.co.kr/rss/economy.xml", False),
    "연합뉴스 전국": ("https://www.yna.co.kr/rss/local.xml", False),
    "인천일보": ("https://www.incheonilbo.com/rss/allArticle.xml", False),
    "굿모닝충청": ("https://www.goodmorningcc.com/rss/allArticle.xml", False),
    "충청매일": ("https://www.ccdailynews.com/rss/allArticle.xml", False),
    "전북도민일보": ("https://www.domin.co.kr/rss/allArticle.xml", False),
    "전민일보": ("https://www.jeonmin.co.kr/rss/allArticle.xml", False),
}
# 정책브리핑(korea.kr)에 올라오는 부처 보도자료: 부처 → (부처 번호, 지난 자료를 찾을 검색어)
OFFICES = {"국토교통부": ("A00006", ("주택", "전세", "청약", "부동산", "임대", "재건축", "공시가격")), "금융위원회": ("C00003", ("주택", "대출", "전세")),
           "재정경제부": ("A00041", ("주택", "부동산")), "국세청": ("B00004", ("주택", "부동산")), "행정안전부": ("A00031", ("주택", "취득세"))}
# 언론사: (순위 화면, 순위가 시작되는 글자, 끝나는 글자, 기사 주소 모양)
RANKS = {
    "매일경제": ("https://www.mk.co.kr/news/ranking/realestate", 'class="ak_pnews_area"', "</main>", r"https://www\.mk\.co\.kr/news/[a-z-]+/\d+"),
    "서울경제": ("https://www.sedaily.com/realestate", "많이 본 뉴스</h2>", "</aside>", r"/article/\d+"),
    "헤럴드경제": ("https://biz.heraldcorp.com/realestate", "많이 본 부동산 기사", "</article>", r"https://biz\.heraldcorp\.com/article/\d+"),
    "머니투데이": ("https://www.mt.co.kr/estate", 'class="most_view_list"', "</ul>", r"https://www\.mt\.co\.kr/[a-z]+/[\d/]+"),
}
TOPIC = re.compile(r"아파트|부동산|분양|주택|재건축|재개발|정비사업|전세|월세|집값|청약|오피스텔|빌라|신도시|주거|택지|그린벨트|"
                   r"공시가|종부세|주담대|LH|입주\s?물량|입주자|도시개발|역세권")
# 실거래가를 기계가 문장으로 옮긴 기사, 조합의 용역 입찰 공고, 인사·부고
AUTO = re.compile(r"\[MAI\s?부동산\]|입찰\s?공고|(?:업체|용역|시공자|설계자)\S*(?: \d+종)? 선정$|\[(?:인사|부고)\]|^(?:인사|부고)\b")

# 집을 구하는 사람과 관련된 정책인지: 대상(HOME)과 정책을 나타내는 말(POLICY)이 함께 있어야 한다
HOME = re.compile(TOPIC.pattern + r"|주담대|담보대출|가계대출|가계부채|DSR|LTV|양도세|취득세|보유세|재산세|토허|토지거래|전월세|임대차|임대사업|임차인|주거|특공|디딤돌|버팀목|보금자리|이전기관")
POLICY = re.compile(r"대책|정책|법안|개정|입법|시행령|규제|(?:기준|요건|한도|자격|제한|심사)\S*\s?(?:완화|강화)|제도|세제|종부세|양도세|취득세|보유세|재산세|공시가|DSR|LTV|토허|토지거래허가|특공|특별공급|"
                    r"국토부|국토장관|국토차관|국토교통부|금융위|금융당국|기재부|재경부|(?<![의文])정부|국회|(?<!前)(?<!전 )대통령|당정|공급\s?(?:계획|방안|대책)|로드맵|개편|폐지|유예|의무화|지원금|디딤돌|버팀목|보금자리|이전 계획")
TOPICS = {
    "대출·금융": r"대출|금리|주담대|DSR|LTV|디딤돌|버팀목|보금자리|모기지|가계부채|주택\s?연금|보증(?!금)|청약\s?통장|PF\b",
    "세금·공시가격": r"세제|종부세|종합부동산세|양도세|취득세|보유세|재산세|공시가|비과세|세무|탈세|세금|표준주택",
    "청약·분양": r"청약|특공|특별공급|분양",
    "공급·신도시": r"공급|(?<!혁)신도시|택지|착공|첫 삽|공공주택|도시개발|복합사업|그린벨트|유휴부지",
    "임대·전월세": r"임대|전세(?!버스)|월세|전월세|임차|주거복지|주거급여|안심신탁|행복주택|특화주택|최저주거",
    "규제지역·거래": r"규제지역|토허|토지거래|투기|이상거래|실거래|거래",
    "재건축·재개발": r"재건축|재개발|정비",
}


def when_is(title, at):
    """제목에 날짜가 적힌 시행·기한: "12월 15일까지", "'27.1.1일부터", "16일부터" → {date, end}. 없으면 None."""
    m = re.search(r"(?:['‘’`]?(20\d\d|\d\d)(?:년|\.)\s?)?(?:(\d{1,2})(?:월|\.)\s?)?(\d{1,2})일\s?(부터|까지)", title)
    if not m or not at:
        return None
    y, mo, d = int(at[:4]), int(at[5:7]), int(m[3])
    try:
        if m[2]:
            month = int(m[2])
            year = int(m[1]) % 100 + 2000 if m[1] else y + (month < mo - 6)
        else:                                         # 달을 적지 않은 '16일부터'는 발표한 날에서 가장 가까운 다음 16일
            year, month = (y, mo) if d >= int(at[8:10]) else (y + mo // 12, mo % 12 + 1)
        return {"date": date(year, month, d).isoformat(), "end": m[4] == "까지"}
    except ValueError:
        return None


def topics(title):
    return [k for k, r in TOPICS.items() if re.search(r, title)] or ["그 밖"]


# 뉴스 탭의 두 상자가 맡는 주제. 두 쪽에 다 걸리는 기사는 정책 쪽으로 본다
POLICY_BOX = ("대출·금융", "규제지역·거래", "세금·공시가격")
SUPPLY_BOX = ("임대·전월세", "공급·신도시", "재건축·재개발", "청약·분양")


def supply_news(a):
    """공급 상자에 넣을 기사인가. 단지 홍보, 의견 글, 가벼운 기사는 뺀다"""
    t = a["title"]
    kinds = topics(t)
    return bool(any(k in SUPPLY_BOX for k in kinds) and not any(k in POLICY_BOX for k in kinds) and HOME.search(t)
                and not OPINION.search(t) and not LIGHT.search(t) and "버스" not in t
                and not re.search(r"견본주택|호재|배후|투자|단독주택용지|경쟁률|브랜드|프리미엄|특화 설계|공급계약|전력 공급|자금 공급|유동성 공급", t))


def policy_words(a):
    """정책 기사이면 그 근거가 된 말들, 아니면 빈 집합"""
    t = a["title"]
    if "버스" in t:                                   # '전세버스' 유가보조금
        return set()
    if a["press"] in OFFICES:
        return set(POLICY.findall(t)) | {"정부 발표"}
    if not HOME.search(t) or OPINION.search(t) or LIGHT.search(t):
        return set()
    found = set(POLICY.findall(t))
    # 단지 홍보·청약 성적 기사에 나온 '특공'은 제도 이야기가 아니다
    return set() if found <= {"특공", "특별공급"} and re.search(r"\d+일|분양|경쟁률|1순위|단지", t) else found


OPINION = re.compile(r"\[[^\]]*(?:시론|칼럼|기고|사설|데스크|기자수첩|인터뷰|인사|동정)[^\]]*\]|칼럼|사설|한국부동산원 사칭")

EVENT = re.compile(r"화재|방화|소방|감식|숨진|숨져|사망|참변|비극|흉기|살인")     # 종합 뉴스에서 '주택' 때문에 걸리는 사건·사고


def plain(s):
    s = re.sub(r"<!\[CDATA\[|\]\]>", "", s or "")
    s = html.unescape(re.sub(r"<[^>]+>", " ", html.unescape(s)))
    s = re.sub(r"(?<![&A-Za-z])(quot|hellip|[lr][sd]quo|middot|amp);", lambda m: html.unescape(f"&{m[0]}"), s)     # '&' 가 빠진 기호
    return re.sub(r"[\s\u200b\ufeff]+", " ", s).strip()


MONTH = {m: i for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), 1)}


def when(s):
    """여러 모양의 시각 → '2026-12-26T14:51' (한국 시각)"""
    s = s or ""
    m = re.search(r"(\d{1,2}) ([A-Z][a-z]{2}) (20\d\d) (\d\d):(\d\d)", s)
    if m and m[2] in MONTH:
        t = (int(m[3]), MONTH[m[2]], int(m[1]), int(m[4]), int(m[5]))
    else:
        m = re.search(r"(20\d\d)-(\d\d)-(\d\d)[T ](\d\d):(\d\d)", s)
        if not m:
            return None
        t = tuple(map(int, m.groups()))
    try:
        d = datetime(*t)
    except ValueError:
        return None
    if re.search(r"GMT|UTC|Z\s*$|\+00:?00", s):
        d += timedelta(hours=9)
    return min(d, datetime.now()).isoformat(timespec="minutes")


def address(u, base):
    """언론사 자기 주소만 받는다. 추적용 꼬리표는 뗀다."""
    u = urllib.parse.urljoin(base, plain(u))
    p = urllib.parse.urlsplit(u)
    root = ".".join(urllib.parse.urlsplit(base).hostname.split(".")[-3:]).removeprefix("www.").removeprefix("rss.").removeprefix("biz.")
    if p.scheme not in ("http", "https") or not p.hostname or not (p.hostname == root or p.hostname.endswith("." + root)):
        return None
    q = [(k, v) for k, v in urllib.parse.parse_qsl(p.query) if not k.startswith("utm_")]
    return urllib.parse.urlunsplit(("https", p.netloc, p.path, urllib.parse.urlencode(q), ""))


def parse_feed(t, press, base, only):
    items = re.findall(r"(?s)<item\b.*?</item>", t)
    if not items:
        raise ParseError(f"{press}: 기사를 읽지 못했습니다 (주소나 구조가 바뀌었을 수 있음)")
    out = []
    for x in items:
        g = lambda tag: (re.search(rf"(?s)<{tag}\b[^>]*>(.*?)</{tag}>", x) or [None, ""])[1]
        title, url, at = plain(g("title")), address(g("link"), base), when(plain(g("pubDate") or g("dc:date")))
        if title and url and at and not AUTO.search(title) and (only or (TOPIC.search(title) and not EVENT.search(title))):
            out.append({"url": url, "title": title[:200], "press": press.removesuffix(" 전국"), "at": at, "summary": plain(g("description"))[:300]})
    return out


def feed(press):
    url, only = FEEDS[press]
    return parse_feed(fetch(url), press, url, only)


OFFICE_ROW = re.compile(r'(?s)<a\s+href="[^"]*pressReleaseView\.do\?newsId=(\d+)[^"]*">(.*?)</a>')


def parse_office(t, name):
    """정책브리핑 보도자료 목록에서 집과 관련된 것만"""
    rows = OFFICE_ROW.findall(t)
    if not rows:
        raise ParseError(f"{name}: 보도자료 목록을 읽지 못했습니다")
    out = []
    for i, x in rows:
        # 검색 결과는 찾은 말을 태그로 감싸므로 태그 자리에 빈칸을 넣지 않는다
        title, day = plain(re.sub(r"<[^>]+>", "", (re.search(r"(?s)<strong>(.*?)</strong>", x) or ["", ""])[1])), re.search(r"<span>(20\d\d-\d\d-\d\d)</span>", x)
        if title and day and HOME.search(title) and not EVENT.search(title) and not re.search(r"동정\]|\[인사", title):
            out.append({"url": f"https://www.korea.kr/briefing/pressReleaseView.do?newsId={i}", "title": title[:200], "press": name,
                        "at": day[1] + "T09:00", "summary": ""})        # 목록에는 날짜만 있다
    return out


def office(name, full=False):
    """full 이면(처음이거나 오래 꺼 두었으면) 지난 6개월을 검색어별로 거슬러 읽는다."""
    (code, words), today = OFFICES[name], datetime.now()
    q = {"repCode": code, "startDate": f"{today - timedelta(days=POLICY_DAYS):%Y-%m-%d}", "endDate": f"{today:%Y-%m-%d}"}
    page = lambda **x: fetch("https://www.korea.kr/briefing/pressReleaseList.do?" + urllib.parse.urlencode({**q, **x}))
    out = {a["url"]: a for a in parse_office(page(pageIndex=1), name)}
    for w in words if full else ():
        for p in range(1, 6):
            time.sleep(.4)
            t = page(pageIndex=p, srchWord=w)
            n = len(OFFICE_ROW.findall(t))
            if n:
                out |= {a["url"]: a for a in parse_office(t, name)}
            if n < 20:
                break
    return list(out.values())


def parse_rank(t, press):
    base, start, end, shape = RANKS[press]
    i = t.find(start)
    part = t[i:t.find(end, i)] if i >= 0 else ""
    out = {}
    for m in re.finditer(rf'(?s)<a\s[^>]*?href="({shape})"[^>]*>(.*?)</a>', part):
        title, url = plain(re.sub(r'(?s)<(em|span) class="(?:news_num|number)">.*?</\1>', "", m[2])), address(m[1], base)
        if title and url and url not in out:
            out[url] = title[:200]
    if not out:
        raise ParseError(f"{press}: 많이 본 기사 순위를 읽지 못했습니다")
    # 뉴스가 아닌 글은 빼지만 순위 숫자는 언론사가 매긴 그대로 둔다
    return [{"url": u, "title": x, "press": press, "rank": k} for k, (u, x) in enumerate(out.items(), 1) if not AUTO.search(x)]


def ranking(press):
    return parse_rank(fetch(RANKS[press][0]), press)


def about(url):
    """순위에만 있고 RSS 에는 없던 기사의 작성 시각과 요약"""
    t = fetch(url)
    meta = {m[1]: m[2] for m in re.finditer(r'<meta\s+(?:property|name)="([^"]+)"\s+content="([^"]*)"', t)}
    at = when(meta.get("article:published_time")) or when((re.search(r'"datePublished"\s*:\s*"([^"]+)"', t) or [None, ""])[1])
    return at, plain(meta.get("og:description"))[:300]


# ---------- 지역 ----------

# 이름만으로 알아볼 수 있는 시·군
PLAIN = {
    "경기": "수원 성남 고양 용인 부천 안산 안양 남양주 화성 평택 의정부 파주 광명 김포 군포 양주 오산 포천 의왕 하남 동두천 과천 가평군 양평군 연천군",
    "강원": "춘천 원주 강릉 태백 속초 삼척 홍천군 횡성군 영월군 철원군 화천군 양양군",
    "충북": "청주 충주 제천 옥천군 진천군 괴산군 증평군 단양군",
    "충남": "천안 보령 아산 서산 논산 계룡 당진 금산군 서천군 청양군 홍성군",
    "전북": "전주 군산 익산 정읍 남원 김제 순창군",
    "광주·전남": "목포 여수 순천 나주 광양 담양군 곡성군 구례군 고흥군 화순군 장흥군 해남군 영암군 함평군 완도군 진도군 신안군",
    "경북": "포항 경주 김천 안동 문경 경산 청송군 칠곡군 예천군 울진군 울릉군",
    "경남": "창원 통영 김해 밀양 거제 의령군 함안군 창녕군 산청군 함양군 거창군 합천군",
    "제주": "서귀포",
}
# 다른 뜻으로도 쓰여 '시·군'까지 붙어야 인정하는 이름
STRICT = {
    "경기": "이천시 구리시 안성시 여주시", "강원": "동해시 평창군 정선군 양구군 인제군", "충북": "보은군 영동군 음성군",
    "충남": "공주시 부여군 예산군 태안군", "전북": "완주군 진안군 무주군 장수군 임실군 고창군 부안군",
    "제주": "제주시", "광주·전남": "광산구 보성군 강진군 무안군 영광군 장성군", "경북": "구미시 영주시 영천시 상주시 의성군 영양군 영덕군 청도군 고령군 성주군 봉화군",
    "경남": "진주시 사천시 양산시 남해군 하동군", "대구": "군위군 달성군 수성구 달서구", "부산": "해운대구 부산진구 동래구 사하구 금정구 연제구 수영구 사상구 영도구 기장군",
    "인천": "미추홀구 연수구 남동구 부평구 계양구 검단구 영종구 제물포구 서해구 강화군 옹진군", "대전": "유성구 대덕구", "울산": "울주군",
    "서울": "종로구 용산구 성동구 광진구 동대문구 중랑구 성북구 강북구 도봉구 노원구 은평구 서대문구 마포구 양천구 구로구 금천구 영등포구 동작구 관악구 서초구 강남구 송파구 강동구",
}
# 동네 이름 → (시·도, 시·군·구)
NICK = {
    "서울": {"강남": "강남구", "압구정": "강남구", "대치동": "강남구", "개포": "강남구", "청담": "강남구", "도곡": "강남구", "수서": "강남구",
           "서초": "서초구", "반포": "서초구", "잠원": "서초구", "방배": "서초구", "서리풀": "서초구", "송파": "송파구", "잠실": "송파구", "문정동": "송파구",
           "가락동": "송파구", "둔촌": "강동구", "천호동": "강동구", "여의도": "영등포구", "영등포": "영등포구", "신길": "영등포구", "문래": "영등포구",
           "용산": "용산구", "한남": "용산구", "이촌": "용산구", "성수동": "성동구", "성수전략": "성동구", "왕십리": "성동구", "노량진": "동작구", "흑석": "동작구",
           "마곡": "강서구", "목동": "양천구", "상계": "노원구", "노원": "노원구", "장위": "성북구", "은평": "은평구", "마포": "마포구", "아현": "마포구",
           "종로": "종로구", "세운지구": "종로구", "동대문": "동대문구", "청량리": "동대문구", "이문": "동대문구", "은마": "강남구", "양재": "서초구", "상봉": "중랑구", "면목": "중랑구", "약수역": "중구", "대방동": "동작구", "청파": "용산구", "신림": "관악구", "강북": None},
    "경기": {"분당": "성남시 분당구", "판교": "성남시 분당구", "일산": "고양시", "창릉": "고양시 덕양구", "동탄": "화성시 동탄구", "광교": "수원시", "평촌": "안양시 동안구", "산본": "군포시",
           "운정": "파주시", "왕숙": "남양주시", "별내": "남양주시", "다산신도시": "남양주시", "교산": "하남시", "철산": "광명시", "배곧": "시흥시", "거모": "시흥시",
           "고덕국제": "평택시", "3기 신도시": None, "1기 신도시": None},
    "인천": {"송도국제": "연수구", "송도": "연수구", "청라": "서해구", "검암": "서해구", "루원": "서해구", "검단": "검단구", "영종": "영종구", "부평": "부평구", "계양": "계양구", "구월동": "남동구"},
    "대전": {"유성": "유성구", "둔산": "서구", "도안": "유성구", "대동2": "동구"},
    "부산": {"해운대": "해운대구", "광안": "수영구", "센텀": "해운대구"},
    "전북": {"에코시티": "전주시", "새만금": None},
}
SIDO = {"서울": r"서울(?!경제|신문|대\b|대학|대입구)", "인천": "인천", "부산": "부산", "대구": "대구", "울산": "울산", "대전": r"(?<!수주 )(?<!청약 )(?<!분양 )대전(?!환)",
        "세종": r"세종(?!대로|문화|대학|대\b|텔레콤)", "경기": r"경기도|경기(?= ?(?:남부|북부|지역|권|주택|아파트|집값|전셋값|전세|분양|GH|·인천|지사))|(?<=[·,])경기(?=[·, 도])|GH(?![A-Za-z])",
        "강원": r"강원(?!랜드)", "충북": "충북|충청북도", "충남": "충남|충청남도", "전북": "전북|전라북도", "광주·전남": "광주|전남|전라남도",
        "경북": "경북|경상북도", "경남": r"경남(?!기업|아너스)|경상남도", "제주": "제주"}


def _places():
    out = []
    for s, t in PLAIN.items():
        for w in t.split():
            base = re.sub("군$", "", w)
            out.append((base, s, w if w.endswith("군") else w + "시"))
    out += [(w, s, w) for s, t in STRICT.items() for w in t.split()]
    out += [(w, s, c) for s, d in NICK.items() for w, c in d.items()]
    return sorted(out, key=lambda x: -len(x[0]))


PLACES = {w: (s, c) for w, s, c in reversed(_places())}
PLACES |= {g: (s, f"{c} {g}") for s, cs in table.TREE.items() for c in cs for g in table.GU.get(c, ()) if g not in ("남구", "북구")}
NAMES = re.compile(r"(?<![가-힣A-Za-z])(?!거제\s?\d)(?:" + "|".join(re.escape(w) for w in sorted(PLACES, key=len, reverse=True)) + r"|시흥(?!동))")
METRO = re.compile(r"(서울|인천|부산|대구|울산|대전|광주)(?:광역시|특별시|시)? ?(중구|동구|서구|남구|북구|강서구)(?![가-힣]{2})")


def _find(t):
    t, got = re.sub(r"\((?:서울|세종)=[^)]*\)", " ", t or ""), {}
    add = lambda s, c=None: got.setdefault(s, set()).update({c} if c else ())
    if re.search(r"경기도? ?광주|광주시 (?:오포|초월|곤지암|태전)", t):
        add("경기", "광주시")
        t = re.sub(r"경기도? ?광주시?|광주시 (?=오포|초월|곤지암|태전)", " ", t)
    if re.search(r"부산 ?(?:서구 )?송도", t):
        add("부산", "서구")
        t = re.sub(r"송도", " ", t)
    for m in METRO.finditer(t):
        add("광주·전남" if m[1] == "광주" else m[1], table.modern(m[1], m[2], t[m.end():m.end() + 25]))
    m = re.search(r"(강원|경남|경상남)(?:특별자치)?도? ?고성|고성군", t)          # 고성군은 강원과 경남에 하나씩 있다
    if m and (m[1] or re.search("강원|경남", t)):
        add("강원" if "강원" in (m[1] or t) else "경남", "고성군")
    t = re.sub(r"(?<=부산) ?강서구", "", t)
    if re.search(r"(?<![가-힣])강서구", t):
        add("서울", "강서구")
    for m in NAMES.finditer(t):
        add(*(PLACES.get(m[0]) or ("경기", "시흥시")))
    for s, r in SIDO.items():
        if re.search(rf"(?<![가-힣])(?:{r})", t):
            add(s)
    return {s: table.tidy(c) for s, c in got.items()}


def nearby(sido, text):
    """시·도를 이미 아는 공고 제목·단지명에서 동네 이름으로 시·군·구를 짐작한다('더샵부평' → 부평구)."""
    words = {w: c for w, (s, c) in PLACES.items() if s == sido and c}
    if not words or not text:
        return set()
    text = re.sub(r"\[[^\]]*지역본부\]|\([^)]*기관[^)]*\)", " ", text)
    return table.tidy({words[m[0]] for m in re.finditer("|".join(sorted(map(re.escape, words), key=len, reverse=True)), text)})


@lru_cache(8192)
def regions(title, summary):
    """[(시·도, (시·군·구…))]. 제목에 없으면 요약에서 찾고, 네 곳 이상 나열되면 전국 소식으로 본다."""
    got = _find(title) or _find(summary)
    return tuple((s, tuple(sorted(c))) for s, c in got.items()) if len(got) < 4 else ()


# ---------- 주요 뉴스 ----------

# 집을 구하는 사람에게 영향이 큰 주제와, 많이 읽혀도 중요하다고 보기 어려운 주제
WEIGHTY = re.compile(r"대책|정책|규제|대출|금리|주담대|DSR|LTV|세제|종부세|양도세|취득세|공시가|공급|신도시|청약|특공|특별공급|분양가|전세|월세|"
                     r"집값|아파트값|매매가|전셋값|재건축|재개발|정비사업|공공임대|임대주택|LH|GTX|이전|토허|국토부|국토장관")
LIGHT = re.compile(r"연예인|배우|가수|아이돌|하정우|손예진|현빈|한소희|억만장자|초고가 주택|갤러리 개관|견본주택|기부|포상|표창|새단장|해맞이|"
                   r"후원|봉사|협약|수주|신고가|오피스 매각|빌딩|재테크|고민|상담|Q&A")
TAIL = re.compile(r"(?:에서|으로|까지|부터|에게|보다|은|는|이|가|을|를|의|에|도|로|와|과|만)$")
# 부동산 기사라면 어디에나 나와 화제로 볼 수 없는 말
COMMON = set("서울 경기 인천 수도권 지방 전국 아파트 부동산 주택 주택시장 시장 분양 내년 올해 새해 연말 정부 서울시 국토부 장관 건설 단지 대단지 가구 세대 "
             "집값 전세 월세 청약 재건축 재개발 정비사업 공급 규모 추진 확정 본격 최대 최고 선정 시공사 조합 한다 있다 없다 어디 이유 지역 도시 사업 구역 "
             "신규 공개 개최 우려 전망 상승 하락 임대 임대주택 거래 매매 기준 대상 지원 이상 억원 만원 평균 입주 집주인 이번 우리 사람 직원 직장 "
             "일대 주째 개월 속도 통과 만에 늘어 늘어난 넘었다 넘어 보니 이곳 절반 부문 내달 심의 확대 꺾였다 개관 모집 건설사 건설부문 청년 역세권 만가구 주목 하반기 상반기 "
             "연속 역대 이후 가장 다시 벌써 최근 우선 검토 돌입 시작 예정 계획 발표 결과 문제 논란 이어 서울형 서울시장 한화 친환경 공사장 부담 유지 물량 지원센터 참고 보도참고".split())


def _words(title):
    t = re.sub(r"\[(?:집슐랭|코주부|부동산360|단독|종합|속보)[^\]]*\]", " ", title)
    out = set()
    for w in re.findall(r"[가-힣]+\d*|[A-Za-z]{2,}\d*", t):
        w = TAIL.sub("", w) if len(w) > 2 else w
        if len(w) > 1 and w not in COMMON:
            out.add(w)
    return out


def top(items, now, n=5, days=31, policy=False, skip=(), supply=False):
    """policy 면 POLICY_BOX, supply 면 SUPPLY_BOX 주제의 기사를 주제가 겹치지 않게 먼저 고른다.
    skip(먼저 고른 TOP 5)에 나온 화제는 뺀다.
    최근 한 달에서 여러 언론사가 함께 다룬 화제와 많이 읽힌 기사를 앞에 둔다. 한 화제에서는 한 건만 고른다."""
    at = datetime.fromisoformat(now)
    since = (at - timedelta(days=days)).isoformat(timespec="minutes")
    recent = [(a, _words(a["title"])) for a in items if since <= (a["at"] or "") <= now]
    talk, titles = {}, {}                   # 말 → 그 말을 제목에 쓴 언론사들, 기사들
    for a, x in recent:
        for w in x:
            talk.setdefault(w, set()).add(a["press"])
            titles.setdefault(w, set()).add(a["url"])
    # 한 달 치에는 어디에나 나오는 말이 많아진다. 전체 기사의 4%를 넘는 말과 땅 이름만으로는 화제로 보지 않는다
    many = max(8, len(recent) * .04)
    heat = lambda w: 0 if len(titles[w]) > many or any(w + x in PLACES for x in ("", "시", "군", "구")) or w in table.TREE else min(len(talk[w]) - 1, 6) + .3 * min(len(titles[w]) - 1, 10)
    linked = lambda v, w: bool(v and w) and (v == w or len(titles[v] & titles[w]) > 1)     # 제목에 함께 자주 나오면 같은 화제
    pool = []
    for a, x in recent:
        word = max(x, key=lambda w: (heat(w), len(w), w), default=None)
        presses = talk[word] if word and heat(word) and len(talk[word]) > 1 else {a["press"]}
        read = a.get("best") or a["rank"]
        age = (at - datetime.fromisoformat(a["at"])).total_seconds() / 86400
        score = (heat(word) if len(presses) > 1 else 0) + (max(0, 3 - .3 * (read - 1)) if read else 0) \
            + 2 * bool(WEIGHTY.search(a["title"])) - 5 * bool(LIGHT.search(a["title"])) - age / 15
        if policy:
            found = policy_words(a)
            if not found or not set(topics(a["title"])) & set(POLICY_BOX):
                continue
            score = min(len(found), 3) + (heat(word) if len(presses) > 1 else 0) + (max(0, 2 - .2 * (read - 1)) if read else 0) \
                + 2 * (a["press"] in OFFICES) + 1.5 * rules.about(a["title"]) - age / 15      # 규제·대출 기준 자체를 다룬 소식을 앞세운다
        if supply:
            if not supply_news(a):
                continue
            score += 1.5 * (a["press"] in OFFICES) + 1.5 * bool(re.search(r"\d\S*\s?(?:만|천|,\d{3})\S*\s?(?:가구|호\b|채)|(?<!혁)신도시|공급\s?(?:대책|계획|방안|확대|부족|절벽|물량)|착공|첫 삽|공공택지|그린벨트", a["title"]))
        pool.append((score, a, word if len(presses) > 1 else None, presses, x))
    out, used = [], [(a.get("talk"), _words(a["title"])) for a in skip]
    linked = (lambda f: lambda v, w: v in titles and w in titles and f(v, w))(linked)
    order, seen = sorted(pool, key=lambda t: (-t[0], t[1]["url"])), set()
    box = POLICY_BOX if policy else SUPPLY_BOX if supply else ()
    if box:                                 # 주제마다 가장 앞선 기사를 먼저, 나머지는 그다음
        first = []
        for t in order:
            mine = set(topics(t[1]["title"])) & set(box)
            if not mine & seen:
                first.append(t)
                seen |= mine
        order = first + [t for t in order if t not in first]
    for score, a, word, presses, x in order:
        if any(linked(word, v) or word in y or len(x & y) > 1 for v, y in used):
            continue
        used.append((word, x))
        out.append({**a, "talk": word, "presses": len(presses), **({"topics": [k for k in topics(a["title"]) if k in box]} if box else {})})
        if len(out) == n:
            break
    return out
