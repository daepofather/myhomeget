"""공고 첨부파일 찾기와 내려받기.

기관 공식 서버에서만 받고, 내용이 진짜 PDF·엑셀인지 확인한 뒤 data/docs 에 우리가 정한 이름으로 저장한다.
"""
import html
import json
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

import collector as c

HOSTS = ("apply.lh.or.kr", "www.i-sh.co.kr", "static.applyhome.co.kr", "www.applyhome.co.kr", "soco.seoul.go.kr",
         "www.jbdc.co.kr", "www.ih.co.kr", "apply-cdn.gh.or.kr", "apply.gh.or.kr", "www.dcco.kr", "www.isdc.co.kr")
SKIP = set()       # 첨부를 자동으로 받지 않을 곳. 원문 링크만 남긴다
LIMIT = 40 * 2 ** 20
MAGIC = {"pdf": b"%PDF", "xlsx": b"PK\x03\x04", "hwp": b"\xd0\xcf\x11\xe0"}
# 공고문이 아닌 첨부: 서식, 안내서, 홍보물
SIDE = re.compile(r"팸플|팜플|팸플릿|카다로그|카탈로그|리플|동의서|위임장|서식|양식|제출|신청서|확인서|매뉴얼|QnA|_QA|Q&A|각서|요구서|유의사항|샘플|동호표|명단|목록|현황|요약|평면")


def links(n, h):
    """상세 페이지의 첨부파일 [{name, url, ext}]"""
    out, base = [], n["url"]
    def add(name, url):
        name = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", name))).strip()
        name = re.sub(r"\s*\([\d,]+ Byte\)$", "", name)
        m = re.search(r"\.(pdf|hwpx?|hwtx|xlsx?|zip|docx?)$", name, re.I)
        url = urllib.parse.urljoin(base, html.unescape(url))
        if m and all(f["url"] != url for f in out):
            out.append({"name": name, "url": url, "ext": m[1].lower()})
    s = n["source"]
    if s == "lh" or (s == "myhome" and "apply.lh.or.kr" in base):
        for m in re.finditer(r"fileDownLoad\('(\d+)'\);?\"[^>]*>([^<]+)", h):
            add(m[2], f"/lhapply/lhFile.do?fileid={m[1]}")
    elif s == "sh":
        m = re.search(r"initParam\.downList\s*=\s*(\[.*?\]);", h, re.S)
        for f in json.loads(m[1]) if m else []:
            add(f["oriFileNm"], "/app/com/file/innoFD.do?" + urllib.parse.urlencode(
                {"brdId": f["brdId"], "seq": f["seq"], "fileTp": f["fileTp"], "fileSeq": f["fileSeq"]}))
    elif s.startswith("ah"):
        m = re.search(r'href="([^"]+getAtchmnfl\.do[^"]+)"[^>]*>\s*모집공고문', h)
        if m:
            add("입주자모집공고문.pdf", m[1])
    elif s == "jbdc":
        for m in re.finditer(r"fn_egov_downFile\('(\w+)','(\d+)'\)\"[^>]*>([^<]+)", h):
            add(m[3], f"/cmm/fms/FileDown.do?atchFileId={m[1]}&fileSn={m[2]}")
    else:
        for m in re.finditer(r'(?s)<a\b[^>]*href="([^"#]*(?:down|file)[^"]*)"[^>]*>(.*?)</a>', h, re.I):
            if not m[1].lower().startswith("javascript"):
                add(m[2], m[1])
    return out


def main_pdf(files):
    """공고문으로 보이는 PDF 하나"""
    pdf = [f for f in files if f["ext"] == "pdf"]
    good = [f for f in pdf if not SIDE.search(f["name"])]
    named = [f for f in good if re.search("공고", f["name"])]
    return (named or good or pdf or [None])[0]


def hangul(files, both=False):
    """한글 공고문. PDF 공고문이 있으면 both(금액을 읽어야 하는 공고)일 때만 받는다."""
    pick = main_pdf(files)
    if pick and not SIDE.search(pick["name"]) and not both:
        return []
    return [f for f in files if f["ext"] in ("hwp", "hwpx") and "공고" in f["name"] and not SIDE.search(f["name"])][:1]


def lists(files):
    """호수별 금액이 적힌 공급주택 목록(엑셀)"""
    return [f for f in files if f["ext"] == "xlsx" and re.search("목록|현황|공급", f["name"])][:2]


def download(f, path):
    u = urllib.parse.urlparse(f["url"])
    if u.scheme != "https" or u.hostname not in HOSTS:
        raise ValueError("허용하지 않은 주소")
    req = urllib.request.Request(f["url"], headers={"User-Agent": c.UA})
    with urllib.request.urlopen(req, timeout=60, context=c._old_ctx if "jbdc" in u.hostname else c._ctx) as r:
        if urllib.parse.urlparse(r.url).hostname not in HOSTS:
            raise ValueError("허용하지 않은 주소로 넘어갔습니다")
        raw = r.read(LIMIT + 1)
    if len(raw) > LIMIT:
        raise ValueError("파일이 너무 큽니다")
    kinds = ("hwp", "xlsx") if f["ext"].startswith("hwp") else (f["ext"],)     # 한글은 두 형식의 확장자가 섞여 쓰인다
    if not any(MAGIC[k] in raw[:1024] for k in kinds):
        raise ValueError("파일 내용이 확장자와 다릅니다")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(raw)
    tmp.replace(path)
    return len(raw)


def folder(root, nid):
    return root / "docs" / re.sub(r"\W", "_", nid)


