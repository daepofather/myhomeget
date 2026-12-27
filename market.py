"""시·군·구별 대장아파트와 10년 실거래가.

자료는 국토교통부 '아파트 매매 실거래가' 공식 API(공공데이터포털)만 쓴다. 최근 1년은 전국을 천천히 채우고,
10년 치는 화면에서 고른 지역만 받는다. 지역 코드는 codes.json(2026년 10월 행정구역)에 있다.
"""
import json
import statistics
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

import regions

YEARS = 10
LIMIT, SPARE = 9500, 3000        # 하루 10,000번까지 쓸 수 있다. 전국 채우기는 눌러 볼 몫(SPARE)을 남긴다
OPS = ["RTMSDataSvcAptTradeDev", "RTMSDataSvcAptTrade"]      # 상세 자료를 먼저 쓰고, 신청하지 않았으면 기본 자료를 쓴다
CODES = {f"{s}|{n}": (new, old) for s, n, new, old in json.loads((Path(__file__).with_name("codes.json")).read_text(encoding="utf-8"))}
# 2026년 7월에 나뉜 인천의 옛 구 코드. 동 이름으로 새 구를 가린다
SPLIT = {"28110": "중구", "28140": "동구", "28260": "서구"}
for _k, _v in {"인천|제물포구": ["28110", "28140"], "인천|영종구": ["28110"], "인천|서해구": ["28260"], "인천|검단구": ["28260"]}.items():
    CODES[_k] = (CODES[_k][0], _v)


CENTER = {f"{r['s']}|{r['n']}": r["at"] for r in json.loads((Path(__file__).parent / "web/map.json").read_text(encoding="utf-8"))["regions"]}


class Apply(Exception):
    """이 키로 실거래가 API를 아직 신청하지 않았다"""


class Quota(Exception):
    """오늘 쓸 수 있는 횟수를 다 썼다"""


