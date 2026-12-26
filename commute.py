"""공고 위치 → 각 사람의 직장까지 이동 거리·시간.

- 위치 변환: OpenStreetMap Nominatim (1.5초에 한 번, 수집마다 일부만, 거절되면 하루 쉼. 결과는 저장해 재사용)
- 자차: 네이버 클라우드 Maps 키가 있으면 네이버 지도 경로(실시간 교통 반영), 없으면 OSRM 도로 경로
- 대중교통: 네이버는 경로 API 를 제공하지 않는다. ODsay 키가 있으면 실제 경로, 없으면 직선거리로 추정한다.
외부로 보내는 값은 공고에 공개된 주소와 직장 위치(주소·좌표)뿐이고, 이름 등 다른 정보는 보내지 않는다.
"""
import json
import math
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

FULL = {"서울": "서울특별시", "경기": "경기도", "인천": "인천광역시", "대전": "대전광역시", "전북": "전북특별자치도",
        "세종": "세종특별자치시", "충남": "충청남도", "충북": "충청북도", "경북": "경상북도", "경남": "경상남도",
        "광주": "전남광주통합특별시", "전남": "전남광주통합특별시", "부산": "부산광역시", "대구": "대구광역시", "울산": "울산광역시", "강원": "강원특별자치도", "제주": "제주특별자치도"}

_lock = threading.Lock()
_last = 0.0
PER_RUN = 20            # 무료 공용 서비스라 수집 한 번에 이만큼만 새로 찾는다
PAUSE = 24 * 3600       # 거절당하면 이만큼 쉰다
paused_until = 0.0


class Refused(Exception):
    """위치 검색 서비스가 거절했거나, 거절당한 뒤 쉬는 중"""



def _get(url, head=None):
    req = urllib.request.Request(url, headers={"User-Agent": "HousingNoticeBoard/1.0 (personal use)", **(head or {})})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))


def _nominatim(q, gap=1.5):
    global _last, paused_until
    with _lock:
        if paused_until > time.time():
            raise Refused("쉬는 중")
        time.sleep(max(0, gap - (time.time() - _last)))
        try:
            return _get("https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode(
                {"q": q, "format": "jsonv2", "limit": 1, "countrycodes": "kr", "accept-language": "ko"}))
        except urllib.error.HTTPError as e:
            paused_until = time.time() + PAUSE
            raise Refused(f"HTTP {e.code}") from None
        except (urllib.error.URLError, TimeoutError):       # 접속 자체가 안 되면 한 시간 뒤에
            paused_until = time.time() + 3600
            raise Refused("접속 안 됨") from None
        finally:
            _last = time.time()


def queries(n, d):
    """[(검색어, 정확도 설명)] 을 자세한 것부터."""
    out = []
    addr = d.get("address")
    if addr:
        a = re.sub(r"\(.*?\)|\(.*$", " ", addr)
        a = re.split(r",|일원|일대|번지|외\s?\d*필지", a)[0]
        a = re.sub(r"\s+", " ", a).strip()
        m = re.match(r"(.*?[가-힣\d]+(?:로|길))\s*\d", a)
        if m:
            out.append((m[1], "도로명 기준"))
        m = re.match(r"(.*?\s[가-힣]+\d?(?:동|읍|면|리)(?:\d가)?)(?=\s|$)", a) or re.match(r"(.*?\s[가-힣]+\d?동\d가)", a)
        if m:
            out.append((m[1], "동 기준"))
            out.append((re.sub(r"\d가$", "", m[1]), "동 기준"))
        m = re.match(r"(\S+\s\S+[시군구](?:\s\S+구)?)(?=\s|$)", a)
        if m:
            out.append((m[1], "시·군·구 중심"))
    m = re.search(r"([가-힣A-Za-z0-9]{2,12}역)(?=\s|\(|$)", n["title"])
    if m and not addr and n.get("sido"):
        out.append((m[1] + " " + FULL.get(n["sido"], n["sido"]), "역 기준"))
    places = [n["city"]] if n.get("city") else d.get("areas") or []
    if not out and len(places) == 1 and n.get("sido") in FULL:
        out.append((FULL[n["sido"]] + " " + places[0], "시·군·구 중심"))
    return list(dict.fromkeys(out))


