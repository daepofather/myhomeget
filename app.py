"""내집마련: 이 PC에서만 열리는 웹 서버(127.0.0.1)와 주기적 수집기."""
import gzip
import json
import os
import re
import sqlite3
import sys
import threading
import time
import traceback
import urllib.parse
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from difflib import SequenceMatcher
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import auth
import collector
import commute
import docs
import judge
import market
import news
import regions
import rules
import rulesup
import results

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("BOARD_DATA") or ROOT / "data")
RULES = DATA / "rules.json"
PORT = int(os.environ.get("BOARD_PORT") or 8765)
EVERY_HOURS = 3
NEWS_MINUTES = 30
NEAR = ("서울", "경기", "인천", "전국")  # 상세·이동 거리를 먼저 채울 지역
# 광주와 전남은 통합특별시로 공고가 나와 한 지역으로 보여준다
REGION = {"광주": "광주·전남", "전남": "광주·전남"}
KEEP_DAYS = 45       # 마감일을 모르는 게시판 공고를 '진행 중일 수 있음'으로 보여주는 기간
HISTORY_PAGES = {"청약홈 아파트": 9, "청약홈 무순위·잔여세대": 6, "청약홈 오피스텔·민간임대": 5}

DEFAULT = {
    "people": [
        {"name": "본인", "mode": "car"},
        {"name": "배우자", "mode": "car"},
    ],
    "keys": {"odsay": "", "myhome": "", "naver_id": "", "naver_secret": ""},
}
STEPS = ("신청 예정", "신청함", "서류 제출", "발표 대기", "당첨", "예비 당첨", "탈락")
RESULT_DAYS = 180       # 처음에 거슬러 읽을 LH 신청현황 기간


# ---------- 저장소 ----------