def months(n, today=None):
    t = today or date.today()
    k = t.year * 12 + t.month - 1
    return ["%d%02d" % ((k - i) // 12, (k - i) % 12 + 1) for i in range(n)]


def parse(raw):
    """(전체 건수, 거래 목록). 해제된 거래는 뺀다. 거래 = [단지번호, 이름, 동, 지번, 건축연도, 전용면적, 만원, 일, 층, 직거래]"""
    root = ET.fromstring(raw)
    code = root.findtext(".//resultCode") or root.findtext(".//returnReasonCode") or ""
    if code.strip("0"):
        if code in ("20", "30", "31", "32"):
            raise Apply(code)
        if code == "22":
            raise Quota(code)
        raise ValueError(f"실거래가 응답 오류 {code} {root.findtext('.//resultMsg') or root.findtext('.//returnAuthMsg') or ''}"[:120])
    total = root.findtext(".//totalCount")
    if total is None:
        raise ValueError("실거래가 응답에 건수가 없습니다")
    out, seen = [], 0
    for x in root.iter("item"):
        seen += 1
        t = lambda k: (x.findtext(k) or "").strip()
        price, area = t("dealAmount").replace(",", ""), t("excluUseAr")
        if t("cdealType") == "O" or not price or not area:
            continue
        out.append([t("aptSeq"), t("aptNm"), t("umdNm"), t("jibun"), int(t("buildYear") or 0), round(float(area), 2), int(price), int(t("dealDay") or 1), int(t("floor") or 0), int(t("dealingGbn") == "직거래")])
    return int(total), out, seen


GAP = 0.2                        # 요청 사이 간격(초). 몰아서 보내면 서버가 429 로 잠시 거절한다
_turn, _next = threading.Lock(), [0.0]


def pace(more=0):
    with _turn:
        _next[0] = max(_next[0], time.monotonic()) + GAP
        wait = _next[0] - time.monotonic()
        if more:
            _next[0] += more
    time.sleep(max(0, wait))


def download(op, code, ym, key, page):
    q = urllib.parse.urlencode({"serviceKey": urllib.parse.unquote(key), "LAWD_CD": code, "DEAL_YMD": ym, "numOfRows": 1000, "pageNo": page})
    req = urllib.request.Request(f"https://apis.data.go.kr/1613000/{op}/get{op}?{q}", headers={"User-Agent": "Mozilla/5.0"})
    for again in (4, 3, 2, 1, 0):
        pace()
        try:
            with urllib.request.urlopen(req, timeout=25) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            body = e.read()
            if e.code == 429:
                if e.headers.get("X-RateLimit-Remaining") == "0" or not again:
                    raise Quota("429") from None
                pace(3)                 # 하루 한도가 남았으면 모두 잠시 쉬었다가 이어서 받는다
                time.sleep(3)
                continue
            if b"returnReasonCode" in body:
                return body
            if e.code in (401, 403):
                raise Apply(str(e.code)) from None
            if again < 4:
                raise ValueError(f"실거래가 서버 오류 {e.code}") from None       # 주소에 키가 들어 있어 원래 오류는 남기지 않는다
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if again < 4:
                raise ValueError("실거래가 서버에 연결하지 못했습니다") from None
        time.sleep(1.5)


SIZES = {"84": (82, 86), "59": (57, 61), "114": (112, 118)}      # 같은 면적끼리 견주는 전용면적(㎡). 앞의 것이 기본


def ranking(deals, lo, hi):
    """전용면적이 lo 이상 hi 미만인 거래만으로 단지마다 중위가를 내어 높은 5곳. (필요한 거래 수, 목록)"""
    homes = {}
    for d in deals:
        if not d[9] and lo <= d[5] < hi:
            homes.setdefault(d[0] or (d[2], d[3], d[1]), []).append(d)
    most = lambda n: [v for v in homes.values() if len(v) >= n]
    need = next((n for n in (3, 2, 1) if len(most(n)) >= 5), 1)      # 거래 한 건에 순위가 흔들리지 않게, 단지가 모자란 곳만 낮춘다
    top = [{"key": "|".join([v[0][2], v[0][3], v[0][1]]), "name": v[0][1], "dong": v[0][2], "built": v[0][4] or None, "n": len(v),
            "price": round(statistics.median(d[6] for d in v))} for v in most(need)]
    return need, sorted(top, key=lambda t: (-t["price"], -t["n"]))[:5]


def by_home(deals):
    """단지마다 묶은 거래. 번호가 있으면 번호로, 없으면 동·지번·이름으로 묶는다"""
    out = {}
    for d in deals:
        if not d[9]:
            out.setdefault(d[0] or (d[2], d[3], d[1]), []).append(d)
    same = {}                                       # 번호가 둘인 한 단지는 합친다
    for v in out.values():
        same.setdefault("|".join([v[0][2], v[0][3], v[0][1]]), []).extend(v)
    return same


def homes(deals):
    """모든 단지 한 줄씩 [열쇠(동|지번|이름), 준공 연도, 거래 수, {면적: [중위가, 거래 수]}]. 예산에 맞는 단지와 이름 찾기에 쓴다"""
    out = []
    for key, v in by_home(deals).items():
        same = {k: [d[6] for d in v if lo <= d[5] < hi] for k, (lo, hi) in SIZES.items()}
        out.append([key, v[0][4] or None, len(v), {k: [round(statistics.median(x)), len(x)] for k, x in same.items() if x}])
    return sorted(out, key=lambda h: -h[2])


def summary(deals):
    """최근 1년 거래로 지역 값과 면적별 대장아파트를 정한다. 직거래는 시세와 다를 수 있어 뺀다."""
    unit = [d[6] / d[5] for d in deals if not d[9]]
    if not unit:
        return {"n": 0, "p84": None, "mid": {}, "tops": {}, "homes": []}
    tops = {k: dict(zip(("need", "list"), ranking(deals, *v))) for k, v in SIZES.items()}
    same = {k: [d[6] for d in deals if not d[9] and lo <= d[5] < hi] for k, (lo, hi) in SIZES.items()}
    return {"n": len(unit), "p84": round(statistics.median(unit) * 84), "mid": {k: [round(statistics.median(v)), len(v)] for k, v in same.items() if v}, "tops": {k: v for k, v in tops.items() if v["list"]}, "homes": homes(deals)}


def first(body):
    """처음 보여 줄 (면적, 단지). 84㎡ 거래가 없는 곳은 다음 면적"""
    return next(((k, v["list"][0]) for k, v in body["tops"].items()), (None, None))


def brief(k, body):
    """지도와 예산 비교에 쓰는 지역 한 줄. mid = {전용면적: [최근 1년 중위가, 거래 수]}, c = 지역 가운데의 [위도, 경도]"""
    return {"p84": body["p84"], "n": body["n"], "top": (first(body)[1] or {}).get("name"), "mid": body.get("mid", {}), "c": CENTER.get(k)}


def home(h, area):
    """homes() 의 한 줄을 대장아파트 목록과 같은 모양으로"""
    dong, _, name = h[0].split("|", 2)
    return {"key": h[0], "name": name, "dong": dong, "built": h[1], "n": h[2], "price": (h[3].get(area) or [None])[0]}


def trades_of(pick, rows):
    """rows([(달, 거래)])에서 이 단지의 거래만"""
    dong, jibun, name = pick["key"].split("|", 2)
    same = lambda d: d[2] == dong and d[3] == jibun and d[1] == name
    seq = {d[0] for _, d in rows if d[0] and same(d)}         # 단지 이름이 바뀌어도 번호로 잇고, 지역 코드가 바뀌면 지번과 이름으로 잇는다
    mine = [(ym, d) for ym, d in rows if d[0] in seq or same(d)]
    return {**pick, "direct": sum(d[9] for _, d in mine),
            "deals": [[f"{ym[:4]}-{ym[4:]}-{d[7]:02d}", d[6], d[5], d[8]] for ym, d in mine if not d[9]]}


class Market:
    def __init__(self, store, key):
        self.store, self.key = store, key            # key(): 저장된 인증키를 읽는 함수
        store.x("create table if not exists trades(code text, ym text, at text not null, n integer not null, body blob not null, primary key(code,ym))")
        store.x("create table if not exists market(k text primary key, at text not null, body text not null)")
        store.x("create table if not exists calls(day text primary key, n integer not null)")
        self.note, self.now, self.queue, self.bell, self.op = "", "", [], threading.Event(), 0
        self.tick = threading.Lock()
        self.skip = set()                            # 이번에 받지 못해 건너뛸 지역

    # ----- 받기 -----

    def used(self):
        r = self.store.q("select n from calls where day=?", date.today().isoformat())
        return r[0][0] if r else 0

    def get(self, code, ym):
        key, out, page = self.key(), [], 1
        if not key:
            raise Apply("키 없음")
        got = 0
        while True:
            with self.tick:
                if self.used() >= LIMIT:
                    raise Quota("하루 한도")
                self.store.x("insert into calls values(?,1) on conflict(day) do update set n=n+1", date.today().isoformat())
            op = self.op
            try:
                total, rows, seen = parse(download(OPS[op], code, ym, key, page))
            except Apply:
                if op:
                    self.op = 0
                    raise
                self.op = 1
                continue
            out += rows
            got += seen
            if got >= total or not seen:
                break
            page += 1
        self.store.x("insert or replace into trades values(?,?,?,?,?)", code, ym, datetime.now().isoformat(timespec="minutes"), len(out),
                     zlib.compress(json.dumps(out, ensure_ascii=False, separators=(",", ":")).encode(), 6))
        return len(out)

    def have(self, k, span):
        new, old = CODES[k]
        cs = [*new, *old]
        rows = self.store.q(f"select code,ym,at,n from trades where ym>=? and code in ({','.join('?' * len(cs))})", span[-1], *cs)
        return {(c, y): (at, n) for c, y, at, n in rows}

    def lack(self, k, span, have=None):
        """아직 없거나 오래된 (코드, 달). 신고 기한이 30일이고 뒤늦은 해제도 있어 최근 달은 다시 받는다."""
        have, (new, old), out = have if have is not None else self.have(k, span), CODES[k], []
        for i, ym in enumerate(span):
            old_at = (datetime.now() - timedelta(days=3 if i < 3 else 60 if i < 13 else 9999)).isoformat(timespec="minutes")
            want = [(c, ym) for c in new if have.get((c, ym), ("", 0))[0] < old_at]
            if not want and old and not sum(have[(c, ym)][1] for c in new):       # 새 코드로 거래가 없는 달은 옛 코드에서 찾는다
                want = [(c, ym) for c in old if (c, ym) not in have]
            out += want
        return out

    def fill(self, k, span):
        for _ in range(2):              # 두 번째는 옛 코드가 필요한 달
            todo = self.lack(k, span)
            if not todo:
                break
            with ThreadPoolExecutor(6) as p:
                jobs = [p.submit(self.get, *t) for t in todo]
                try:
                    for j in jobs:
                        j.result()
                except Exception:
                    for j in jobs:
                        j.cancel()
                    raise
        self.store.x("insert or replace into market values(?,?,?)", k, datetime.now().isoformat(timespec="minutes"),
                     json.dumps(summary([d for _, d in self.deals(k, months(12))]), ensure_ascii=False))

    # ----- 읽기 -----

    def deals(self, k, span):
        """[(달, 거래)] 최근 달부터"""
        new, old = CODES[k]
        cs, by = [*new, *old], {}
        for c, ym, body in self.store.q(f"select code,ym,body from trades where n>0 and ym>=? and code in ({','.join('?' * len(cs))}) order by ym desc", span[-1], *cs):
            by.setdefault(ym, {})[c] = body
        sido, name = k.split("|")
        for ym in sorted(by, reverse=True):
            now = [c for c in new if c in by[ym]]
            for c in now or by[ym]:
                rows = json.loads(zlib.decompress(by[ym][c]))
                for d in sorted(rows, key=lambda d: -d[7]):
                    if c in SPLIT and regions.modern(sido, SPLIT[c], d[2]) != name:
                        continue
                    yield ym, d

    def renew(self):
        """예전 방식으로 고른 대장아파트를 저장된 거래로 다시 고른다."""
        for k, b in self.store.q("select k,body from market"):
            if not {"tops", "mid", "homes"} <= json.loads(b).keys() and k in CODES:
                self.store.x("update market set body=? where k=?", json.dumps(summary([d for _, d in self.deals(k, months(12))]), ensure_ascii=False), k)

    def overview(self):
        got = {k: json.loads(b) for k, b in self.store.q("select k,body from market")}
        return {"regions": {k: brief(k, v) for k, v in got.items() if k in CODES and "tops" in v},
                "total": len(CODES), "note": self.state(), "now": self.now, "used": self.used()}

    def names(self):
        """이름 찾기용. {지역: [단지 열쇠]}"""
        return {k: [h[0] for h in json.loads(b).get("homes", [])] for k, b in self.store.q("select k,body from market") if k in CODES}

    def state(self):
        return "nokey" if not self.key() else self.note

    def detail(self, k, apt=None, area=None):
        if k not in CODES:
            raise ValueError("없는 지역입니다")
        row = self.store.q("select at,body from market where k=?", k)
        span, body = months(YEARS * 12), json.loads(row[0][1]) if row else {"n": 0, "p84": None, "tops": {}}
        if "tops" not in body:
            body = summary([d for _, d in self.deals(k, months(12))])
        have = self.have(k, span)
        left = len({ym for _, ym in self.lack(k, span, have)})
        if left and k not in self.queue and self.now != k:
            self.queue.append(k)
            self.bell.set()
        area = area if area in body["tops"] else first(body)[0]
        top = body["tops"][area]["list"] if area else []
        pick = next((t for t in top if t["key"] == apt), None) or next((home(h, area) for h in body.get("homes", []) if h[0] == apt), top[0] if top else None)
        out = {"k": k, "at": row[0][0] if row else None, "left": left, "months": len(span), "from": span[-1], **body, "area": area, "note": self.state(), "apt": None}
        if pick:
            out["apt"] = trades_of(pick, list(self.deals(k, span)))
        return out

    # ----- 차례로 채우기 -----

    def turn(self):
        """한 지역만 처리한다. 할 일이 없으면 False"""
        if self.queue:
            self.now = k = self.queue[0]
            try:
                self.fill(k, months(12))
                self.fill(k, months(YEARS * 12))
            finally:
                self.queue.remove(k)
            return True
        if self.used() >= LIMIT - SPARE:
            return False
        span, done = months(12), {k for k, in self.store.q("select k from market")}
        first = lambda k: (k in done, k.split("|")[0] not in ("서울", "경기", "인천"))
        for k in sorted(CODES, key=first):
            if k not in self.skip and self.lack(k, span):
                self.now = k
                self.fill(k, span)
                return True
        return False

    def loop(self):
        self.renew()
        while True:
            wait = 3600
            try:
                if self.turn():
                    wait, self.note = 0.3, ""
            except Apply:
                self.note, wait = "apply", 1800
                self.queue.clear()
            except Quota:
                self.note, wait = "quota", 1800
                self.queue.clear()
            except Exception as e:
                self.note, wait = str(e)[:120] if isinstance(e, ValueError) else "실거래가를 받지 못했습니다", 300
                self.queue.clear()
                traceback.print_exc()
            self.now = ""
            if not self.queue:
                self.bell.wait(wait)
            self.bell.clear()