def home_names(h):
    """주소표에 적힐 법한 이름들(띄어쓰기 없이): '신정3지구 - 신 정이펜하우스 1~4단지' → ['신정이펜하우스1단지', '신정이펜하우스']"""
    t = re.sub(r"\([^)]*\)|_?\s*서울리츠\s?\d*호?|\*", " ", h)
    part = re.split(r"\s-\s|(?<=지구)-\s?", t)
    out = []
    for x in [part[-1], *part[:-1], t]:
        x = re.sub(r"\s", "", x.split(",")[0]).strip("-_")
        m = re.fullmatch(r"(.*?\D)제?(\d{1,2})(?:~\d+)?(?:단지)?", x)
        out += [f"{m[1]}{m[2]}단지", f"{m[1]}{m[2]}", m[1]] if m else [x]
    return [x for x in dict.fromkeys(out) if len(x) > 2 and not x.endswith("지구")]


def paper_home(h, table):
    """공고문 주소표에서 이 단지의 도로명 주소. 이름 바로 뒤에 적힌 주소만 쓴다."""
    for name in home_names(h):
        got = {a for before, a in table if before.endswith(name)}
        if len(got) == 1:
            return got.pop()
    return None


def sites(n, d, units=()):
    """공고의 단지마다 {name, q: [(검색어, 정확도)…]}. 여러 곳에 흩어진 공고는 여러 개가 나온다."""
    homes = [c if isinstance(c, str) else c.get("address") for c in d.get("complexes") or []]
    homes = homes or [u.get("address") for u in units] or []
    homes = list(dict.fromkeys(re.sub(r"\s+", " ", h).strip() for h in homes if h))
    if len(homes) < 2 and d.get("address"):
        homes = [d["address"]]
    out, full = [], FULL.get(n.get("sido"), "")
    for h in homes:
        q = [x for x in queries(n, {"address": h}) if x[1] != "역 기준"] if re.match(r"[가-힣]+(?:시|도)\s", h) else []
        road, old = paper_home(h, d["homes"]) if not q and full and d.get("homes") else None, None
        if not q and full:
            m = re.search(r"([가-힣]+\d?동(?:\s?\d가)?)\s?(\d+(?:-\d+)?)", h)
            if m:
                q.append((f"{full} {m[1]} {m[2]}", "지번 기준"))
            bare = re.sub(r"\*|\([^)]*\)|_?\s*서울리츠\s?\d*호?", " ", h).replace("_", " ")
            for part in re.split(r"\s-\s|-\s|,", bare)[:3]:
                part = re.sub(r"제(?=\d+단지)", "", re.sub(r"\s+", " ", part)).strip(" -")
                if len(part) > 2 and not part.endswith("지구"):
                    q.append((f"{full} {part}", "단지 기준"))
                    if " " in part and not re.search(r"동 \d", part):      # 표에서 줄이 바뀌며 끊긴 이름을 붙여 본다
                        q.append((full + " " + re.sub(r"\s+(?!\d)", "", part) + ("단지" if part[-1].isdigit() else ""), "단지 기준"))
            m = re.search(r"\(([^)]*?[가-힣]+\d?동(?:\d가)?)(?=[\s)])", h)
            if m:
                q.append((f"{full} {m[1]}", "동 기준"))
        if road:                                      # 공고문 주소표에 적힌 도로명 주소가 가장 정확하다
            road = road if re.match(r"\S+(?:특별시|광역시|특별자치시|도)\s", road) else f"{full} {road}"
            old, q = q[0][0] if q else None, [(road, "건물 주소 기준"), (re.sub(r"\s[\d-]+$", "", road), "도로명 기준"), *q[:1]]
        if q:
            out.append({"name": h, "q": list(dict.fromkeys(q)), "old": old})
    if not out:
        q = queries(n, d)
        if q:
            out = [{"name": d.get("address") or n.get("city") or q[0][0], "q": q}]
    return out


def spot_key(x, geo):
    """좌표 저장소에서 이 단지를 찾는 이름. 예전에 단지 이름으로 이미 찾았으면 다시 묻지 않는다."""
    return x["old"] if x.get("old") and geo.get(x["old"]) else x["q"][0][0]


def geocode(q, keys):
    """네이버 주소 검색. 도로명·지번 주소를 건물 단위로 찾는다."""
    a = (naver_get(keys, "map-geocode/v2/geocode", query=q).get("addresses") or [None])[0]
    return a and {"lat": float(a["y"]), "lon": float(a["x"]), "how": "네이버 주소", "label": a.get("roadAddress") or a.get("jibunAddress")}


