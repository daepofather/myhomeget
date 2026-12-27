"""공유용 정적 사이트 만들기: 공개 자료를 모아 site/ 에 쓴다. 개인 정보와 키는 쓰지 않는다.

    python publish.py [--out site] [--no-collect] [--minutes 45]
공공데이터포털 키는 환경변수 BOARD_KEY 로만 받고(없어도 됨) 어떤 파일에도 남기지 않는다."""
import argparse
import gzip
import hashlib
import json
import lzma
import os
import re
import shutil
import signal
import socket
import sqlite3
import threading
import time
import zlib
from datetime import date, datetime
from pathlib import Path

import app
import collector
import commute
import docs
import market
import news
import regions
import results
import rulesup

ROOT = Path(__file__).resolve().parent
MINE = re.compile(r"ODsay|네이버 지도|^뉴스|^LH 임대 신청현황|^성남")          # 개인 직장까지의 이동 계산과 싣지 않는 출처의 상태는 빼 둔다
KEY = os.environ.pop("BOARD_KEY", "").strip()      # 읽자마자 지워 문서를 읽는 별도 프로세스에 넘어가지 않게 한다

# 누구나 보는 사이트이므로 다시 싣거나 자동으로 받아도 되는지 확인되지 않은 것은 모으지 않는다
news.FEEDS.clear()                                 # 언론사 RSS 는 개인 구독용. 정부 보도자료만 싣는다
news.RANKS.clear()
docs.SKIP.add("apply.lh.or.kr")                    # LH 는 첨부파일 자동 수집을 막아 두었다. 원문 링크만 싣는다
results.lh_list = lambda *a: []
_office, _one = news.office, threading.Lock()


def office(name, full=False):
    """지난 발표는 seed 에 있으므로 최신 한 쪽만, 한 부처씩 천천히 읽는다. 연결이 끊기면 한 번만 다시 해 본다."""
    with _one:
        time.sleep(2)
        try:
            return _office(name)
        except OSError:
            time.sleep(10)
            return _office(name)


news.office = office
if KEY:                                            # 홈페이지는 해외 서버에서 열리지 않아 공식 API 로 받는다
    collector.SOURCES["iH 인천"] = lambda: collector.ih_api(KEY)
_load = app.load_config


def _with_key():
    cfg = _load()
    cfg["keys"]["myhome"] = cfg["keys"]["myhome"] or KEY
    return cfg


app.load_config = _with_key


def seed(store):
    """빈 저장소면 함께 올린 공개 자료(seed.db.gz)로 시작한다. 발표는 seed 가 바뀔 때마다 없는 것만 더한다."""
    f = ROOT / "seed.db.gz"
    if not f.exists():
        return
    new, mark, body = not store.q("select 1 from notices limit 1"), app.DATA / "seed-used.txt", f.read_bytes()
    tag = hashlib.sha256(body).hexdigest()
    if not new and mark.exists() and mark.read_text() == tag:
        return
    raw = app.DATA / "seed.db"
    raw.write_bytes(gzip.decompress(body))
    src = sqlite3.connect(f"file:{raw.as_posix()}?mode=ro", uri=True)
    with store.lock, store.db:
        for t in (("notices", "results", "geo", "trades", "market", "docs", "days", "facts") if new else ()) + ("news",):
            rows = src.execute(f"select * from {t}").fetchall()
            if rows:
                store.db.executemany(f"insert or ignore into {t} values({','.join('?' * len(rows[0]))})", rows)
    src.close()
    raw.unlink()
    mark.write_text(tag)


def packs(store):
    """PC 에서 받아 올린 지난 실거래가(trades/*.xz)를 저장소에 없는 달만 넣는다. 한 번 넣은 파일은 다시 읽지 않는다."""
    mark = app.DATA / "packs-used.txt"
    seen = set(mark.read_text().split()) if mark.exists() else set()
    for f in sorted((ROOT / "trades").glob("*.xz")):
        raw = f.read_bytes()
        tag = hashlib.sha256(raw).hexdigest()
        if tag in seen:
            continue
        rows = []
        for line in lzma.decompress(raw).decode().splitlines():
            code, ym, at, n, deals = json.loads(line)
            rows.append((code, ym, at, n, zlib.compress(json.dumps(deals, ensure_ascii=False, separators=(",", ":")).encode(), 6)))
        with store.lock, store.db:
            store.db.executemany("insert or ignore into trades values(?,?,?,?,?)", rows)
        seen.add(tag)
        mark.write_text("\n".join(sorted(seen)))
        print(f"지난 시세 {f.name}: {len(rows)}달", flush=True)