class Store:
    def __init__(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.lock = threading.RLock()
        with self.lock, self.db:
            self.db.execute("""create table if not exists notices(
                id text primary key, body text not null, first_seen text not null, last_seen text not null,
                baseline integer not null, detail text, detail_at text, comp text, comp_at text,
                commute text, star integer not null default 0)""")
            self.db.execute("""create table if not exists sources(
                name text primary key, ok_at text, tried_at text, count integer, error text)""")
            self.db.execute("""create table if not exists docs(
                id text primary key, at text not null, files text not null, read text, version integer)""")
            self.db.execute("""create table if not exists news(
                url text primary key, title text not null, press text not null, at text, summary text not null default '',
                rank integer, best integer, rank_at text, first_seen text not null)""")
            for sql in ("days(id text primary key, at text not null, found text not null, version integer)",       # 공고문에서 읽은 일정
                        "facts(id text primary key, at text not null, found text not null, version integer)",      # 공고문의 소득·자산 기준과 단지 주소표
                        "results(id text primary key, posted text, body text not null, units text)",              # 임대 과거 경쟁률
                        "geo(q text primary key, at text not null, body text)",                                    # 검색어 → 좌표(못 찾으면 null)
                        "trips(k text primary key, at text not null, body text not null)",                         # 좌표·직장·교통수단 → 거리와 시간
                        "fails(id text primary key, at text not null)",                                            # 상세·공고문을 읽지 못한 때
                        "mine(id text primary key, at text not null, step text, who text, memo text)"):             # 내 신청 기록
                self.db.execute("create table if not exists " + sql)

    def q(self, sql, *a):
        with self.lock:
            return self.db.execute(sql, a).fetchall()

    def x(self, sql, *a):
        with self.lock, self.db:
            self.db.execute(sql, a)

    def upsert(self, items, baseline):
        now = datetime.now().isoformat(timespec="seconds")
        with self.lock, self.db:
            for n in items:
                body = json.dumps(n, ensure_ascii=False)
                old = self.db.execute("select body from notices where id=?", (n["id"],)).fetchone()
                if old is None:
                    self.db.execute("insert into notices(id,body,first_seen,last_seen,baseline) values(?,?,?,?,?)",
                                    (n["id"], body, now, now, int(baseline)))
                else:
                    # 내용이 바뀐 공고(정정 등)는 상세를 다시 읽는다
                    if old[0] != body:
                        self.db.execute("update notices set detail_at=null where id=?", (n["id"],))
                        self.db.execute("delete from fails where id in (?,?)", (n["id"], "doc:" + n["id"]))
                    self.db.execute("update notices set body=?, last_seen=? where id=?", (body, now, n["id"]))


# ---------- 설정 ----------

_cfg_lock = threading.Lock()


def load_config():
    f = DATA / "config.json"
    with _cfg_lock:
        cfg = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    keys = {**DEFAULT["keys"], **(cfg.get("keys") or {})}
    keys["myhome"] = keys["myhome"] or os.environ.get("BOARD_KEY", "").strip()      # 공유용 사이트는 키를 파일에 두지 않는다
    return {"people": cfg.get("people") or DEFAULT["people"], "keys": keys}


def naver(cfg):
    k = cfg["keys"]
    return (k["naver_id"], k["naver_secret"]) if k["naver_id"] and k["naver_secret"] else None


def save_config(cfg):
    DATA.mkdir(parents=True, exist_ok=True)
    f = DATA / "config.json"
    with _cfg_lock:
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(f)


PERSON = {"name": str, "sido": str, "city": str, "birth": "date", "married_on": "date", "homeless_since": "date",
          "account_open": "date", "spouse_account_open": "date", "payments": int, "deposit": int, "dependents": int,
          "houses": int, "family": int, "kids": int, "first": bool, "baby": bool, "own_income": int, "income": int, "asset": int, "car": int, "cash": int, "debt": int, "work": "place", "mode": ("car", "transit"), "homeless": bool, "householder": bool, "married": bool, "engaged": bool, "won_5y": bool}


def valid_people(raw):
    if not isinstance(raw, list) or not 1 <= len(raw) <= 4:
        raise ValueError("사람 정보 형식이 올바르지 않습니다")
    out = []
    for r in raw:
        p = {}
        for k, t in PERSON.items():
            v = r.get(k)
            if v in (None, ""):
                continue
            if t == "date":
                date.fromisoformat(v)
            elif t is int:
                v = int(v)
                if not 0 <= v <= 1_000_000:
                    raise ValueError(f"{k} 값이 범위를 벗어났습니다")
            elif t is bool:
                v = bool(v)
            elif isinstance(t, tuple):
                if v not in t:
                    raise ValueError(f"{k} 값이 올바르지 않습니다")
            elif t == "place":
                v = re.sub(r"\s+", " ", str(v)).strip()[:80]
            else:
                v = str(v).strip()[:30]
            p[k] = v
        p.setdefault("name", "이름 없음")
        p.setdefault("mode", "car")
        out.append(p)
    return out


def place_people(new, old, keys):
    """직장 위치가 바뀐 사람만 좌표를 찾는다."""
    was = {p["work"]: p["work_at"] for p in old if p.get("work") and p.get("work_at")}
    for p in new:
        if p.get("work"):
            try:
                p["work_at"] = was.get(p["work"]) or commute.find_place(p["work"], keys)
            except commute.Refused:
                raise ValueError("지도 서비스가 지금 위치 검색을 받지 않아 새 직장 위치를 찾지 못했습니다. 하루쯤 뒤에 다시 저장해 주세요. 다른 정보는 직장 위치를 그대로 두면 저장됩니다.") from None
            if not p["work_at"]:
                raise ValueError(f"{p['name']}의 직장 위치를 찾지 못했습니다. '인천광역시 남동구 …로 12'처럼 도로명 주소나 가까운 역 이름으로 적어 주세요.")
    return new


# ---------- 수집 ----------

SLOW = 15       # 초


def mask(msg, key):
    """오류 글에 섞인 인증키를 가린다. 주소에 넣을 때 바뀐 모양도 함께 가린다."""
    for k in variants(key):
        msg = msg.replace(k, "***")
    return msg


def variants(key):
    plain = urllib.parse.unquote(key or "")
    return sorted({x for x in (key, plain, urllib.parse.quote(plain, safe=""), urllib.parse.quote_plus(plain), urllib.parse.quote(plain)) if x}, key=len, reverse=True)


class Worker:
    def __init__(self, store):
        self.store, self.busy, self.step, self.news_busy = store, threading.Lock(), "", threading.Lock()
        self.rules_busy, self.rules_step, self.rules_error, self.rules_lock = threading.Lock(), "", "", threading.Lock()
        self.naver_off = False

    def run(self):
        if not self.busy.acquire(blocking=False):
            return False
        try:
            self._run()
        finally:
            self.step = ""
            self.busy.release()
        return True

    def _source(self, name, fn, *a, save=None):
        now = datetime.now().isoformat(timespec="seconds")
        first = not self.store.q("select 1 from sources where name=? and ok_at is not null", name)
        try:
            items = fn(*a)
            save(items) if save else self.store.upsert(items, first)
            self.store.x("insert into sources values(?,?,?,?,null) on conflict(name) do update set "
                         "ok_at=excluded.ok_at,tried_at=excluded.tried_at,count=excluded.count,error=null",
                         name, now, now, len(items))
        except Exception as e:
            msg = str(e) if isinstance(e, collector.ParseError) else f"접속 오류: {type(e).__name__} {e}"[:200]
            key = load_config()["keys"]["myhome"]
            msg = mask(msg, key)
            self.store.x("insert into sources values(?,null,?,0,?) on conflict(name) do update set "
                         "tried_at=excluded.tried_at,error=excluded.error", name, now, msg)

    def _run(self):
        self.step, self.naver_off = "목록 확인 중", False
        jobs = []
        for name, fn in collector.SOURCES.items():
            first = not self.store.q("select 1 from sources where name=? and ok_at is not null", name)
            jobs.append((name, fn, HISTORY_PAGES[name]) if first and name in HISTORY_PAGES else (name, fn))
        key = load_config()["keys"]["myhome"]
        if key:
            jobs.append(("마이홈(시·군 도시공사)", collector.myhome, key))
        with ThreadPoolExecutor(6) as p:
            list(p.map(lambda j: self._source(*j), jobs))
        self._details()
        self._docs()
        self._days()
        self._facts()
        self._competition()
        self._results()
        self._commute()            # 지도 서비스에는 천천히 물어 오래 걸리므로 맨 뒤에 한다

    def _todo(self, where):
        rows = self.store.q(f"select id,body,detail from notices where {where}")
        return [(i, json.loads(b), json.loads(d) if d else {}) for i, b, d in rows]

    def _failed(self, what=None):
        """읽지 못한 것을 적어 두거나, 적어 둔 것을 {id: 아직 쉬는 중인지}로 돌려준다. 열리지 않는 사이트에 매번 다시 묻지 않는다."""
        if what:
            return self.store.x("insert or replace into fails values(?,?)", what, datetime.now().isoformat(timespec="seconds"))
        lately = (datetime.now() - timedelta(hours=8)).isoformat(timespec="seconds")
        return {i: at > lately for i, at in self.store.q("select id,at from fails")}

    def _details(self):
        bad = self._failed()
        new = {i for i, in self.store.q("select id from notices where detail_at is null")}
        todo = sorted(((i, n) for i, n, d in self._todo("1") if i in new and (i not in bad or not bad[i] and status(n, d)[0] != "마감")
                       or i not in new and d.get("v") != collector.DETAIL and not bad.get(i) and status(n, d)[0] != "마감"), key=lambda t: t[1]["sido"] not in NEAR)
        known = {i for i, in self.store.q("select id from notices where id like 'lh:%'")}
        done = [0]

        def one(t):
            i, n = t
            try:
                d = collector.detail(n, bool(n.get("twin")) and n["twin"] not in known)
                # 읽는 법만 바뀌어 다시 읽은 공고는 detail_at 을 그대로 두어 첨부를 또 받지 않는다
                self.store.x("update notices set detail=?, detail_at=coalesce(detail_at,?) where id=?", json.dumps(d, ensure_ascii=False),
                             datetime.now().isoformat(timespec="seconds"), i)
            except Exception as e:  # 다음 수집 때 다시 시도한다
                self._failed(i)
                print("상세 실패", i, repr(e)[:150], flush=True)
            done[0] += 1
            self.step = f"상세 읽는 중 {done[0]}/{len(todo)}"
        # 같은 기관 서버에 몰리지 않도록 동시 요청을 4개로 제한
        with ThreadPoolExecutor(4) as p:
            list(p.map(one, todo))

    def _docs(self):
        """마감 전 공고의 첨부 공고문을 받아 두고, 금액·면적이 빈 공고는 파일에서 읽는다."""
        now = datetime.now()
        retry = (now - timedelta(hours=20)).isoformat(timespec="seconds")
        old = (date.today() - timedelta(days=30)).isoformat()
        have = {r[0]: r[1:] for r in self.store.q("select id,at,files,read,version from docs")}
        at = dict(self.store.q("select id,detail_at from notices"))
        star = {r[0] for r in self.store.q("select id from notices where star=1 union select id from mine")}
        todo, bad = [], self._failed()
        for i, n, d in self._todo("detail_at is not null"):
            row = have.get(i)
            st, _, end = status(n, d)
            if st == "마감":
                if row and i not in star and (end or "") < old:
                    docs.clean(DATA, i)
                    self.store.x("delete from docs where id=?", i)
                continue
            files = json.loads(row[1]) if row else []
            fetch = not row or row[0] < at[i] or (row[0] < retry and not any(f.get("saved") for f in files))
            if not bad.get("doc:" + i) and (fetch or (row[3] != docs.VERSION and docs.gap(d.get("units") or []))):
                todo.append((i, n, d, () if fetch else files))
        todo.sort(key=lambda t: t[1]["sido"] not in NEAR)
        done = [0]

        def one(t):
            i, n, d, old = t
            try:
                gap = docs.gap(d.get("units") or [])
                files = docs.collect(n, DATA, gap, old)
                got = docs.read(files, docs.folder(DATA, i)) if gap else None
                self.store.x("insert into docs values(?,?,?,?,?) on conflict(id) do update set at=excluded.at,"
                             "files=excluded.files,read=excluded.read,version=excluded.version",
                             i, datetime.now().isoformat(timespec="seconds"), json.dumps(files, ensure_ascii=False),
                             json.dumps(got, ensure_ascii=False) if got else None, docs.VERSION)
            except Exception as e:  # 다음 수집 때 다시 시도한다
                self._failed("doc:" + i)
                print("공고문 실패", i, repr(e)[:150], flush=True)
            done[0] += 1
            self.step = f"공고문 받는 중 {done[0]}/{len(todo)}"
        with ThreadPoolExecutor(4) as p:
            list(p.map(one, todo))

    def _days(self):
        """접수 기간이나 당첨 발표일이 빈 공고는 받아 둔 공고문에서 찾는다."""
        have = {r[0]: r[1:] for r in self.store.q("select id,at,version from days")}
        papers = {i: (at, json.loads(f)) for i, at, f in self.store.q("select id,at,files from docs")}
        todo = []
        for i, n, d in self._todo("detail_at is not null"):
            lack = not (n.get("result") or d.get("result")) or not (n.get("end") or d.get("end"))
            if (lack or n["source"] == "sh") and i in papers and any(f.get("saved") for f in papers[i][1]) and status(n, d)[0] != "마감" \
                    and (i not in have or have[i][0] < papers[i][0] or have[i][1] != docs.DATES):
                todo.append((i, n, d))

        def one(t):
            i, n, d = t
            found = docs.dates(papers[i][1], docs.folder(DATA, i), n.get("posted"), n.get("end") or d.get("end"))
            self.store.x("insert or replace into days values(?,?,?,?)", i, datetime.now().isoformat(timespec="seconds"),
                         json.dumps(found), docs.DATES)
        self.step = f"공고문 일정 읽는 중 {len(todo)}건" if todo else self.step
        with ThreadPoolExecutor(3) as p:
            list(p.map(one, todo))

    def _facts(self):
        """임대 공고문에서 소득·자산 기준과 단지 주소표를 읽는다."""
        have = {r[0]: r[1:] for r in self.store.q("select id,at,version from facts")}
        papers = {i: (at, json.loads(f)) for i, at, f in self.store.q("select id,at,files from docs")}
        todo = [i for i, n, d in self._todo("detail_at is not null") if n["kind"] in ("공공임대", "민간임대") and i in papers
                and any((f.get("saved") or "").startswith("notice.") for f in papers[i][1]) and status(n, d)[0] != "마감"
                and (i not in have or have[i][0] < papers[i][0] or have[i][1] != docs.FACTS)]
        done = [0]

        def one(i):
            found = docs.facts(papers[i][1], docs.folder(DATA, i))
            if found is not None:                     # 읽다가 멈춘 파일은 다음 수집 때 다시 읽는다
                self.store.x("insert or replace into facts values(?,?,?,?)", i, datetime.now().isoformat(timespec="seconds"),
                             json.dumps(found, ensure_ascii=False), docs.FACTS)
            done[0] += 1
            self.step = f"소득·자산 기준 읽는 중 {done[0]}/{len(todo)}"
        with ThreadPoolExecutor(3) as p:
            list(p.map(one, todo))
        self.store.x("delete from facts where id not in (select id from docs)")

    def _results(self):
        """LH·SH 게시판의 임대 신청현황. 하루에 한 번 새 글만 읽는다."""
        fresh = (datetime.now() - timedelta(hours=20)).isoformat(timespec="seconds")
        for name, fn, first in (("SH 임대 경쟁률", results.sh_list, 3), ("LH 임대 신청현황", results.lh_list, RESULT_DAYS)):
            ok = self.store.q("select ok_at from sources where name=?", name)
            if ok and (ok[0][0] or "") > fresh:
                continue
            self.step = f"{name} 확인 중"
            self._source(name, fn, first if not (ok and ok[0][0]) else 1 if name[0] == "S" else 30, save=self._save_results)
        todo = [json.loads(b) for b, in self.store.q("select body from results where units is null order by posted desc limit 300")]
        done, tmp = [0], DATA / "tmp"
        tmp.mkdir(exist_ok=True)

        def one(item):
            try:
                units = results.read(item, tmp)
                self.store.x("update results set units=? where id=?", json.dumps(units, ensure_ascii=False), item["id"])
            except Exception as e:      # 다음 수집 때 다시 시도한다
                print("임대 경쟁률 실패", item["id"], repr(e)[:120], flush=True)
            done[0] += 1
            self.step = f"임대 과거 경쟁률 읽는 중 {done[0]}/{len(todo)}"
        with ThreadPoolExecutor(3) as p:
            list(p.map(one, todo))
        old = (date.today() - timedelta(days=800)).isoformat()
        self.store.x("delete from results where posted<?", old)

    def _save_results(self, items):
        for i in items:
            if i["type"] and i["sido"]:
                self.store.x("insert into results(id,posted,body) values(?,?,?) on conflict(id) do update set body=excluded.body",
                             i["id"], i["posted"], json.dumps(i, ensure_ascii=False))

    def _competition(self):
        today = date.today().isoformat()
        retry = (datetime.now() - timedelta(hours=20)).isoformat(timespec="seconds")
        old = (date.today() - timedelta(days=30)).isoformat()
        todo = []
        for i, n, _ in self._todo(f"(comp is null or comp='[]') and (comp_at is null or comp_at < '{retry}')"):
            if n.get("comp_url") and n.get("end") and n["end"] < today:
                asked = self.store.q("select comp_at from notices where id=?", i)[0][0]
                if not (asked and n["end"] < old):   # 오래된 빈 결과는 다시 묻지 않는다
                    todo.append((i, n))
        done = [0]

        def one(t):
            i, n = t
            try:
                c = collector.competition(n)
                self.store.x("update notices set comp=?, comp_at=? where id=?", json.dumps(c, ensure_ascii=False),
                             datetime.now().isoformat(timespec="seconds"), i)
            except Exception as e:
                print("경쟁률 실패", i, repr(e)[:150], flush=True)
            done[0] += 1
            self.step = f"경쟁률 읽는 중 {done[0]}/{len(todo)}"
        with ThreadPoolExecutor(3) as p:
            list(p.map(one, todo))

    def _commute(self, search=True):
        """마감 전 공고의 단지마다 좌표를 찾고, 각 사람의 직장까지 거리와 시간을 채운다."""
        todo = [(n, commute.sites(n, d, n["units"])) for n, d in open_notices(self.store)]
        todo.sort(key=lambda t: (len(t[1]) > 5, NEAR.index(t[0]["sido"]) if t[0]["sido"] in NEAR else 9, t[0].get("end") or "9"))
        month = (datetime.now() - timedelta(days=30)).isoformat(timespec="seconds")
        geo = {q: json.loads(b) if b else None for q, b in self.store.q("select q,body from geo where body is not null or at>?", month)}
        ready, asked, left, no = [], 0, set(), None
        nav = naver(load_config())
        for k, (n, places) in enumerate(todo, 1):
            points = []
            for x in places:
                q = commute.spot_key(x, geo)
                if q not in geo and (not search or (no and not nav) or asked >= commute.PER_RUN):
                    left.add(q)
                    continue
                if q not in geo:
                    self.step = f"단지 위치 찾는 중 {k}/{len(todo)}"
                    asked += 1
                    try:
                        try:
                            geo[q] = commute.locate(x["q"], n["sido"], nav, SLOW)
                        except commute.NaverError as e:     # Geocoding 을 켜지 않은 키라면 무료 지도로만 찾는다
                            print("네이버 주소 검색 안 됨", str(e), flush=True)
                            nav = None
                            geo[q] = commute.locate(x["q"], n["sido"], None, SLOW)
                    except commute.Refused as e:    # 거절하는 서비스에 계속 묻지 않는다
                        no = str(e)
                        left.add(q)
                        print("위치 검색 중단", no, flush=True)
                        continue
                    except Exception as e:      # 다음 수집 때 다시 시도한다
                        left.add(q)
                        print("위치 실패", n["id"], repr(e)[:120], flush=True)
                        continue
                    asked -= bool(geo[q] and geo[q]["how"] == "네이버 주소")      # 내 키로 찾은 것은 무료 지도 몫에서 뺀다
                    self.store.x("insert or replace into geo values(?,?,?)", q, datetime.now().isoformat(timespec="seconds"),
                                 json.dumps(geo[q], ensure_ascii=False) if geo[q] else None)
                if geo[q]:
                    points.append(geo[q])
            if points:
                ready.append((n, points))
            if len(ready) >= 12:                # 가까운 지역부터 차례로 화면에 채운다
                self._trips(ready, load_config())
                ready = []
        self._trips(ready, load_config())
        if search:
            again = datetime.fromtimestamp(commute.paused_until).strftime("%m-%d %H:%M")
            self._mark("단지 위치 검색", sum(1 for v in geo.values() if v),
                       f"지도 서비스가 요청을 받지 않아 {again}까지 쉽니다. 남은 단지 {len(left)}곳은 그 뒤에 이어서 찾습니다" if no else
                       f"남은 단지 {len(left)}곳은 다음 수집 때 이어서 찾습니다" if left else None)
            (DATA / "geo-pause.txt").write_text(str(commute.paused_until), encoding="utf-8")

    def _trips(self, ready, cfg):
        if not ready:
            return
        nav, odsay = naver(cfg), cfg["keys"]["odsay"] or None
        have = {k: json.loads(b) for k, b in self.store.q("select k,body from trips")}

        def put(k, t):
            have[k] = t
            self.store.x("insert or replace into trips values(?,?,?)", k, datetime.now().isoformat(timespec="seconds"), json.dumps(t, ensure_ascii=False))
        for p in cfg["people"]:
            to, mode = p.get("work_at"), p.get("mode")
            if not to:
                continue
            key = lambda x: trip_key(x, to, mode)
            points = {key(x): x for _, xs in ready for x in xs}
            if mode == "car":
                lack = [k for k in points if k not in have or (nav and have[k].get("by") != "naver")]
                if nav and lack and not self.naver_off:
                    self.step = f"네이버 지도로 자차 시간 계산 중 {len(lack)}곳"

                    def one(k):
                        if self.naver_off:
                            return
                        try:
                            t = commute.naver_drive(points[k], to, nav)
                            if t:
                                put(k, t)
                        except commute.NaverError as e:
                            self.naver_off = str(e)
                        except Exception as e:
                            print("네이버 실패", repr(e)[:80].replace(nav[1], "***"), flush=True)
                    with ThreadPoolExecutor(3) as pool:
                        list(pool.map(one, lack))
                    self._mark("네이버 지도 자차", len(lack), self.naver_off or None)
                lack = [k for k in points if k not in have]
                if lack:
                    try:
                        for k, t in zip(lack, commute.drive_many([points[k] for k in lack], to)):
                            if t:
                                put(k, t)
                    except Exception as e:
                        print("자차 실패", repr(e)[:120], flush=True)
                continue
            for k, x in points.items():
                if k not in have:
                    put(k, commute.transit_estimate(commute.straight(x, to)))
            if not odsay:
                continue
            for n, xs in ready:                 # 하루 한도가 있어 어림값이 가까운 단지만 실제 경로를 찾는다
                near = sorted({key(x): x for x in xs}.items(), key=lambda t: have[t[0]]["min"])[:3 if n["sido"] in ("서울", "경기", "인천") else 1]
                for k, x in near:
                    if have[k]["est"] and not have[k].get("done"):
                        self.step = "대중교통 경로 찾는 중"
                        try:
                            put(k, commute.transit(x, odsay, to))
                        except commute.Quota:       # 저장해 둔 경로만 쓰고, 나머지는 다음 수집 때 이어서 찾는다
                            break
                        except Exception as e:
                            print("대중교통 실패", repr(e)[:120].replace(odsay, "***"), flush=True)
            self._mark("ODsay 대중교통", len(ready), "오늘 호출 한도가 차서 일부는 추정값입니다. 다음 수집 때 이어서 계산합니다" if commute.blocked(odsay) else None)

    def _mark(self, name, count, error):
        now = datetime.now().isoformat(timespec="seconds")
        self.store.x("insert into sources values(?,?,?,?,?) on conflict(name) do update set ok_at=coalesce(excluded.ok_at,ok_at),"
                     "tried_at=excluded.tried_at,count=excluded.count,error=excluded.error", name, None if error else now, now, count, error)

    def run_trips(self):
        """직장 위치나 교통수단을 바꾼 직후. 수집 중이면 위치를 이미 아는 단지만 먼저 계산한다."""
        alone = self.busy.acquire(blocking=False)
        try:
            self.naver_off = False
            self._commute(search=alone)
        finally:
            if alone:
                self.step = ""
                self.busy.release()

    # ----- 뉴스 -----

    def run_news(self):
        if not self.news_busy.acquire(blocking=False):
            return
        try:
            jobs = [(f"뉴스 {p}", news.feed, p, self._save_news) for p in news.FEEDS]
            self.store.x("delete from sources where name like '보도자료 %'")       # 예전 이름
            lately = (datetime.now() - timedelta(days=1)).isoformat()
            seen = {r[0] for r in self.store.q("select name from sources where ok_at>? and name like '정부 발표 %'", lately)}
            jobs += [(f"정부 발표 {p}", lambda p: news.office(p, f"정부 발표 {p}" not in seen), p, self._save_news) for p in news.OFFICES]
            jobs += [(f"뉴스 순위 {p}", news.ranking, p, lambda items, p=p: self._save_ranks(p, items)) for p in news.RANKS]
            with ThreadPoolExecutor(4) as pool:
                list(pool.map(lambda j: self._source(j[0], j[1], j[2], save=j[3]), jobs))
            self._news_times()
            old = lambda days: (datetime.now() - timedelta(days=days)).isoformat(timespec="minutes")
            gov = ",".join("?" * len(news.OFFICES))
            self.store.x(f"delete from news where coalesce(at,first_seen)<? and rank is null and press not in ({gov})", old(news.KEEP_DAYS), *news.OFFICES)
            self.store.x("delete from news where at<?", old(news.POLICY_DAYS))
        finally:
            self.news_busy.release()

    def _save_news(self, items):
        now = datetime.now().isoformat(timespec="minutes")
        for a in items:
            self.store.x("insert into news(url,title,press,at,summary,first_seen) values(?,?,?,?,?,?) on conflict(url) do update set "
                         "title=excluded.title,at=excluded.at,summary=excluded.summary", a["url"], a["title"], a["press"], a["at"], a["summary"], now)

    def _save_ranks(self, press, items):
        """이번 순위로 통째로 바꾼다. 밀려난 기사는 최고 순위(best)와 마지막으로 순위에 있던 시각만 남는다."""
        now = datetime.now().isoformat(timespec="minutes")
        with self.store.lock:
            self.store.x("update news set rank=null where press=?", press)
            for a in items:
                self.store.x("insert into news(url,title,press,rank,best,rank_at,first_seen) values(?,?,?,?,?,?,?) on conflict(url) do update set "
                             "rank=excluded.rank,best=min(coalesce(news.best,99),excluded.rank),rank_at=excluded.rank_at",
                             a["url"], a["title"], press, a["rank"], a["rank"], now, now)

    def _news_times(self):
        """순위에만 있던 기사는 작성 시각을 기사 화면에서 한 번 읽는다."""
        def one(row):
            try:
                at, summary = news.about(row[0])
                self.store.x("update news set at=?,summary=? where url=?", at or row[1], summary, row[0])
            except Exception as e:  # 다음 수집 때 다시 시도한다
                print("뉴스 시각 실패", row[0], repr(e)[:120], flush=True)
        with ThreadPoolExecutor(3) as p:
            list(p.map(one, self.store.q("select url,first_seen from news where at is null limit 40")))

    # ----- 규제·대출 수치 -----

    def run_rules(self):
        """공식 원문을 다시 읽어 수치를 맞춘다. 새 발표를 놓치지 않게 발표 목록부터 받는다."""
        if not self.rules_busy.acquire(blocking=False):
            return
        try:
            self.rules_step, self.rules_error = "정부 발표 목록 확인 중", ""
            self.run_news()
            gov = ",".join("?" * len(news.OFFICES))
            rel = [r for r in self.store.q(f"select url,title,at from news where press in ({gov}) order by at desc", *news.OFFICES) if rules.about(r[1])]

            def step(s):
                self.rules_step = s
            seen = rulesup.load(RULES)
            new = rulesup.update(seen, rel, step)
            with self.rules_lock:                 # 그사이 화면에서 적용하거나 되돌린 것이 있으면 다음에 맞춘다
                if rulesup.load(RULES) == seen:
                    rulesup.save(RULES, new)
                else:
                    self.rules_error = "확인하는 동안 값을 고치셔서 결과를 저장하지 않았습니다. 다시 눌러 주세요"
        except Exception as e:
            self.rules_error = str(e)[:120] if isinstance(e, rulesup.c.ParseError) else "수치를 확인하지 못했습니다"
            traceback.print_exc()
        finally:
            self.rules_step = ""
            self.rules_busy.release()

    def edit_rules(self, act, key, x):
        with self.rules_lock:
            state = rulesup.load(RULES)
            rulesup.save(RULES, rulesup.undo(state, key, x) if act == "undo" else rulesup.decide(state, key, x, act == "take"))

    def news_loop(self):
        while True:
            try:
                self.run_news()
                if (rulesup.load(RULES).get("at") or "")[:10] < date.today().isoformat():     # 하루 한 번은 저절로 확인한다
                    self.run_rules()
            except Exception:
                traceback.print_exc()
            time.sleep(NEWS_MINUTES * 60)

    def loop(self):
        while True:
            try:
                self.run()
            except Exception:
                traceback.print_exc()
            time.sleep(EVERY_HOURS * 3600)


# ---------- 화면용 가공 ----------

def status(n, d):
    today, own = date.today().isoformat(), d.get("own") or {}          # own: 마이홈 자료보다 앞서는 LH 페이지의 값
    start, end = own.get("start") or n.get("start") or d.get("start"), own.get("end") or n.get("end") or d.get("end")
    st = own.get("state") or n.get("state") or ""
    if re.search("마감|종료|취소", st) or (end and end < today):
        return "마감", start, end
    if start and start > today:
        return "접수 예정", start, end
    if end and (start or "접수중" in st):
        return "접수 중", start, end
    if end:
        return "공고 중", start, end
    if (n.get("result") or d.get("result") or "9") < today:     # 접수일은 몰라도 발표가 지났으면 끝난 공고
        return "마감", start, end
    if n.get("posted") and n["posted"] < (date.today() - timedelta(days=KEEP_DAYS)).isoformat():
        return "마감", start, end
    return "일정 확인", start, end


def norm(t):
    t = re.sub(r"\[?\(?(정정|수정|재)\s?공고\)?\]?|\[정정\]|\(제?\s?20\d\d[^)]*\)", "", t)
    return re.sub(r"[^0-9A-Za-z가-힣ⅠⅡⅢ]", "", t)


def rows_of(schedule):
    """예전 형식의 접수 일정([구분, 해당지역, 기타지역])도 지금 형식으로 맞춘다."""
    out = []
    for r in schedule or []:
        if isinstance(r, dict):
            out.append(r)
        else:
            out.append({"who": r[0], "days": [[k, x, x] for k, x in zip(("해당지역", "기타지역"), r[1:]) if x]})
    return out


def _road(a):
    """'전북특별자치도 정읍시 수성2로 13-12(수성동)' → '정읍시 수성2로13-12'. 두 기관의 주소를 견줄 때 쓴다."""
    m = re.search(r"([가-힣]+[시군구])\s+(?:[가-힣]+[구읍면동]\s+)*([가-힣A-Za-z0-9·]+(?:로|길))\s*(\d+(?:-\d+)?)", a or "")
    return " ".join((m[1], m[2] + m[3])) if m else None


def fill(n, d, other, extra):
    """같은 공고의 마이홈 자료로 비어 있는 칸만 채운다."""
    sums = [u for u in extra.get("units") or [] if u.get("deposit") or u.get("rent")]
    if sums and n["units"] and not any(u.get("price") or u.get("deposit") or u.get("rent") for u in n["units"]):
        for u in n["units"]:                        # LH 페이지에 '공고문 확인'이라고만 적힌 금액. 단지마다 하나뿐이라 대표 금액으로 표시한다
            near = sums if len(sums) == 1 else [x for x in sums if _road(x.get("address")) and _road(x["address"]) == _road(u.get("address"))]
            if len(near) == 1:
                u.update(deposit=near[0].get("deposit"), rent=near[0].get("rent"), about_price=True)
        d["about_price"] = any(u.get("about_price") for u in n["units"])
    for k in ("start", "end", "result"):
        if not (n.get(k) or d.get(k)):
            d[k] = other.get(k)
    if not d.get("address") and not d.get("complexes"):
        d["address"], d["complexes"] = extra.get("address"), extra.get("complexes") or []
    if not d.get("areas"):
        d["areas"] = extra.get("areas") or []
        n["city"] = n["city"] or other["city"]
    if not n["units"] and any(u.get("deposit") or u.get("price") for u in extra.get("units") or []):
        n["units"], d["price_label"] = extra["units"], extra.get("price_label")


def places(n, d, sido):
    """공고가 걸친 시·군·구. 주소 → 목록의 지역 칸 → 제목·단지명 순서로, 앞에서 찾으면 뒤는 보지 않는다."""
    homes = [d.get("address")] + [c if isinstance(c, str) else c.get("address") for c in d.get("complexes") or []]
    units = [u.get("address") for u in n["units"]]
    area = " , ".join([n.get("city") or "", *(d.get("areas") or [])])
    for text in (" , ".join(filter(None, homes)), " , ".join(filter(None, units)), area):
        got = regions.find(sido, text)
        if got:
            return sorted(got)
    # 끝까지 없으면 공고문에서 읽은 사업지 주소로 찾는다. 다른 시·도에 있는 운영기관 주소는 뺀다
    paper = [h[1] for h in d.get("homes") or [] if REGION.get(collector.sido(h[1]), collector.sido(h[1])) in (None, sido)]
    return sorted(news.nearby(sido, " , ".join([n["title"], *filter(None, units)])) or regions.find(sido, " , ".join(paper)))


def load(store):
    """저장된 공고마다 첨부에서 읽은 값과 일정을 더하고 시·군·구를 정한다."""
    papers = {i: (json.loads(f), json.loads(r) if r else {}) for i, f, r in store.q("select id,files,read from docs")}
    days = {i: json.loads(f) for i, f in store.q("select id,found from days")}
    facts = {i: json.loads(f) for i, f in store.q("select id,found from facts")}
    recs = []
    for row in store.q("select id,body,first_seen,baseline,detail,comp,star from notices"):
        i, body, seen, base, det, comp, star = row
        n, d = json.loads(body), json.loads(det) if det else {}
        n["city"] = n.get("city") or collector.city(d.get("address")) or \
            (d["areas"][0] if len(d.get("areas") or []) == 1 else None)
        n["units"], n["flags"] = d.get("units") or [], d.get("flags") or ""
        n["sido"] = n["sido"] or collector.sido(d.get("address"))
        paper, fact = papers.get(n["id"]), facts.get(i) or {}
        n["limits"], d["homes"] = fact.get("limits") or {}, fact.get("homes") or []
        if paper:
            d["files"], d["read_note"] = [{"id": n["id"], "k": k, "name": f["name"], "size": f.get("size"), "url": f.get("url")}
                                          for k, f in enumerate(paper[0]) if f.get("saved")], paper[1].get("note")
            units = docs.apply(n["units"], paper[1])
            if units:
                got = sum(u.get("count") or 0 for u in n["units"])      # 표에는 호수가 없고 기관 페이지에만 있으면 합계라도 남긴다
                if got and not d.get("total") and not any(u.get("count") for u in units):
                    d["total"] = f"이번에 {got:,}세대 모집"
                n["units"], d["units_from"] = units, paper[1].get("from")
        n.update({k: v for k, v in (d.get("own") or {}).items() if v})
        d["schedule"], found = rows_of(d.get("schedule")), days.get(i) or {}
        if found.get("steps") and not d["schedule"]:
            d["schedule"] = [{"who": k, "days": [["", a, b]]} for k, a, b in found["steps"]]
        if found.get("end") and not (n.get("end") or d.get("end")):
            d["start"], d["end"], d["read_days"] = n.get("start") or found["start"], found["end"], True
        if found.get("result") and not (n.get("result") or d.get("result")):
            d["result"], d["read_days"] = found["result"], True
        d["paper"], d["submit"] = d.get("paper") or found.get("paper"), d.get("submit") or found.get("submit")
        d["total"] = d.get("total") or found.get("total")
        if d["paper"] and d["paper"] == (n.get("result") or d.get("result")) and n["source"] == "soco":
            n["result"] = d["result"] = None        # 청년안심주택의 이 날짜는 서류를 낼 사람을 알리는 날이다
        n["region"] = REGION.get(n["sido"], n["sido"])
        n["places"] = places(n, d, n["region"])
        only = {p.split()[0] for p in n["places"]}
        if len(only) == 1 and not (d.get("areas") or [])[1:]:
            n["city"] = only.pop()
        recs.append((n, d, seen, base, comp, star, bool(det)))
    return recs


def open_notices(store):
    return [(r[0], r[1]) for r in load(store) if status(r[0], r[1])[0] != "마감"]


def steps(n):
    """캘린더에 넣을 일정 [(기호, 이름, 날짜)]. 구분마다 접수일이 다르면 구분마다 하나씩 넣는다."""
    out, table = [], n.get("schedule") or []
    if len(table) > 1:
        for k, r in enumerate(table):
            for j, (area, a, b) in enumerate(r["days"]):
                if j and [a, b] == r["days"][j - 1][1:]:
                    continue
                area = "·".join(x[0] for x in r["days"] if x[1:] == [a, b] and x[0]) if len({tuple(x[1:]) for x in r["days"]}) > 1 else ""
                name = r["who"] + (f" {area}" if area else "")
                out.append((f"s{k}{j}", name + (" 접수 시작" if a != b else " 접수"), a))
                if a != b:
                    out.append((f"e{k}{j}", name + " 접수 마감", b))
    else:
        out = [("start", "접수 시작", n.get("start"))] if n.get("start") != n.get("end") else []
        out.append(("end", "접수 마감", n.get("end")))
    submit = n.get("submit") or [None, None]
    return [x for x in [*out, ("paper", "서류 대상 발표", n.get("paper")), ("submit", "서류 제출 마감", submit[1]), ("result", "당첨 발표", n.get("result"))] if x[2]]


def ics(n):
    """공고 하나의 남은 일정을 캘린더 파일(iCalendar)로 만든다. 남은 일정이 없으면 None. 전날과 당일 오전 9시에 알린다."""
    today = date.today().isoformat()
    days = [(k, name, date.fromisoformat(x)) for k, name, x in steps(n) if x >= today]
    if not days:
        return None
    esc = lambda s: re.sub(r"\r?\n", r"\\n", re.sub(r"([\\;,])", r"\\\1", s))
    url = n["url"] if re.fullmatch(r"https?://[\x21-\x7e]+", n.get("url") or "") else ""
    out = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//home notice board//KO", "CALSCALE:GREGORIAN", "METHOD:PUBLISH"]
    for k, name, d in days:
        title = esc(f"[{name}] {n['title']}")
        out += ["BEGIN:VEVENT", f"UID:{file_id(n['id'])}-{k}@home-notice", f"DTSTAMP:{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}",
                f"DTSTART;VALUE=DATE:{d:%Y%m%d}", f"DTEND;VALUE=DATE:{d + timedelta(days=1):%Y%m%d}", "SUMMARY:" + title,
                "DESCRIPTION:" + esc(f"{n['agency']}\n신청 시간과 바뀐 일정은 원문 공고에서 확인하세요.\n{url}"), *(["URL:" + url] if url else []), "TRANSP:TRANSPARENT"]
        for when in ("-PT15H", "PT9H"):
            out += ["BEGIN:VALARM", "ACTION:DISPLAY", "TRIGGER:" + when, "DESCRIPTION:" + title, "END:VALARM"]
        out.append("END:VEVENT")
    lines = []
    for x in [*out, "END:VCALENDAR"]:           # 한 줄은 75바이트까지. 글자 가운데를 자르지 않는다
        part = ""
        for c in x:
            if len((part + c).encode()) > 74:
                lines.append(part)
                part = " "
            part += c
        lines.append(part)
    return ("\r\n".join(lines) + "\r\n").encode()


def file_id(i):
    return re.sub(r"[^A-Za-z0-9._-]", "-", i)


def trip_key(p, to, mode):
    return "%.5f,%.5f>%.5f,%.5f:%s" % (p["lat"], p["lon"], to["lat"], to["lon"], mode)


def build(store, people):
    recs = load(store)
    hist = [{**r[0], "comp": json.loads(r[4])} for r in recs if r[4] and r[4] != "[]"]
    past = [{**json.loads(b), "units": json.loads(u)} for b, u in store.q("select body,units from results where units is not null and units<>'[]'")]
    geo = {q: json.loads(b) if b else None for q, b in store.q("select q,body from geo")}
    trips = {k: json.loads(b) for k, b in store.q("select k,body from trips")}
    mine = {i: {"id": i, "at": at, "step": step, "who": who, "memo": memo} for i, at, step, who, memo in store.q("select id,at,step,who,memo from mine")}

    def located(n, d):
        """{list: [단지마다 좌표와 사람별 이동], lost: 위치를 못 찾은 수, wait: 아직 찾지 않은 수}"""
        out = {"list": [], "lost": 0, "wait": 0}
        for x in commute.sites(n, d, n["units"]):
            q = commute.spot_key(x, geo)
            p = geo.get(q)
            if not p:
                out["lost" if q in geo else "wait"] += 1
                continue
            out["list"].append({"name": x["name"], "lat": p["lat"], "lon": p["lon"], "how": p["how"], "label": p.get("label") or "",
                                "t": [trips.get(trip_key(p, w["work_at"], w["mode"])) if w.get("work_at") else None for w in people]})
        return out

    # 같은 공고(정정 공고, LH와 청약홈 중복)를 하나로 묶는다
    groups, keys = {}, {}
    for r in sorted(recs, key=lambda r: r[0]["source"] == "myhome"):
        n, d = r[0], r[1]
        mg = n["id"].split(":")[1] if n["source"] == "ah1" else d.get("manage_no")
        keys[n["id"]] = k = keys.get(n.get("twin")) or mg or re.sub(r"^(?:GH|SH|iH)\s+", "", n["agency"]) + norm(n["title"])
        groups.setdefault(k, []).append(r)
    for r in recs:                      # 제목까지 바뀐 정정 공고도 앞 공고와 묶어 옛 일정이 따로 남지 않게 한다
        old, k = keys.get(r[0].get("before")), keys[r[0]["id"]]
        if old and old != k and old in groups:
            groups[k] += groups.pop(old)
            keys = {i: k if v == old else v for i, v in keys.items()}

    lh = [r[0] for r in recs if r[0]["source"] == "lh"]
    for n in lh:                        # LH 가 '정정공고중'으로 표시한 앞 공고는 제목이 조금 달라도 새 공고와 묶는다
        if n.get("state") != "정정공고중":
            continue
        same = [(SequenceMatcher(None, norm(n["title"]), norm(m["title"])).ratio(), m["id"]) for m in lh
                if m.get("state") != "정정공고중" and "정정" in m["title"] and m["sido"] == n["sido"] and (m["posted"] or "") >= (n["posted"] or "")]
        best = max(same, default=(0, None))
        old, k = keys[n["id"]], keys.get(best[1])
        if best[0] >= .8 and k != old:
            groups[k] += groups.pop(old)
            keys = {i: k if v == old else v for i, v in keys.items()}

    out, fresh = [], (datetime.now() - timedelta(days=3)).isoformat()
    for g in groups.values():
        g.sort(key=lambda r: (r[0]["source"] == "ah1", r[0]["source"] != "myhome", r[0].get("posted") or "", r[0]["id"]), reverse=True)
        n, d, seen, base, _, _, have = g[0]
        for r in g[1:]:
            if r[0]["source"] == "myhome":
                fill(n, d, r[0], r[1])
                n["places"] = n["places"] or r[0]["places"]
        # LH 공공분양은 청약홈에 순위별 날짜만 나와 특별공급이 빠진다. 접수를 받는 LH 의 일정을 앞세운다
        table = next((r[1]["schedule"] for r in g if r[0]["source"] == "lh" and r[1].get("schedule")), None) or d.get("schedule") or []
        n["schedule"], submit = table, next((r[1]["submit"] for r in g if r[1].get("submit")), None)
        d["paper"] = d.get("paper") or next((r[1]["paper"] for r in g if r[1].get("paper")), None)
        st, start, end = status(n, d)
        ch = judge.chance(n, hist) if st != "마감" else None
        if st != "마감" and not ch and n["kind"] == "공공임대":
            ch = judge.chance_rent(n, past, results.kind(f"{n.get('sub') or ''} {n['title']}"))
        spot = located(n, d) if st != "마감" else {"list": [], "lost": 0, "wait": 0}
        if not n["places"] and spot["list"]:        # 단지 이름만 적힌 공고는 찾은 위치에서 구를 알아낸다
            n["places"] = sorted({p for x in spot["list"] for p in regions.find(n["region"], x["label"].replace(",", " ,"))})
        for x in spot["list"]:
            x.pop("label")
        note = max((mine[r[0]["id"]] for r in g if r[0]["id"] in mine), key=lambda m: m["at"], default=None)
        ppl = []
        n["limits"] = next((r[0]["limits"] for r in g if r[0].get("limits")), {})
        for p in people if st != "마감" else []:
            r = judge.rank(p, n, next((x for x in people if x is not p), None))
            ppl.append({"name": p["name"], **r, "outlook": judge.outlook(r, ch), "when": judge.when(p, n, r), "special": judge.special(p, n, r)})
        own = next((h["comp"] for h in hist if h["id"] == n["id"]), None)
        out.append({
            "id": n["id"], "ids": [r[0]["id"] for r in g], "title": n["title"], "agency": n["agency"], "kind": n["kind"], "sub": n.get("sub"),
            "sido": REGION.get(n["sido"], n["sido"]) or "전국", "city": n["city"], "places": n["places"], "areas": d.get("areas") or [],
            "address": d.get("address"), "complexes": d.get("complexes") or [], "posted": n.get("posted"),
            "start": start, "end": end, "result": n.get("result") or d.get("result"), "status": st,
            "schedule": table, "submit": submit, "apart": bool(d.get("apart")), "about_price": bool(d.get("about_price")), "units": n["units"], "price_label": d.get("price_label"),
            "units_from": d.get("units_from"), "read_note": d.get("read_note"),
            "files": [f for r in g for f in r[1].get("files") or []],
            "terms": d.get("terms"), "ranks": d.get("ranks") or [], "flags": n["flags"], "move_in": d.get("move_in"),
            "total": d.get("total"), "builder": n.get("builder"), "url": n.get("url"),
            "also": [{"agency": r[0]["agency"], "title": r[0]["title"], "url": r[0].get("url")} for r in g[1:]
                     if r[0].get("url") != n.get("url")],
            "sites": spot, "people": ppl, "chance": ch, "comp": own, "mine": note, "paper": d.get("paper"), "read_days": bool(d.get("read_days")),
            "star": any(r[5] for r in g), "new": not base and seen > fresh, "first": None if base else seen, "detail_ready": have,
            "source": n["source"], "home": n["sido"], "limits": n["limits"],      # 순위를 브라우저에서 계산하는 공유용 사이트가 쓴다
        })
    return out


def build_news(store):
    """최근 한 달 기사와, 정부 발표는 최근 6개월"""
    since, gov = (datetime.now() - timedelta(days=news.KEEP_DAYS)).isoformat(timespec="minutes"), ",".join("?" * len(news.OFFICES))
    out, seen = [], set()
    for u, t, p, at, summary, rank, best, rank_at in store.q(
            "select url,title,press,at,summary,rank,best,rank_at from news where at>=? or rank is not null "
            f"or press in ({gov}) order by rank is null, at desc", since, *news.OFFICES):
        same = norm(t) if len(norm(t)) > 14 else (p, norm(t))      # 주소만 바꿔 다시 냈거나 계열사가 함께 실은 기사는 한 번만
        if same in seen:
            continue
        seen.add(same)
        out.append({"url": u, "title": t, "press": p, "at": at, "rank": rank, "best": best, "rank_at": rank_at,
                    "regions": news.regions(t, summary)})
    return out


def news_view(store):
    items, now = build_news(store), datetime.now().isoformat(timespec="minutes")
    first, month = news.top(items, now), (datetime.now() - timedelta(days=news.KEEP_DAYS)).isoformat()
    second = news.top(items, now, policy=True, skip=first)
    return {"news": [a for a in items if a["press"] not in news.OFFICES or a["at"] >= month], "top": first,
            "policy": second, "supply": news.top(items, now, supply=True, skip=first + second),
            "policies": [{**a, "topics": news.topics(a["title"]), "day": news.when_is(a["title"], a["at"])} for a in items if news.policy_words(a)],
            "topics": [*news.TOPICS, "그 밖"], "offices": list(news.OFFICES), "now": now, "days": news.KEEP_DAYS,
            "rules": {**rules.view(rulesup.load(RULES)), "related": [a["url"] for a in items if a["press"] in news.OFFICES and rules.about(a["title"])]}}


# ---------- 웹 서버 ----------

def shared():
    """다른 기기에서 열 주소. data/share.txt 가 없으면 바깥에서는 아예 열리지 않는다."""
    try:
        name = (DATA / "share.txt").read_text(encoding="utf-8-sig").strip().lower().removeprefix("https://").rstrip("/")
    except OSError:
        return ""
    return name if re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", name) else ""


class Handler(BaseHTTPRequestHandler):
    server_version = "Board"
    store = worker = gate = market = None
    COOKIE = f"board{PORT}"
    HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
    timeout = 30        # 연결만 잡고 있는 접속은 끊는다

    def log_message(self, *a):
        pass

    def reply(self, code, body, ctype="application/json; charset=utf-8", cookie=None, name=None):
        raw = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        if self.outside() and not name and len(raw) > 2000 and "gzip" in (self.headers.get("Accept-Encoding") or ""):
            raw = gzip.compress(raw, 5)     # 휴대폰에서 데이터를 덜 쓰게
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        if cookie is not None:
            self.send_header("Set-Cookie", f"{self.COOKIE}={cookie}; Path=/; HttpOnly; SameSite=Strict"
                             + ("; Secure" if self.outside() else "")
                             + ("" if cookie else "; Max-Age=0"))
        if name:
            self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + urllib.parse.quote(name, safe=""))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Robots-Tag", "noindex, nofollow")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
                         "img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(raw)

    def outside(self):
        """바깥 연결 프로그램을 거쳐 왔으면 온 곳의 주소, 이 PC에서 열었으면 빈 값"""
        via = self.headers.get("Cf-Connecting-Ip") or (self.headers.get("X-Forwarded-For") or "").split(",")[-1].strip()
        return via[:60] or ("?" if self.headers.get("Host") not in self.HOSTS else "")

    def allowed(self):
        """다른 웹사이트가 이 PC의 서버(개인정보 포함)에 접근하지 못하게 막는다. 바깥에서는 data/share.txt 에 적힌 주소로만 열린다."""
        origin, host = self.headers.get("Origin"), self.headers.get("Host")
        if self.outside():
            name = shared()
            return bool(name) and host == name and origin in (None, "https://" + name)
        return host in self.HOSTS and (not origin or origin in {"http://" + h for h in self.HOSTS})

    def token(self):
        try:
            c = SimpleCookie(self.headers.get("Cookie") or "").get(self.COOKIE)
        except CookieError:
            return ""
        return c.value if c else ""

    def do_GET(self):
        if not self.allowed():
            return self.reply(403, {"error": "forbidden"})
        path = self.path.split("?")[0]
        files = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
                 "/style.css": ("style.css", "text/css"), "/market.js": ("market.js", "text/javascript"), "/icon.png": ("icon.png", "image/png")}
        if path in files:
            name, ct = files[path]
            return self.reply(200, (ROOT / "web" / name).read_bytes(), ct + ("; charset=utf-8" if ct.startswith("text") else ""))
        if path == "/api/auth":
            return self.reply(200, {"ready": self.gate.ready(), "open": self.gate.valid(self.token())})
        if not self.gate.valid(self.token()):
            return self.reply(401, {"error": "잠겨 있습니다"})
        if path == "/api/notices":
            cfg = load_config()
            return self.reply(200, {"notices": build(self.store, cfg["people"]), "today": date.today().isoformat(),
                                    "to": [{"who": p["name"], "mode": p["mode"], "name": p.get("work"), **{k: (p.get("work_at") or {}).get(k) for k in ("lat", "lon")}}
                                           for p in cfg["people"]],
                                    "steps": STEPS, "naver": bool(naver(cfg))})
        if path == "/api/news":
            return self.reply(200, news_view(self.store))
        if path == "/api/map":
            return self.reply(200, (ROOT / "web" / "map.json").read_bytes())
        if path == "/api/homes":
            return self.reply(200, self.market.names())
        if path == "/api/market":
            q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).items()}
            try:
                return self.reply(200, self.market.detail(q["k"], q.get("apt"), q.get("area")) if q.get("k") else self.market.overview())
            except ValueError as e:
                return self.reply(400, {"error": str(e)})
        if path == "/api/regions":
            return self.reply(200, {"tree": regions.TREE, "gu": regions.GU})
        if path == "/api/status":
            src = [dict(zip(("name", "ok_at", "tried_at", "count", "error"), r))
                   for r in self.store.q("select name,ok_at,tried_at,count,error from sources order by name")]
            return self.reply(200, {"today": date.today().isoformat(), "rules": {"busy": self.worker.rules_busy.locked(), "step": self.worker.rules_step, "error": self.worker.rules_error,
                                              "at": rulesup.load(RULES).get("at")}, "busy": self.worker.busy.locked(), "step": self.worker.step, "sources": src,
                                    "news": self.store.q("select max(ok_at) from sources where name like '뉴스%' or name like '정부 발표%'")[0][0]
                                    if not self.worker.news_busy.locked() else None})
        if path == "/api/config":
            cfg = load_config()
            return self.reply(200, {"people": cfg["people"], "keys": {k: bool(v) for k, v in cfg["keys"].items()}})
        if path == "/api/ics":
            want = (urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("id") or [""])[0]
            body = next((ics(n) for n in build(self.store, []) if n["id"] == want), None)
            return self.reply(200, body, "text/calendar; charset=utf-8") if body else self.reply(404, {"error": "남은 일정이 없습니다"})
        if path == "/api/file":
            return self.send_file(urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query))
        self.reply(404, {"error": "not found"})

    def send_file(self, q):
        """우리가 받아 둔 첨부파일만 내보낸다. 경로는 받지 않고 기록에 있는 파일 번호로만 찾는다."""
        nid, k = (q.get("id") or [""])[0], (q.get("k") or [""])[0]
        row = self.store.q("select d.files,n.body from docs d join notices n on n.id=d.id where d.id=?", nid)
        files = json.loads(row[0][0]) if row else []
        f = files[int(k)] if re.fullmatch(r"\d{1,2}", k) and int(k) < len(files) else {}
        path = docs.folder(DATA, nid) / f["saved"] if f.get("saved") else None
        if not path or not path.is_file():
            return self.reply(404, {"error": "받아 둔 파일이 없습니다"})
        name = f["name"]
        if name.startswith("입주자모집공고문."):
            name = json.loads(row[0][1])["title"] + " " + name
        name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", name)[-120:]
        self.reply(200, path.read_bytes(), "application/octet-stream", name=name)

    def clear(self, sql, j):
        """정정 공고처럼 하나로 묶어 보여 주는 공고는 묶음 전체에서 지운다."""
        for i in list(j.get("ids") or [])[:30]:
            self.store.x(sql, str(i))

    def do_POST(self):
        if not self.allowed() or "application/json" not in (self.headers.get("Content-Type") or ""):
            return self.reply(403, {"error": "forbidden"})
        try:
            size = int(self.headers.get("Content-Length") or 0)
            if size > 100_000:
                raise ValueError("요청이 너무 큽니다")
            j = json.loads(self.rfile.read(size) or b"{}")
            if self.path == "/api/setup" and self.outside():
                raise auth.Denied("비밀번호는 이 PC에서 먼저 정해 주세요")
            if self.path == "/api/setup":
                return self.reply(200, {"ok": True}, cookie=self.gate.setup(j["password"]))
            if self.path == "/api/login":
                return self.reply(200, {"ok": True}, cookie=self.gate.login(j["password"], self.outside()))
            if not self.gate.valid(self.token()):
                return self.reply(401, {"error": "잠겨 있습니다"})
            if self.path == "/api/logout":
                self.gate.logout(self.token())
                return self.reply(200, {"ok": True}, cookie="")
            if self.path == "/api/password":
                return self.reply(200, {"ok": True}, cookie=self.gate.change(j["old"], j["password"], self.outside()))
            if self.path == "/api/refresh":
                threading.Thread(target=self.worker.run, daemon=True).start()
                threading.Thread(target=self.worker.run_news, daemon=True).start()
                self.market.bell.set()
            elif self.path == "/api/rules":
                if j.get("act") in ("undo", "take", "drop"):
                    self.worker.edit_rules(j["act"], str(j.get("key") or ""), str(j.get("x") or ""))
                else:
                    threading.Thread(target=self.worker.run_rules, daemon=True).start()
            elif self.path == "/api/market":
                self.market.bell.set()              # 신청을 마쳤으면 바로 다시 받아 본다
            elif self.path == "/api/star":
                self.store.x("update notices set star=? where id=?", int(bool(j["on"])), str(j["id"]))
                if not j["on"]:
                    self.clear("update notices set star=0 where id=?", j)
            elif self.path == "/api/mine":
                step, who, memo = (str(j.get(k) or "").strip() for k in ("step", "who", "memo"))
                if (step and step not in STEPS) or not self.store.q("select 1 from notices where id=?", str(j["id"])):
                    raise ValueError("기록을 저장하지 못했습니다")
                if step or memo:
                    self.store.x("insert or replace into mine values(?,?,?,?,?)", str(j["id"]), datetime.now().isoformat(timespec="seconds"),
                                 step, who[:30], memo[:1000])
                else:
                    self.store.x("delete from mine where id=?", str(j["id"]))
                    self.clear("delete from mine where id=?", j)
            elif self.path == "/api/config":
                cfg = load_config()
                before = [(p.get("work_at"), p.get("mode")) for p in cfg["people"]], naver(cfg), cfg["keys"]["odsay"]
                for k in cfg["keys"]:
                    if (j.get("keys") or {}).get(k) is not None:
                        cfg["keys"][k] = str(j["keys"][k]).strip()[:300]
                if "people" in j:
                    cfg["people"] = place_people(valid_people(j["people"]), cfg["people"], naver(cfg))
                save_config(cfg)
                if before != ([(p.get("work_at"), p.get("mode")) for p in cfg["people"]], naver(cfg), cfg["keys"]["odsay"]):
                    threading.Thread(target=self.worker.run_trips, daemon=True).start()
                    return self.reply(200, {"ok": True, "trips": True})
            else:
                return self.reply(404, {"error": "not found"})
            self.reply(200, {"ok": True})
        except auth.Denied as e:
            self.reply(403, {"error": str(e)})
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            self.reply(400, {"error": str(e) or "입력값을 확인해 주세요"})