def locate(qs, sido=None, naver=None, gap=1.5):
    """gap: 지도 서비스에 묻는 간격(초). 정기 수집은 그쪽 이용 정책대로 1분에 4번까지만 묻는다."""
    want = FULL.get(sido)
    if want and re.match(r"\S+(?:특별시|광역시|특별자치시|도)\s", qs[0][0]) and not qs[0][0].startswith(want):
        want = qs[0][0].split()[0]                    # 서울 공고에 섞인 의정부 단지처럼 주소가 다른 시·도인 경우
    for q, how in qs if naver else ():
        if how in ("건물 주소 기준", "지번 기준", "도로명 기준"):
            hit = geocode(q, naver)
            if hit and (not want or hit["label"].startswith(want)):
                return hit
    for q, how in qs:
        hit = _nominatim(q, gap)
        if hit and (not want or want in hit[0]["display_name"]) and not (how == "단지 기준" and hit[0].get("category") in ("highway", "railway", "boundary")):
            return {"lat": float(hit[0]["lat"]), "lon": float(hit[0]["lon"]), "how": how, "label": hit[0]["display_name"]}
    return None


KNOWN = {}      # {붙여 쓴 이름: {name, lat, lon}}. 지도에서 못 찾는 직장 이름은 data/places.json 에 적어 두면 쓴다


def find_place(text, naver=None):
    """직장 주소나 이름 → {lat, lon, how, label}. 찾지 못하면 None."""
    known = KNOWN.get(re.sub(r"\s", "", text).lower())
    if known:
        return {"lat": known["lat"], "lon": known["lon"], "how": "정확한 위치", "label": known["name"]}
    if naver:
        try:
            hit = geocode(text, naver)
            if hit:
                return hit
        except Exception:
            pass
    p = locate([(text, "입력한 이름"), *queries({"title": ""}, {"address": text})])
    if p:
        p["label"] = " ".join(x for x in reversed(p["label"].split(", ")) if x != "대한민국" and not re.fullmatch(r"\d{5}", x))
    return p


def straight(a, b):
    r = math.radians
    h = (math.sin(r(b["lat"] - a["lat"]) / 2) ** 2
         + math.cos(r(a["lat"])) * math.cos(r(b["lat"])) * math.sin(r(b["lon"] - a["lon"]) / 2) ** 2)
    return 12742 * math.asin(math.sqrt(h))


def drive_many(points, to):
    """OSRM 표 기능으로 한 번에 90곳까지. 실시간 교통은 빠진 값이다."""
    out = []
    for i in range(0, len(points), 90):
        part = points[i:i + 90]
        j = _get("https://router.project-osrm.org/table/v1/driving/" + ";".join("%f,%f" % (p["lon"], p["lat"]) for p in [*part, to])
                 + f"?destinations={len(part)}&annotations=duration,distance")
        out += [{"km": round(b[0] / 1000, 1), "min": round(a[0] / 60), "est": False, "by": "osrm"} if a[0] is not None else None
                for a, b in zip(j["durations"][:-1], j["distances"][:-1])]
    return out


class NaverError(Exception):
    """키가 틀렸거나 한도가 찬 경우처럼 다음 요청도 실패할 오류"""


def naver_get(keys, path, **q):
    try:
        return _get(f"https://maps.apigw.ntruss.com/{path}?" + urllib.parse.urlencode(q),
                    {"x-ncp-apigw-api-key-id": keys[0], "x-ncp-apigw-api-key": keys[1], "Accept": "application/json"})
    except urllib.error.HTTPError as e:
        why = {401: "키가 맞지 않습니다", 403: "키에 Maps 권한이 없습니다", 429: "Directions 5 를 선택하지 않았거나 사용량 한도가 찼습니다"}.get(e.code)
        raise NaverError(f"네이버 지도: {why or 'HTTP ' + str(e.code)}") from None


def naver_drive(p, to, keys):
    """네이버 지도 '실시간 최적' 경로. 계산한 시각의 교통이 반영된다."""
    j = naver_get(keys, "map-direction/v1/driving", start=f"{p['lon']},{p['lat']}", goal=f"{to['lon']},{to['lat']}", option="traoptimal")
    if j.get("code") == 1:
        return {"km": 0, "min": 0, "est": False, "by": "naver"}
    if j.get("code") != 0:
        return None
    x = j["route"]["traoptimal"][0]["summary"]
    return {"km": round(x["distance"] / 1000, 1), "min": round(x["duration"] / 60000), "est": False, "by": "naver"}


def transit_estimate(km):
    """직선거리 기반 어림값. 60km 이내는 전철·버스, 그 밖은 KTX·고속버스를 가정한다."""
    t = 20 + 1.8 * km if km <= 60 else 107 + 0.35 * km
    return {"km": round(km * 1.25, 1), "min": int(round(t / 5.0) * 5), "est": True}