def reach(host):
    for _ in range(2):
        try:
            socket.create_connection((host, 443), timeout=10).close()
            return True
        except OSError:
            time.sleep(2)
    return False


def lacks_old(m, k):
    """10년 치 가운데 아직 한 번도 받지 않은 지난달들. 최근 1년은 m.turn() 이 따로 맞춘다."""
    year = market.months(13)[-1]
    return [t for t in m.lack(k, market.months(120)) if t[1] <= year]


def ten_years(m):
    """10년 치가 없는 지역 하나를 채운다. 할 일이 없거나 하루 한도를 다 썼으면 False. 한 번 받은 지난달은 다시 받지 않는다."""
    order = ("서울", "경기", "인천", "대전", "전북")
    if m.used() >= market.LIMIT - market.SPARE:
        return False
    for k in sorted(market.CODES, key=lambda k: (order.index(k.split("|")[0]) if k.split("|")[0] in order else 9, k)):
        if k not in m.skip and lacks_old(m, k):
            m.now = k
            m.fill(k, market.months(120))
            return True
    return False


def prices(m, end, old=False):
    """최근 거래를 맞춘다. old 면 남는 시간에 지난 10년 치도 채운다."""
    if not m.key():
        return
    if not reach("apis.data.go.kr"):                      # 회차마다 서버가 달라 연결되지 않는 때가 있다. 기다리지 않고 다음 회차에 받는다
        print("시세 쉼: 공공데이터포털에 연결되지 않음", flush=True)
        return
    bad = done = 0
    while bad < 5 and time.monotonic() < end:
        try:
            if not (m.turn() or old and ten_years(m)):
                break
            bad, done = 0, done + 1
        except (market.Apply, market.Quota) as e:
            print("시세 멈춤:", type(e).__name__, flush=True)
            break
        except Exception as e:                            # 한 지역이 안 되면 이번에는 건너뛰고 다음 지역을 받는다. 받은 달은 남는다
            print("시세 건너뜀:", type(e).__name__, str(e)[:60] if isinstance(e, ValueError) else "", flush=True)
            m.skip.add(m.now)
            bad += 1
    print(f"시세 {done}곳 갱신, 10년 치 {sum(not lacks_old(m, k) for k in market.CODES)}곳, 오늘 요청 {m.used()}번", flush=True)


def collect(store, m, minutes):
    """정한 시간 안에서 모은다. 한 갈래가 늦어도 모은 데까지 싣는다."""
    end, w = time.monotonic() + minutes * 60, app.Worker(store)
    # 공고와 발표는 매번(한 시간), 법령 같은 수치 원문은 세 시간에 한 번만 다시 읽는다. run_rules 가 발표도 모은다
    at = rulesup.load(app.RULES).get("at")
    late = not at or (datetime.now() - datetime.fromisoformat(at)).total_seconds() > 2.5 * 3600
    jobs = [threading.Thread(target=f, daemon=True) for f in (w.run, w.run_rules if late else w.run_news, lambda: prices(m, end))]
    for j in jobs:
        j.start()
    for j in jobs:
        j.join(max(1, end - time.monotonic()))