def collect(n, root, both=False, old=()):
    """공고 하나의 첨부를 찾아 공고문과 주택 목록을 받아 둔다. old 에 있는 같은 파일은 다시 받지 않는다."""
    files = links(n, c.fetch(n["url"]))
    pick = main_pdf(files)
    for k, f in enumerate(([pick] if pick else []) + hangul(files, both) + lists(files)):
        if urllib.parse.urlparse(f["url"]).hostname in SKIP:
            continue
        name = "notice.pdf" if f is pick else f"list{k}.xlsx" if f["ext"] == "xlsx" else f"notice.{f['ext']}"
        try:
            path = folder(root, n["id"]) / name
            same = any(o["url"] == f["url"] and o.get("saved") == name for o in old) and path.is_file()
            f["size"] = path.stat().st_size if same else download(f, path)
            f["saved"] = name
        except Exception as e:
            f["error"] = f"{type(e).__name__}: {e}"[:120]
    return files


VERSION = 4     # 판독기를 고치면 올린다. 받아 둔 파일을 다시 읽는다.


def isolated(*args):
    """받은 파일은 별도 프로세스에서 읽는다. 읽지 못하면 None."""
    flat = [str(x) for a in args for x in (a if isinstance(a, (list, tuple)) else [a])]
    try:
        r = subprocess.run([sys.executable, "-I", "-B", str(Path(__file__).with_name("readdoc.py")), *flat],
                           capture_output=True, timeout=90, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return json.loads(r.stdout)
    except (subprocess.TimeoutExpired, ValueError):
        return None


DATES = 3       # 날짜 읽는 법을 고치면 올린다


def dates(files, where, posted, end=None):
    return isolated("--dates", posted or "-", end or "-", [where / f["saved"] for f in files if (f.get("saved") or "").startswith("notice.")]) or {}


FACTS = 1       # 소득·자산 기준과 주소표 읽는 법을 고치면 올린다


def facts(files, where):
    return isolated("--facts", [where / f["saved"] for f in files if (f.get("saved") or "").startswith("notice.")])


def read(files, where):
    """받아 둔 파일을 별도 프로세스에서 읽는다. 파일이 이상해도 사이트에는 영향이 없다."""
    paths = [str(where / f["saved"]) for f in files if f.get("saved")]
    if not paths:
        return {"units": [], "from": "", "note": ""}
    try:
        r = subprocess.run([sys.executable, "-I", "-B", str(Path(__file__).with_name("readdoc.py")), *paths],
                           capture_output=True, timeout=120, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return json.loads(r.stdout)
    except (subprocess.TimeoutExpired, ValueError) as e:
        return {"units": [], "from": "", "note": f"읽지 못함: {type(e).__name__}"}


def gap(units):
    """금액이나 면적이 하나도 없는 공고인가"""
    return not (any(u.get("price") or u.get("deposit") for u in units) and any(u.get("area") for u in units))


def _keys(u):
    """'84.9807B', '055D 55D-s', '26A, 26B' → {'84B'}, {'55D', '55DS'}, {'26A', '26B'}"""
    t = re.sub(r"\([^)]*\)", "", u.get("type") or "").upper()
    t = re.sub(r"(?<=[A-Z])\s+(?=[A-Z])", "", t)      # '46A HS'
    got = {m[0] + re.sub(r"[^A-Z0-9]", "", m[1])
           for m in re.findall(r"(?<![\d.])0?(\d{2,3})(?:\.\d+)?((?:[A-Z][0-9A-Z]*(?:-[0-9A-Z]{1,2})?)?)", t)}
    return got or {(str(int(u["area"])) if u.get("area") else "") + re.sub(r"[^A-Z]", "", t)}


def _covers(u, o, up=0):
    """이름은 달라도 같은 평형인가: '31'과 30.48㎡, '16A'와 '16형(청년)'"""
    size = {int(k[:2]) for k in _keys(u) if k[:2].isdigit()}
    mine = {int(k[:2]) for k in _keys(o) if k[:2].isdigit()} | ({int(o["area"]) + up} if o.get("area") else set())
    letters = [any(c.isalpha() for k in _keys(x) for c in k) for x in (u, o)]
    return bool(size & mine) and not all(letters)


def apply(own, doc):
    """기관 페이지의 주택형(own)에 공고문에서 읽은 값을 더한다. 쓸 값이 없으면 None."""
    got = [dict(u) for u in doc.get("units") or []]
    if not got or not gap(own):
        return None
    if len({u.get("type") for u in own}) == 1:
        for u in got:
            if not u["type"] and not u["area"]:       # 주택형 글자가 그림인 공고문: 주택형이 하나뿐일 때만 짝짓는다
                u["type"], u["area"] = own[0].get("type"), own[0].get("area")
    got = [u for u in got if u["type"] or u["area"]]
    if not got:
        return None
    used = []
    for u in got:
        same = [o for o in own if _keys(u) & _keys(o)]
        near = same or [o for o in own if _covers(u, o)] or [o for o in own if _covers(u, o, 1)]
        used += near
        areas = {o["area"] for o in near if o.get("area")}
        if len(areas) == 1 and (u.get("about") or not u.get("area")):
            u["area"] = areas.pop()
            u.pop("about", None)
        if len(same) == 1:
            for k in ("supply_area", "count", "general", "special", "address"):
                if same[0].get(k) and not u.get(k) and (k != "count" or sum(bool(_keys(x) & _keys(same[0])) for x in got) == 1):
                    u[k] = same[0][k]
    if used:                                          # 공고문 표에 없던 주택형도 빠뜨리지 않는다
        got += [o for o in own if o not in used and not any(_covers(u, o) for u in got)]
    return got


def clean(root, nid):
    d = folder(root, nid)
    for f in [*d.glob("notice.*"), *d.glob("list*.xlsx")]:
        f.unlink(missing_ok=True)
    if d.is_dir() and not any(d.iterdir()):
        d.rmdir()