# ODsay 는 하루 호출 수가 정해져 있어, 한 번 찾은 구간은 파일에 남겨 다시 묻지 않는다
_legs = {}
_file = None
_quota = {}     # {키: 다시 물어볼 시각}
REST = 2.5 * 3600


class Quota(Exception):
    pass


def use_cache(path):
    global _file
    _file = path
    _legs.clear()
    if path.exists():
        _legs.update(json.loads(path.read_text(encoding="utf-8")))


def blocked(key):
    return _quota.get(key, 0) > time.time()


def _slim(x):
    a, b = (x.get("subPath") or [{}])[0], (x.get("subPath") or [{}])[-1]
    return {"pathType": x.get("pathType"),
            "info": {k: x["info"].get(k) for k in ("totalTime", "totalDistance", "firstStartStation", "lastEndStation")},
            "from": {"lon": a.get("startX"), "lat": a.get("startY")}, "to": {"lon": b.get("endX"), "lat": b.get("endY")}}


def _odsay(a, b, key):
    """ODsay 응답의 (도시간 여부, 경로 목록). 700m 이내라 경로가 없으면 걷는 시간으로 만든다."""
    k = ",".join(f"{v:.4f}" for v in (a["lon"], a["lat"], b["lon"], b["lat"]))
    if k not in _legs:
        if blocked(key):
            raise Quota
        j = _get("https://api.odsay.com/v1/api/searchPubTransPathT?" + urllib.parse.urlencode(
            {"SX": a["lon"], "SY": a["lat"], "EX": b["lon"], "EY": b["lat"], "apiKey": key}))
        if '"429"' in json.dumps(j.get("error") or ""):
            _quota[key] = time.time() + REST
            raise Quota
        q = j.get("result") or {}
        inter, paths = q.get("searchType") == 1, q.get("path") or []
        if not paths and straight(a, b) < 0.8:
            km = straight(a, b) * 1.3
            paths = [{"info": {"totalTime": round(km * 15), "totalDistance": km * 1000}}]
        if not paths:
            return False, []
        if not inter:
            paths = [min(paths, key=lambda x: x["info"]["totalTime"])]
        _legs[k] = [inter, [_slim(x) for x in paths]]
        if _file:
            tmp = _file.with_suffix(".tmp")
            tmp.write_text(json.dumps(_legs, ensure_ascii=False), encoding="utf-8")
            tmp.replace(_file)
    return _legs[k]


def _leg(a, b, key):
    """도시 안 구간: (분, km, 어림 여부)"""
    inter, paths = _odsay(a, b, key)
    if inter or not paths:
        e = transit_estimate(straight(a, b))
        return e["min"], e["km"], True
    i = min((x["info"] for x in paths), key=lambda x: x["totalTime"])
    return i["totalTime"], i["totalDistance"] / 1000, False


def transit(p, key, to):
    """먼 지역은 ODsay 가 기차·고속버스 구간만 주므로 역까지, 역에서부터의 구간을 따로 찾아 더한다."""
    inter, paths = _odsay(p, to, key) if key else (False, [])
    if not paths:
        return transit_estimate(straight(p, to))
    if not inter:
        i = min((x["info"] for x in paths), key=lambda x: x["totalTime"])
        return {"km": round(i["totalDistance"] / 1000, 1), "min": i["totalTime"], "est": False}
    trunk = []
    for x in paths:
        a, b = x["from"], x["to"]
        rough = x["info"]["totalTime"] + sum(transit_estimate(straight(*l))["min"] for l in ((p, a), (b, to)))
        trunk.append((rough, x, a, b))
    # 호출을 아끼려고 가장 빨라 보이는 열차·버스 하나만 앞뒤 구간을 찾는다
    _, x, a, b = min(trunk, key=lambda t: t[0])
    i, l1, l2 = x["info"], _leg(p, a, key), _leg(b, to, key)
    how = {11: "기차", 12: "버스"}.get(x["pathType"], "기차·버스")
    guess = lambda leg: "(추정)" if leg[2] else ""
    return {"min": l1[0] + i["totalTime"] + l2[0], "km": round(l1[1] + i["totalDistance"] / 1000 + l2[1], 1),
            "est": l1[2] or l2[2], "done": True,
            "via": f"{i['firstStartStation']}까지 {l1[0]}분{guess(l1)} → {i['lastEndStation']}행 {how} {i['totalTime']}분 → "
                   f"직장까지 {l2[0]}분{guess(l2)}. 차를 기다리는 시간은 빠져 있습니다."}