def export(store, m, out):
    m.renew()                                             # "tops": 면적별 순위
    data, now = out / "data", datetime.now().isoformat(timespec="minutes")
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(ROOT / "web", out)
    (data / "m").mkdir(parents=True)

    def put(name, x):
        (data / f"{name}.json").write_text(json.dumps(x, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    items = app.build(store, [])
    if not items:
        raise SystemExit("모은 공고가 없어 사이트를 바꾸지 않습니다")
    for n in items:
        n.update(star=False, mine=None, people=[], files=[f for f in n["files"] if f.get("url")] if n["status"] != "마감" else [])
        n["sites"]["list"] = [{k: s[k] for k in ("name", "lat", "lon", "how")} for s in n["sites"]["list"]]
    put("notices", {"at": now, "notices": items})
    (data / "ics").mkdir()
    for n in items:                                       # 캘린더에 넣을 일정 파일
        if body := app.ics(n):
            (data / "ics" / f"{app.file_id(n['id'])}.ics").write_bytes(body)
    put("news", app.news_view(store))
    put("regions", {"tree": regions.TREE, "gu": regions.GU})
    put("codes", {"list": [{"k": k, "now": new, "old": old} for k, (new, old) in market.CODES.items()],
                  "split": {"names": market.SPLIT, "yeongjong": regions.YEONGJONG.pattern, "geomdan": regions.GEOMDAN.pattern}})
    have, over = {k: (at, json.loads(b)) for k, at, b in store.q("select k,at,body from market")}, {}
    ten, names = 0, {}
    (data / "h").mkdir()
    for i, k in enumerate(market.CODES):
        if k not in have:
            continue
        at, body = have[k]
        span = market.months(12)
        if not lacks_old(m, k):                               # 지난 10년 치를 모두 받은 지역
            span, ten = market.months(120), ten + 1
        rows = list(m.deals(k, span))
        over[k] = market.brief(k, body)
        put(f"m/{i}", {"at": at, "months": len(span), "from": span[-1], **body, "area": market.first(body)[0], "apts": {t["key"]: market.trades_of(t, rows) for v in body["tops"].values() for t in v["list"]}})
        names[k] = [h[0] for h in body["homes"]]
        year = market.months(12)[-1]
        when = {id(d): f"{ym[:4]}-{ym[4:]}-{d[7]:02d}" for ym, d in rows if ym >= year}
        put(f"h/{i}", {key: [[when[id(d)], d[6], d[5], d[8]] for d in v] for key, v in market.by_home([d for ym, d in rows if ym >= year]).items()})
    put("homes", names)
    put("market", {"regions": over, "ten": ten})
    src = [dict(zip(("name", "ok_at", "tried_at", "count", "error"), r)) for r in store.q("select name,ok_at,tried_at,count,error from sources order by name") if not MINE.search(r[0])]
    put("status", {"at": now, "news": now, "sources": src, "rules": {"busy": False, "step": "", "error": "", "at": rulesup.load(app.RULES).get("at")}})
    leak(out)
    print(f"공고 {len(items)}건, 시세 {len(over)}곳(10년 치 {ten}곳), {sum(f.stat().st_size for f in out.rglob('*') if f.is_file()) / 1e6:.1f}MB")


def leak(out):
    """인증키가 화면 파일에 조금이라도 섞였으면 올리지 않는다."""
    text = "".join(f.read_text(encoding="utf-8", errors="replace") for f in out.rglob("*") if f.is_file())      # 그림 파일도 함께 본다
    if any(v in text for v in app.variants(app.load_config()["keys"]["myhome"])):
        shutil.rmtree(out)
        raise SystemExit("인증키가 섞여 사이트를 만들지 않았습니다")


def healthy(path):
    """받아 온 저장소가 깨졌으면 치워 두고 seed 로 다시 시작한다."""
    if not path.exists():
        return
    db = sqlite3.connect(path)
    try:
        ok = db.execute("pragma quick_check").fetchone()[0] == "ok"
    except sqlite3.DatabaseError:
        ok = False
    finally:
        db.close()
    if not ok:
        print("저장소가 깨져 새로 시작합니다", flush=True)
        for f in (path, path.with_name(path.name + "-journal"), path.with_name("seed-used.txt")):
            f.unlink(missing_ok=True)


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--out", default=str(ROOT / "site"))
    a.add_argument("--no-collect", action="store_true")
    a.add_argument("--prices", action="store_true", help="시세만 받고 화면은 만들지 않는다")
    a.add_argument("--minutes", type=float, default=45)
    a = a.parse_args()
    if os.environ.get("GITHUB_ACTIONS"):
        for v in app.variants(KEY):
            print(f"::add-mask::{v}", flush=True)         # 공개되는 실행 기록에서 가린다
    healthy(app.DATA / "board.db")
    store = app.Store(app.DATA / "board.db")

    def stop(*_):                                         # 새 파일이 올라와 멈추라고 하면 쓰던 것을 마치고 바로 끝낸다
        if store.lock.acquire(timeout=5):
            store.db.commit()
        os._exit(1)
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, stop)
    m = market.Market(store, lambda: app.load_config()["keys"]["myhome"])
    seed(store)
    packs(store)
    pause = app.DATA / "geo-pause.txt"                 # 지도 서비스가 거절했으면 쉬는 시간을 지킨다
    if pause.exists():
        commute.paused_until = float(pause.read_text(encoding="utf-8"))
    if a.prices:
        prices(m, time.monotonic() + a.minutes * 60, old=True)
    else:
        if not a.no_collect:
            collect(store, m, a.minutes)
        export(store, m, Path(a.out))
    with store.lock:
        store.db.commit()
        store.db.execute("pragma wal_checkpoint")
    os._exit(0)                      # 늦게 끝나는 수집 갈래를 기다리지 않는다


if __name__ == "__main__":
    main()