def main():
    if sys.stdout:
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except AttributeError:
            pass
    url = f"http://127.0.0.1:{PORT}/"
    quiet = "--quiet" in sys.argv
    ThreadingHTTPServer.allow_reuse_address = False  # Windows 에서 두 번 실행되는 것을 막는다
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:
        print("이미 실행 중입니다:", url)
        if not quiet:
            webbrowser.open(url)
        return
    Handler.store = Store(DATA / "board.db")
    Handler.worker = Worker(Handler.store)
    Handler.market = market.Market(Handler.store, lambda: load_config()["keys"]["myhome"])
    commute.use_cache(DATA / "routes.json")
    pause = DATA / "geo-pause.txt"
    if pause.exists():
        commute.paused_until = float(pause.read_text(encoding="utf-8"))
    if (DATA / "places.json").exists():
        commute.KNOWN.update(json.loads((DATA / "places.json").read_text(encoding="utf-8")))
    Handler.gate = auth.Auth(DATA / "auth.json")
    threading.Thread(target=Handler.worker.loop, daemon=True).start()
    threading.Thread(target=Handler.worker.news_loop, daemon=True).start()
    threading.Thread(target=Handler.market.loop, daemon=True).start()
    print(f"내집마련 실행 중: {url}\n이 창을 닫으면 종료됩니다.", flush=True)
    if not quiet:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
