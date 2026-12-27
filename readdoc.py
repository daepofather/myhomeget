"""공고문 PDF·한글 파일과 주택목록 엑셀에서 주택형, 전용면적, 금액을 읽는다.

내려받은 파일은 믿을 수 없는 자료라 사이트와 분리된 프로세스로 실행한다:
    python -I readdoc.py 파일...   → {"units": [...], "note": "..."}
표 머리글로 칸의 뜻을 정하고, 단위나 뜻이 분명하지 않은 값은 추측하지 않고 버린다. 금액은 만원, 면적은 ㎡.
"""
import json
import re
import struct
import sys
import xml.etree.ElementTree as ET
import zipfile
import zlib
from datetime import date, timedelta
from pathlib import Path

MAX_PAGES = 14
MONEY = re.compile(r"(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(천원|만원|원)?")
BIG = re.compile(r"\d{1,3}(,\d{3})+(천원|만원|원)?")
# 기본 금액이 아닌 칸: 나눠 내는 돈, 전환 한도, 건축비 등
OTHER = re.compile(r"평균|전환|한도|최대|증액|증감|감액|인상|계약금|잔금|중도금|융자|기금|대지비|건축비|건물비|토지비|택지비|부가세|부가가치세|보증금액|근저당|보험|해약|예치|선택|옵션|확장")
KINDS = (("rent", re.compile("임대료|월세")), ("deposit", re.compile("보증금|전세금|전세가|전세임대가격")),
         ("price", re.compile("분양가|분양금|공급금액|공급가격|주택가격|매각금액|매각가|매매가|판매가")))
WHO = re.compile("청년|대학|신혼|부부|한부모|고령|수급|주거급여|소득|계층|[가나다]」?군|구간|순위|주거약자|장애|일반|특별|양육|신생아|그외|지원대상")
TYPE_HEAD = re.compile(r"주택형|공급형|형별|타입|약식|공급유형\(?㎡|^면적$|^유형$|단지형")
BRACKET = re.compile(r"[(\[〔]([^()\[\]〔〕]{1,24})[)\]〕]")


def flat(s):
    return re.sub(r"\s+", "", s or "")


def tidy(s):
    return re.sub(r"\s+", " ", s or "").strip()


def unit_of(text):
    for b in BRACKET.findall(flat(text)):
        m = re.search(r"(?<!\d)(천|만)?원(?!주)", b)
        if m:
            return {"천": 0.1, "만": 1, None: 0.0001}[m[1]]
    return None


def money(cell):
    m = MONEY.fullmatch(flat(cell))
    return float(m[1].replace(",", "") + (m[2] or "")) if m else None


def heads(rows, h):
    """머리글 h줄 → 칸마다 위에서 아래로 이어지는 제목들. None 은 합쳐진 칸."""
    n, chains, prev = len(rows[0]), [[] for _ in rows[0]], [0] * len(rows[0])
    title = ""
    for r in rows[:h]:
        if sum(bool(flat(c)) for c in r) <= 1:       # 표 제목이나 단위 줄
            title += " " + " ".join(c for c in r if c)
            continue
        now, last = [], None
        for j in range(n):
            if flat(r[j]):
                last = (id(r), j)
                now.append(last)
                chains[j].append(tidy(r[j]))
            elif r[j] is None and j and last and now[j - 1] == last and prev[j] == prev[j - 1]:
                now.append(last)
                chains[j].append(tidy(r[last[1]]))
            else:
                now.append(prev[j] if r[j] is None or not flat(r[j]) else (id(r), j))
        prev = now
    return chains, title


def role(chain):
    c = [flat(x) for x in chain]
    if not c or OTHER.search("".join(c)):
        return None
    for x in reversed(c):
        for name, pat in KINDS:
            if pat.search(x):
                return name if not re.search("비율|이율|방법|수준", x) else None
        if re.search("면적|주거전용|전용|호수|세대수|단지|주택형", x):
            return None
    return None


def label(parts):
    out = []
    for p in parts:
        p = re.sub(r"\((?:천|만)?\s*원\)|\(생계[^)]*\)?|\s등(?=\))", "", tidy(p))
        p = re.sub(r"(?<=[가-힣]) (?=[가-힣]($|[ ,)]))", "", p).strip(" ·-/")
        if p and WHO.search(flat(p)) and p not in out and not re.search("보증금|임대료|면적|공급", p):
            out.append(p[:40])
    return " ".join(out)


def area_in(s):
    m = re.search(r"(\d{2,3}(?:\.\d+)?)\s*(?:㎡|㎥|m2|m²|㎟)", s or "", re.I)
    return float(m[1]) if m else None


def type_area(t):
    m = re.match(r"0?(\d{2,3}(?:\.\d+)?)", flat(t))
    v = float(m[1]) if m else None
    return v if v and 9 < v < 300 else None


def key(t):
    return re.sub(r"\s|형$", "", re.sub(r"^0(?=\d\d)", "", t or ""))


def read_areas(rows, found):
    """금액 없이 주택형별 전용면적만 적힌 표 → found[주택형] = {면적…}"""
    rows = [r for r in rows if any(flat(c) for c in r)]
    h = next((i for i, r in enumerate(rows) if sum(money(c) is not None for c in r if c) >= 3), 0)
    if not 0 < h < 7:
        return
    chains = [flat("".join(c)) for c in heads(rows, h)[0]]
    a = next((j for j, c in enumerate(chains) if "전용" in c and "면적" in c and any(re.fullmatch(r"\d{2,3}\.\d+", flat(r[j])) for r in rows[h:])), None)
    t = next((j for j, c in enumerate(chains) if j != a and re.search("약식|타입|주택규모|주택형|형별", c)
              and any(re.fullmatch(r"\d{2,3}[A-Z]\S{0,3}", flat(r[j])) for r in rows[h:])), None)
    if a is None or t is None:
        return
    last = ""
    for r in rows[h:]:
        last = key(r[t]) or last
        if last and re.fullmatch(r"\d{2,3}\.\d+", flat(r[a])):
            found.setdefault(last, set()).add(round(float(flat(r[a])), 2))


def add_areas(units, found):
    for u in units:
        got = found.get(key(u["type"]))
        if got and len(got) == 1 and (u.get("about") or not u["area"]):
            u["area"] = next(iter(got))
            u.pop("about", None)
    return units


def read_table(rows, above="", page="", memo=None, loose=False):
    """표 하나 → 주택형별 금액. memo 는 다음 쪽으로 이어진 표를 위해 앞 표의 칸 구성을 기억한다.
    loose 는 칸을 합치지 않고 선만 지운 표(한글 문서에 흔함)에서 빈칸도 위 값을 이어받게 한다."""
    rows = [r for r in rows if any(flat(c) for c in r)]
    if len(rows) < 1 or len(rows[0]) < 2 or re.search("상한임대조건|예시", flat(above)[-160:]):
        return []
    h = next((i for i, r in enumerate(rows) if any(c and BIG.fullmatch(flat(c)) for c in r)
              or sum(money(c) is not None for c in r if c) >= 3), None)
    if h is None or h > 7:
        return []
    chains, title = heads(rows, h)
    roles = [role(c) for c in chains]
    if not any(r in ("deposit", "price") for r in roles):
        if h or not memo or memo.get("n") != len(rows[0]):
            return []
        chains, title, roles = memo["chains"], memo["title"], memo["roles"]
        carry = dict(memo["last"])
    else:
        carry = {}
    whole = flat("".join("".join(c) for c in chains))
    if re.search("근저당|보증보험|기준중위|총자산|품목|제조사|모델명|설치위치|설치장소|선택안", whole):
        return []
    # 줄마다 보증금과 그 다음 월세를 한 쌍으로 본다
    pairs, n = [], len(roles)
    for j, r in enumerate(roles):
        if r in ("deposit", "price"):
            if pairs and roles[pairs[-1][0]] == r and chains[pairs[-1][0]] == chains[j]:
                pairs[-1][2].append(j)                # 한 제목이 여러 칸에 걸친 표
                continue
            pairs.append([j, None, [j]])
        elif r == "rent" and pairs and pairs[-1][1] is None:
            pairs[-1][1] = j
    base = [p for p in pairs if re.search("기본|기준임대", flat("".join(chains[p[0]])))]
    if len(pairs) > 1:
        labels = [label(chains[p[0]]) for p in (base or pairs)]
        pairs = (base or pairs) if len(set(labels)) == len(labels) and all(labels) else (base or pairs)[:1]
    many = len(pairs) > 1
    body = rows[h:]

    def values(j):
        return [flat(r[j]) for r in body if j < len(r) and flat(r[j])]
    used = {j for p in pairs for j in (*p[2], p[1])}
    areas = []
    for j, c in enumerate(chains):
        s = flat("".join(c))
        if j not in used and "전용" in s and not re.search("비율", s):
            v = [x for x in values(j) if re.match(r"\d{1,3}(\.\d+)?($|[,~])", x) or area_in(x)]
            if v:
                areas.append((sum("." in x for x in v) / len(v), len(v), j))
    area_col = max(areas)[2] if areas else (memo or {}).get("area") if not h else None
    types = [j for j, c in enumerate(chains) if j not in used and j != area_col and c and any(TYPE_HEAD.search(flat(x)) for x in c)
             and any(re.search(r"\d", x) for x in values(j))]
    # 이름만 다른 숫자(동·층)가 아니라 평형으로 보이는 칸을 먼저 고른다
    types.sort(key=lambda j: (not any(type_area(x) for x in values(j)), j))
    type_col = types[0] if types else None
    place_col = next((j for j, c in enumerate(chains) if j not in used and c and any(re.search("^단지|단지명|대상단지|^주소|주택위치", flat(x)) for x in c)), None)
    who_cols = [j for j, c in enumerate(chains) if j not in used and j not in (area_col, type_col, place_col)
                and any(WHO.search(x) for x in values(j)) and not re.search("방식|구조|지자체|지역|주소|시군구|주택군|건물|번호|비고|주택유형", flat("".join(c)))]
    count_col = next((j for j, c in enumerate(chains) if j not in used and re.search("(모집|공급|해당|공가)?(호수|세대수)", flat("".join(c)))
                      and not re.search("건설|예비자수", flat("".join(c)))), None)
    head_unit = unit_of(title) or unit_of(" ".join(re.findall(r"[(\[〔]\s*단위[^)\]〕]*[)\]〕]", above)[-1:]))
    page_units = {unit_of(x) for x in re.findall(r"[(\[〔]\s*단위[^)\]〕]*[)\]〕]", page)} - {None}
    if head_unit is None and len(page_units) == 1:
        head_unit = page_units.pop()

    def col_unit(j):
        return next((u for u in (unit_of(x) for x in reversed(chains[j])) if u), None) if j is not None else None
    fallback = None
    if type_col is None and area_col is None:
        lines = [re.findall(r"(\d{2}(?:\.\d+)?)\s*(?:㎡|형)\s*([A-Z]{0,3})", x) for x in above.splitlines()]
        fallback = next((", ".join(map("".join, m)) for m in reversed(lines) if m), None)
    out = []
    for r in body:
        def cell(j, key, r=r):
            if j is None:
                return None
            if flat(r[j]):
                carry[key] = tidy(r[j])
            elif r[j] is not None and not loose:      # 합쳐진 칸(None)만 위 값을 이어받는다
                carry.pop(key, None)
            return carry.get(key)
        fresh_type = [bool(j is not None and flat(r[j])) for j in (type_col, area_col, place_col)]
        t, a, place = cell(type_col, "type"), cell(area_col, "area"), cell(place_col, "place")
        who = []
        for i, j in enumerate(who_cols):
            if flat(r[j]):
                for k in who_cols[i + 1:]:
                    carry.pop(f"who{k}", None)
            who.append(cell(j, f"who{j}"))
        own = label([r[j] for j in who_cols if flat(r[j])])
        joined = " ".join(flat(x) for x in r if x)
        if re.match(r"(합계|소계|총계|계)(\s|$)", joined) or re.search("전환[1-9]", joined):
            continue
        for pj, rj, cols in pairs:
            raw = next((money(r[j]) for j in cols if j < len(r) and money(r[j]) is not None), None)
            if raw is None:
                # 금액 칸이 위와 합쳐져 있고 대상만 다르면 같은 조건이다
                if own and out and not many and r[pj] is None and not any(fresh_type) and own not in out[-1]["who"]:
                    out[-1]["who"] = f"{out[-1]['who']}, {own}".strip(", ")
                elif out and not many and r[pj] is None and fresh_type[0] and re.match(r"\d{2}", flat(t)) and not fresh_type[1]:
                    # 여러 주택형이 한 금액 칸을 같이 쓰는 표
                    out.append({**out[-1], "type": re.sub(r"\s*형$", "", t)})
                continue
            k = roles[pj]
            rent_raw = money(r[rj]) if rj is not None else None
            u1, u2 = col_unit(pj) or head_unit, col_unit(rj) or head_unit
            if u1 is None:                            # 단위 표시가 없으면 크기가 분명할 때만
                u1 = 0.0001 if raw >= 1_000_000 else 1 if k == "deposit" and rent_raw and rent_raw < 250 and 100 <= raw < 100_000 else None
                u2 = u2 or u1
            if u1 is None:
                continue
            v = round(raw * u1)
            w = None
            if rent_raw is not None:
                u2 = 0.0001 if rent_raw >= 10_000 else 1 if rent_raw < 1000 and u2 != 0.0001 else u2
                w = round(rent_raw * u2, 1) if u2 else None
            if k == "price" and not 3000 <= v <= 1_000_000 or k == "deposit" and not 50 <= v <= 300_000:
                continue
            if w is not None and not 0.5 <= w <= 800:
                w = None
            size = None
            if a:
                m = re.match(r"\d{1,3}(\.\d+)?(?=$|[,~\n])", flat(a))
                size = float(m[0]) if m else area_in(a)
            exact = size is not None and "." in a
            name = re.sub(r"^(\d),(\d)(\d\d)$", r"\1\2·\3", t) if t else t   # '26,27'이 숫자처럼 적힌 것
            if not name and a and re.search(r"\(([^)]*)\)", a):
                name = re.search(r"\(([^)]*)\)", a)[1]
            if fallback and not name:
                name = fallback
            if size is None and name:
                size = type_area(name)
                exact = size is not None and size % 1 != 0
            if size is not None and not 9 < size < 300:
                size = None
            if size is None and not name and k != "price":
                continue
            u = {"type": re.sub(r"^0(?=\d\d)|\s*형$", "", name) if name else f"{int(size)}㎡" if size else "", "area": round(size, 2) if size else None, k: v,
                 "who": label([*(who or []), *(chains[pj] if many else [])])}
            if size and not exact:
                u["about"] = True                     # '26형'처럼 이름으로만 아는 면적
            if w is not None:
                u["rent"] = w
            elif k == "deposit" and rj is None and re.search("전세금|전세가|전세임대가격", flat("".join(chains[pj]))):
                u["rent"] = 0                         # 장기전세는 월세가 없다
            if place:
                u["address"] = place[:80]
            if count_col is not None and re.fullmatch(r"\d{1,4}", flat(r[count_col])):
                u["count"] = int(flat(r[count_col]))
            out.append(u)
    if memo is not None:
        memo.update(n=len(rows[0]), chains=chains, title=title, roles=roles, last=carry, area=area_col)
    return out


def merge(units):
    """층별 분양가처럼 같은 주택이 여러 줄이면 가장 높은 값 하나로, 같은 표의 반복은 한 번만."""
    seen, out = {}, []
    for u in units:
        if "price" in u:
            k = (u["type"], u["area"], u.get("address"), u["who"])
            if k in seen:
                seen[k]["price"] = max(u["price"], seen[k]["price"])
                seen[k].pop("count", None)            # 층별 세대수를 더하면 틀릴 수 있다
                continue
        else:
            k = (int(u["area"] or 0), re.sub(r"[^A-Z]", "", u["type"]) if u.get("about") else "", u.get("deposit"), u.get("rent"))
            same = [o for o in seen.get(k[0:1] + k[2:], []) if flat(o["who"]) == flat(u["who"]) or not u["who"] or not o["who"]]
            dup = next((o for o in same if (o["area"] == u["area"] or o.get("about") or u.get("about"))
                        and (o["type"] == u["type"] or bool(o.get("about")) != bool(u.get("about")))
                        and flat(re.sub(r"\(.*", "", o.get("address") or "")) == flat(re.sub(r"\(.*", "", u.get("address") or ""))), None)
            if dup:
                if dup.get("about") and not u.get("about"):
                    dup["area"] = u["area"]
                    dup.pop("about")
                continue
            seen.setdefault(k[0:1] + k[2:], []).append(u)
            out.append(u)
            continue
        seen[k] = u
        out.append(u)
    return out


def grid(pg, t):
    """표의 글자. 오른쪽 끝 세로줄이 없어 마지막 칸이 빠지는 표는 그 자리의 숫자를 채운다."""
    rows = t.extract()
    x1 = t.bbox[2]
    for k, r in enumerate(t.rows):
        cells = [c for c in r.cells if c]
        if len(rows[k]) < 3 or rows[k][-1] is not None or r.cells[-2] is None or not cells:
            continue
        x0, top, _, bottom = r.cells[-2][2], *r.cells[-2][1:]
        above = [q.cells[-1] for q in t.rows[:k] if q.cells[-1]]
        if x1 - x0 < 15 or any(c[3] > top + 2 for c in above):    # 위에서 합쳐진 칸이면 그대로 둔다
            continue
        text = pg.crop((x0, top, x1, bottom), strict=False).extract_text() or ""
        if money(text) is not None:
            rows[k][-1] = text
    return rows


def read_pdf(path):
    sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
    import pdfplumber
    import pypdfium2
    d = pypdfium2.PdfDocument(str(path))
    pages, chars = {}, 0
    for i in range(min(len(d), 200)):
        s = d[i].get_textpage().get_text_range()
        chars += len(s)
        f = flat(s)
        if re.search("보증금|임대료|분양가|공급금액|공급가격|주택가격|전세금|전세가|전세임대", f) and re.search(r"㎡|m2|면적|주택형|형별|타입", f) \
                and len(re.findall(r"\d{1,3}(?:,\d{3})+", s)) >= 2:
            pages[i] = s
    total = len(d)
    d.close()
    if chars < total * 60:
        return [], "그림으로 된 공고문이라 글자를 읽을 수 없습니다"
    units, memo, found = [], {}, {}
    with pdfplumber.open(path) as f:
        for i in list(pages)[:MAX_PAGES]:
            pg, top = f.pages[i], 0
            for t in sorted(pg.find_tables(), key=lambda t: t.bbox[1]):
                x0, y0, x1, y1 = t.bbox
                above = ""
                if y0 - top > 6:
                    above = (pg.crop((0, max(0, top), pg.width, y0)).extract_text() or "")[-300:]
                top = max(top, y1)
                rows = grid(pg, t)
                read_areas(rows, found)
                units += read_table(rows, above, pages[i], memo)
            pg.close()
    return add_areas(merge(units), found), ""


NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def read_xlsx(path):
    z = zipfile.ZipFile(path)
    if sum(i.file_size for i in z.infolist()) > 150 * 2 ** 20:
        return [], "엑셀이 너무 큽니다"
    names, shared = z.namelist(), []
    if "xl/sharedStrings.xml" in names:
        shared = ["".join(t.text or "" for t in s.iter(NS + "t")) for s in ET.fromstring(z.read("xl/sharedStrings.xml")).iter(NS + "si")]

    def pos(ref):
        m = re.match(r"([A-Z]+)(\d+)", ref)
        c = 0
        for ch in m[1]:
            c = c * 26 + ord(ch) - 64
        return int(m[2]), c - 1
    units = []
    for sheet in sorted(s for s in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", s))[:4]:
        root, grid = ET.fromstring(z.read(sheet)), {}
        for c in root.iter(NS + "c"):
            v = c.find(NS + "v")
            s = shared[int(v.text)] if c.get("t") == "s" and v is not None else v.text if v is not None else \
                "".join(t.text or "" for t in c.iter(NS + "t"))
            if s:
                grid[pos(c.get("r"))] = s
        if not grid:
            continue
        width = min(60, max(c for _, c in grid) + 1)
        rows = {}
        for (r, c), s in grid.items():
            if c < width:
                rows.setdefault(r, [""] * width)[c] = s
        for m in root.iter(NS + "mergeCell"):
            a, _, b = m.get("ref").partition(":")
            (r1, c1), (r2, c2) = pos(a), pos(b or a)
            if r2 - r1 > 500:
                continue
            for r in range(r1, r2 + 1):
                for c in range(c1, min(c2, width - 1) + 1):
                    if (r, c) != (r1, c1) and r in rows:
                        rows[r][c] = None
        order = sorted(rows)
        head = next((k for k, r in enumerate(order) if any(flat(x) in ("전용면적", "전용면적(㎡)", "주거전용", "전용") for x in rows[r])), None)
        if head is None:
            continue
        top = head
        while top and head - top < 3 and sum(bool(flat(x)) for x in rows[order[top - 1]]) \
                and not any(re.fullmatch(r"\d{4,}(\.\d+)?", flat(x)) or len(flat(x)) > 60 for x in rows[order[top - 1]]) \
                and not re.match(r"[*※■▣□]", flat(rows[order[top - 1]][0])):
            top -= 1
        col = next(j for j, x in enumerate(rows[order[head]]) if x and "전용" in flat(x))
        first = next((k for k in range(head + 1, len(order)) if re.fullmatch(r"\d+(\.\d+)?", flat(rows[order[k]][col]))), None)
        if first is None:
            continue
        table = [rows[r] for r in order[top:first]]
        for r in order[first:]:
            row = []
            for x in rows[r]:
                if x and re.fullmatch(r"\d+(\.\d+)?([eE][+-]?\d+)?", flat(x)) and float(x) >= 1000:
                    x = f"{round(float(x)):,}"
                elif x and re.fullmatch(r"\d+\.\d+", flat(x)):
                    x = str(round(float(x), 2))
                row.append(x)
            table.append(row)
        # 머리글에 단위가 없으면 원 단위인지 크기로 확인한다
        units += read_table(table, "", " (단위: 원)")
    return units, ""


def sheets(path):
    """엑셀의 모든 시트를 줄 목록으로. 비어 있는 칸은 빈 글자."""
    z = zipfile.ZipFile(path)
    if sum(i.file_size for i in z.infolist()) > 100 * 2 ** 20:
        return
    names, shared = z.namelist(), []
    if "xl/sharedStrings.xml" in names:
        shared = ["".join(t.text or "" for t in s.iter(NS + "t")) for s in ET.fromstring(z.read("xl/sharedStrings.xml")).iter(NS + "si")]
    for sheet in sorted(s for s in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", s))[:4]:
        rows = []
        for row in ET.fromstring(z.read(sheet)).iter(NS + "row"):
            line = [""] * 40
            for k, x in enumerate(row.iter(NS + "c")):
                j = 0
                for ch in re.match(r"[A-Z]*", x.get("r") or "")[0]:
                    j = j * 26 + ord(ch) - 64
                j = j - 1 if j else k
                v = x.find(NS + "v")
                if j < 40:
                    line[j] = shared[int(v.text)] if x.get("t") == "s" and v is not None else v.text or "" if v is not None else \
                        "".join(t.text or "" for t in x.iter(NS + "t"))
            rows.append(line)
        yield rows


def cells_to_rows(cells):
    """[(행, 열, 행 수, 열 수, 글자)] → PDF 표와 같은 모양(합쳐진 자리는 None)"""
    if not cells:
        return []
    h, w = max(r + rs for r, _, rs, _, _ in cells), max(c + cs for _, c, _, cs, _ in cells)
    if h > 2000 or w > 100:
        return []
    rows = [[""] * w for _ in range(h)]
    for r, c, rs, cs, text in cells:
        for y in range(r, r + rs):
            for x in range(c, c + cs):
                rows[y][x] = text if (y, x) == (r, c) else None
    return rows


def hwp_text(raw):
    """문단 글자. 32보다 작은 값은 제어 문자이고 대부분 8글자 자리를 차지한다."""
    v, out, i = struct.unpack(f"<{len(raw) // 2}H", raw[:len(raw) // 2 * 2]), [], 0
    while i < len(v):
        c = v[i]
        if c >= 32:
            out.append(c)
            i += 1
        elif c in (0, 10, 13) or c >= 24:
            out.append(32)
            i += 1
        else:
            out.append(32)
            i += 8
    return struct.pack(f"<{len(out)}H", *out).decode("utf-16-le", "replace").strip()


def hwp_blocks(raw):
    """구역 하나의 기록을 차례로 읽어 ('글', 문장) / ('표', 줄들) 로 내보낸다. 표 안의 표도 따로 나온다."""
    pos, stack, out = 0, [], []

    def close(level):
        while stack and stack[-1]["level"] >= level:
            t = stack.pop()
            out.append(("표", cells_to_rows([(*c[:4], "\n".join(x for x in c[4] if x)) for c in t["cells"]])))
    while pos + 4 <= len(raw):
        head, = struct.unpack_from("<I", raw, pos)
        pos += 4
        tag, level, size = head & 0x3FF, head >> 10 & 0x3FF, head >> 20
        if size == 0xFFF:
            size, = struct.unpack_from("<I", raw, pos)
            pos += 4
        data = raw[pos:pos + size]
        pos += size
        close(level)
        if tag == 71 and data[:4] == b" lbt":
            stack.append({"level": level, "cells": [], "body": False})
        elif tag == 77 and stack and level == stack[-1]["level"] + 1:
            stack[-1]["body"] = True
        elif tag == 72 and stack and stack[-1]["body"] and level == stack[-1]["level"] + 1 and len(data) >= 16:
            c, r, cs, rs = struct.unpack_from("<4H", data, 8)
            stack[-1]["cells"].append((r, c, max(rs, 1), max(cs, 1), []))
        elif tag == 67:
            text = hwp_text(data)
            if stack and stack[-1]["cells"]:
                stack[-1]["cells"][-1][4].append(text)
            elif text:
                out.append(("글", text))
    close(0)
    return out


def hwpx_blocks(root):
    out = []
    name = lambda e: e.tag.rsplit("}", 1)[-1]

    def walk(e, into):
        """문단 글자는 into 에, 표는 out 에 담는다."""
        for x in e:
            k = name(x)
            if k == "tbl":
                cells = []
                for tr in (t for t in x if name(t) == "tr"):
                    for tc in (t for t in tr if name(t) == "tc"):
                        at = next((t.attrib for t in tc if name(t) == "cellAddr"), {})
                        span = next((t.attrib for t in tc if name(t) == "cellSpan"), {})
                        text = []
                        walk(tc, text)
                        cells.append((int(at.get("rowAddr", 0)), int(at.get("colAddr", 0)), int(span.get("rowSpan", 1)),
                                      int(span.get("colSpan", 1)), "".join(text).strip()))
                out.append(("표", cells_to_rows(cells)))
            elif k == "t":
                into.append("".join(x.itertext()))
            elif k == "p":
                walk(x, into)
                into.append("\n")
                if into is top:
                    if "".join(into).strip():
                        out.append(("글", "".join(into).strip()))
                    into.clear()
            else:
                walk(x, into)
    top = []
    walk(root, top)
    return out


def join_split(rows):
    """'신혼부부 /' 아래 칸에 '한부모가족' 처럼 두 칸에 나눠 적은 말을 양쪽 모두 온전한 말로 만든다."""
    for up, down in zip(rows, rows[1:]):
        for j, c in enumerate(up):
            if c and c.rstrip().endswith("/") and down[j] and not re.search(r"\d,\d{3}", down[j]):
                up[j] = down[j] = f"{c.rstrip()} {down[j].strip()}"
    return rows


def hangul_blocks(path):
    """(차례대로 읽은 글과 표, 읽지 못한 이유)"""
    if path.read_bytes()[:2] == b"PK":                # 확장자와 실제 형식이 다른 파일이 있다
        z = zipfile.ZipFile(path)
        if sum(i.file_size for i in z.infolist()) > 150 * 2 ** 20:
            return [], "한글 파일이 너무 큽니다"
        names = sorted((n for n in z.namelist() if re.fullmatch(r"Contents/section\d+\.xml", n)), key=lambda n: int(re.search(r"\d+", n)[0]))
        blocks = [b for n in names for b in hwpx_blocks(ET.fromstring(z.read(n)))]
    else:
        sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
        import olefile
        with olefile.OleFileIO(str(path)) as o:
            flag, = struct.unpack_from("<I", o.openstream("FileHeader").read(), 36)
            if flag & 2 or flag & 4:                  # 암호, 배포용 문서
                return [], "잠긴 한글 파일이라 읽을 수 없습니다"
            blocks = []
            for n in sorted((d for d in o.listdir() if d[0] == "BodyText"), key=lambda d: int(re.search(r"\d+", d[1])[0])):
                raw = o.openstream(n).read()
                if flag & 1:
                    raw = zlib.decompressobj(-15).decompress(raw, 100 * 2 ** 20)
                blocks += hwp_blocks(raw)
    return blocks, ""


def read_hangul(path):
    blocks, note = hangul_blocks(path)
    if note:
        return [], note
    units, memo, above, found = [], {}, "", {}
    for kind, x in blocks:
        if kind == "글":
            above = (above + "\n" + x)[-300:]
            continue
        text = " ".join(c for r in x for c in r if c)
        read_areas(x, found)
        if len(x) > 1 and re.search("보증금|임대료|분양가|공급금액|공급가격|주택가격|전세금|전세가|전세임대", flat(text)):
            units += read_table(join_split(x), above, "", memo, True)
            above = ""
        else:
            above = (above + "\n" + text)[-300:] if len(text) < 200 else ""     # 제목이나 단위만 담은 작은 표
    return add_areas(merge(units), found), ""


def read(paths):
    lists = [p for p in paths if p.suffix == ".xlsx"]
    notes = []
    papers = []
    for source, group, fn in (("주택목록", lists, read_xlsx), ("공고문", [p for p in paths if p.suffix == ".pdf"], read_pdf),
                              ("한글 공고문", [p for p in paths if p.suffix in (".hwp", ".hwpx")], read_hangul)):
        got = []
        for p in group:
            try:
                u, note = fn(p)
            except Exception as e:
                u, note = [], f"{type(e).__name__}: {e}"[:150]
            got += u
            if note:
                notes.append(note)
        if got:
            papers.append({"units": got[:600], "from": source, "note": ""})
            if source == "주택목록":                    # 호수별 목록이 있으면 그것이 가장 정확하다
                break
    if papers:                                        # PDF 와 한글 중 주택형, 줄 수를 더 많이 읽은 쪽. 같으면 PDF
        return max(papers, key=lambda p: (len({u["type"] for u in p["units"]}), len(p["units"])))
    return {"units": [], "from": "", "note": "; ".join(notes)}


# ---------- 일정 ----------

_Y = r"(?:(20\d\d)|[’‘'`´](\d\d))\s*[.년]\s*"
_MD = r"(\d{1,2})\s*[.월]\s*(\d{1,2})(?!\d)(?>\s*[.일]?)"
_WEEK = r"(?>(?:\s*\(\s*[월화수목금토일]\s*\))?)(?>(?:\s*\d{1,2}(?::\d\d|시))?)"
DAY = _Y + _MD + _WEEK


def _iso(y4, y2, m, d):
    try:
        return date(int(y4 or 2000 + int(y2)), int(m), int(d)).isoformat()
    except ValueError:
        return None


def dates(text, posted=None, end=None):
    """공고문 글 → {start, end, result, paper}. 이름표 바로 뒤에 적힌 날짜만 쓰고, 순서가 맞지 않으면 버린다.
    end: 이미 아는 접수 마감일. 발표일은 반드시 그 뒤여야 한다."""
    t, out = re.sub(r"\s+", " ", text), {}
    posted = posted or "2000-01-01"
    later = lambda a, days: (date.fromisoformat(a) + timedelta(days)).isoformat()
    # '구분 청약신청 당첨자 발표 … 일정 날짜 날짜 …' 처럼 제목 줄과 날짜 줄이 나란한 표
    row = {}
    for m in re.finditer(r"구\s?분\s([^0-9]{8,140}?)\s일\s?정\s((?:" + DAY + r"\s*){2,8})", t):
        names = re.findall(r"모집\s?공고일|청약\s?신청|접수일|당첨자\s?발표일?|서류\s?접수|계약\s?체결일?", re.sub(r"입주자모집공고일", "모집공고일", m[1]))
        days = [_iso(*x) for x in re.findall(DAY, m[2])]
        if len(names) == len(days):
            for k, v in zip(names, days):
                k = re.sub(r"\s", "", k)
                key = "result" if "당첨자" in k else "start" if k in ("청약신청", "접수일") else None
                if key and v:
                    row.setdefault(key, v)
    found = []
    for m in re.finditer(r"(?<!서류)(?<!서류 )(?:신청\s?접수|청약\s?접수|접수\s?기간|청약\s?신청)[^0-9’‘'`´~]{0,25}" + DAY
                         + r"(?:\s*~\s*(?:" + _Y + ")?" + _MD + ")?", t[:9000]):
        a = _iso(*m.groups()[:4])
        y4, y2, mo, d = m.groups()[4:]
        b = a if not mo else _iso(y4, y2, mo, d) if y4 or y2 else a and _iso(a[:4], None, mo, d)
        if a and b and a >= posted and a <= b <= later(a, 45):
            found.append((a, b, bool(mo) or "기간" in m[0]))
    if any(x[2] for x in found):
        found = [x for x in found if x[2]]
    if found:
        first = found[0][0]
        near = [x for x in found if x[0] <= later(first, 30)]
        out["start"], out["end"] = min(x[0] for x in near), max(x[1] for x in near)
    elif row.get("start", "") >= posted:
        out["start"] = out["end"] = row["start"]
    base = end or out.get("end") or posted

    def after(pat, stop):
        for m in re.finditer(pat + r"([^0-9~]{0,60}?)" + DAY + r"(?!\s*~)", t):
            v = _iso(*m.groups()[-4:])
            if v and base < v <= later(base, 400) and not re.search(stop, m.group(m.lastindex - 4 if m.lastindex else 1) or ""):
                return v
    m = re.search(r"당첨자\s?발표\s?(\d{1,2})일\s?전인?\s?" + DAY, t)
    told = _iso(*m.groups()[1:]) if m else None
    told = later(told, int(m[1])) if told else None
    got = told if told and told > base else row.get("result") if row.get("result", "") > base else None
    out["result"] = got or after(r"최종\s?대상자\s?발표일", "계약|서류") or after(r"당첨자\s?(?:\([^)]{1,12}\)\s?)?(?:최종\s?)?발표일?", "계약|서류|공고|입주")
    out["paper"] = after(r"서류\s?(?:심사|제출)\s?대상자\s?발표일?", "계약|제출|공고|당첨")
    if out["paper"] and out["result"] and out["paper"] > out["result"]:
        out["paper"] = None
    for m in re.finditer(r"심사서류\s?제출\s?(?:기간)?\s?:?\s?" + DAY + r"\s*~\s*(?:" + _Y + ")?" + _MD, t):
        a = _iso(*m.groups()[:4])
        y4, y2, mo, d = m.groups()[4:]
        b = _iso(y4, y2, mo, d) if y4 or y2 else a and _iso(a[:4], None, mo, d)
        if a and b and (out["paper"] or base) <= a <= b <= later(a, 45):
            out["submit"] = [a, b]
            break
    m = re.search(r"공급대상\s?주택\s?:?\s?총\s?([\d,]+)\s?(호|세대)", t)
    if m:
        out["total"] = f"총 {m[1]}{m[2]}"
    steps = {}                                      # '1순위 접수기간 ’27.01.14.(목) ~01.15.(금) 2순위 접수기간 …'
    for m in re.finditer(r"([1-4])(?:\s?[・·,~∼]\s?([1-4]))?\s?순위\s?접수\s?기간\s?" + DAY + r"(?:\s*~\s*(?:" + _Y + ")?" + _MD + ")?", t):
        a = _iso(*m.groups()[2:6])
        y4, y2, mo, d = m.groups()[6:]
        b = a if not mo else _iso(y4, y2, mo, d) if y4 or y2 else a and _iso(a[:4], None, mo, d)
        if a and b and posted <= a <= b <= later(a, 45):
            steps.setdefault(m[1] + ("·" + m[2] if m[2] else "") + "순위", [a, b])
    if len(steps) > 1:
        out["steps"] = [[k, *v] for k, v in steps.items()]
    return {k: v for k, v in out.items() if v}


def paper_text(paths):
    out = ""
    for p in sorted(paths, key=lambda p: p.suffix != ".pdf"):
        if len(out) > 2000:
            break
        try:
            if p.suffix == ".pdf":
                sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
                import pypdfium2
                d = pypdfium2.PdfDocument(str(p))
                out += "\n".join(d[i].get_textpage().get_text_range() for i in range(min(len(d), 60)))
                d.close()
            elif p.suffix in (".hwp", ".hwpx"):
                for k, x in hangul_blocks(p)[0]:
                    out += "\n" + (x if k == "글" else "\n".join(" ".join(tidy(c) for c in r if c) for r in x))
        except Exception:
            continue
    return out


# ---------- 소득·자산 기준 ----------

# 공고문 소득표의 100% 금액(가구원 1~6인, 원). 해마다 바뀌므로 새 기준이 나오면 줄을 더한다.
BASES = {"도시근로자 월평균소득": [(3813363, 5866270, 8168429, 8802202, 9326985, 9906263)],
         "기준 중위소득": [(2564238, 4199292, 5359036, 6494738, 7556719, 8555952)]}


def limits(text):
    """공고문 글 → {income: {기준이름: {가구원수: [[비율, 원], …]}}, asset: [만원…], car: [만원…]}.
    표 모양이 기관마다 달라 칸을 짚지 않고, '기준액 × 5% 단위 비율'과 원 단위까지 맞는 금액만 쓴다."""
    t = re.sub(r"\s+", " ", text)
    seen = {int(x.replace(",", "")) for x in re.findall(r"(?<![\d,.])\d{1,2},\d{3},\d{3}(?![\d,])", t)}
    income, free = {}, False
    for name, years in BASES.items():
        best = {}
        for base in years:
            got = {}
            for i, b in enumerate(base):
                hit = [[p, round(b * p / 100)] for p in range(30, 205, 5) if any(v in seen for v in range(int(b * p / 100) - 1, int(b * p / 100) + 3))]
                if hit:
                    got[str(i + 1)] = hit
            if len(got) >= 3 and sum(map(len, got.values())) > sum(map(len, best.values())):      # 한두 칸만 맞으면 우연일 수 있다
                best = got
        if best:
            income[name] = best

    def won(pat, lo, hi):
        out = set()
        for m in re.finditer(pat + r"[^\d]{0,40}?(\d{1,3}(?:,\d{3})+|\d \d,\d{3})\)?\s?(만\s?)?원", t):
            v = int(re.sub(r"\D", "", m[1])) / (1 if m[2] else 10000)
            if lo <= v <= hi:
                out.add(round(v))
        return sorted(out)
    # '소득·자산을 보지 않는' 자격완화 공고
    if re.search(r"소득\s?기준\s?\(\s?적용\s?배제|소득\W{0,2}자산의\s?자격\s?제한이\s?없", t):
        income, free = {}, True
    band = re.search(r"자산기준[^.※]{0,90}?(\d{3}) (\d{3}) 단위 ?: ?백만원", t)          # 청년안심주택: '251 345 단위 : 백만원'
    out = {"income": income, "asset": [int(x) * 100 for x in band.groups()] if band else won(r"총\s?자산(?:\s?가액)?", 5000, 100000), "car": won(r"자동차(?:\s?가액)?", 2000, 9000)}
    if free:
        out["asset"] = []
    return {k: v for k, v in {**out, "free": free}.items() if v}


# 공고문 주소표에서 단지 이름과 주소 사이에 끼는 글자
_GAP = re.compile(r"(?:\([^()]{1,25}\)?|_?\s*서울리츠\s?\d*호|서울주택도시개발공사|SH공사|(?:서울|부산|대구|인천|대전|울산)(?:특별|광역)시|경기도|[\s*·:|(-])+$")
_ROAD = re.compile(r"((?:[가-힣]{2,6}(?:특별시|광역시|특별자치시|특별자치도|도)\s)?(?:[가-힣]{2,4}시\s)?(?:[가-힣]{1,5}[구군]\s)?)([가-힣][가-힣A-Za-z0-9·]*?(?:로|길)(?:\d+[가-힣]?길)?)\s?(\d{1,4}(?:-\d{1,3})?)(?![\d,.]|\s?(?:개|명|호선|층|년|월|일|회|%|배|순위|단계|만))")


def homes(text):
    """[[바로 앞에 적힌 이름(띄어쓰기 없이 뒤 30자), 주소]…]"""
    t, out = re.sub(r"[\s\ufffe\u00ad]+", " ", text), []
    for m in _ROAD.finditer(t):
        name = re.sub(r"\s", "", _GAP.sub("", t[max(0, m.start() - 90):m.start()]))[-30:]
        if len(name) > 2:
            out.append([name, re.sub(r"^(\S+ )\1", r"\1", f"{m[1]}{m[2]} {m[3]}")])
    return out[:1500]


def facts(text):
    return {"limits": limits(text), "homes": homes(text)}


# ---------- 임대 신청현황표 ----------

def _num(x):
    m = re.fullmatch(r"([\d,]+(?:\.\d+)?)(?:[:대]1|%|명|건|세대|호)?", flat(x))
    return float(m[1].replace(",", "")) if m and m[1].strip(",") else 0.0 if flat(x) == "-" else None


_RATE = re.compile(r"(?:세부)?(?:경쟁|청약)[률율].{0,6}")


def _same(ratio, cell):
    """ratio 를 표에 적힌 자릿수로 줄이면 cell 이 되는지. '%' 로 적힌 표도 있다."""
    goal, digits = _num(cell), len(m[1]) if (m := re.search(r"\.(\d+)", flat(cell))) else 0
    slack = lambda d: .51 * 10 ** -min(d, 3) + .002 * goal
    return abs(ratio - goal) <= slack(digits) or abs(ratio * 100 - goal) <= slack(digits)


def rates(rows):
    """[{type, area, count, applied}]. 신청 ÷ 모집이 표의 경쟁률과 같은 줄만 읽어 칸을 잘못 짚는 일을 막는다."""
    rows = [r for r in rows if any(flat(c) for c in r)]
    top = next((i for i, r in enumerate(rows) if any(_RATE.fullmatch(flat(c)) for c in r)), None)
    if top is None:
        return []
    w = max(map(len, rows))
    rows = [list(r) + [""] * (w - len(r)) for r in rows]
    first = next((i for i in range(top + 1, len(rows)) if sum(_num(c) is not None for c in rows[i]) >= 3), len(rows))
    rate = next((j for j in range(w) if any(_RATE.fullmatch(flat(r[j])) for r in rows[top:first])), None)
    if rate is None:
        return []
    head = ["".join(flat(r[j]) for r in rows[:first]) for j in range(w)]
    names = [j for j in range(rate) if re.search("형별|주택형|타입|^형|면적", head[j])]
    skip = {*names, *(j for j in range(rate) if re.search("순번|번호|일자|접수일", head[j]))}
    out, total, last = [], None, ""
    for r in rows[first:]:
        if names and flat(r[names[0]]):
            last = tidy(r[names[0]])
        if not _num(r[rate]):
            continue
        v = [x for j in range(rate) if j not in skip and (x := _num(r[j])) and x % 1 == 0]
        pair = next(((a, b) for i, a in enumerate(v) for b in v[i + 1:] if _same(b / a, r[rate])), None)
        if not pair:
            continue
        u = {"type": last, "area": type_area(last) if last else None, "count": int(pair[0]), "applied": int(pair[1])}
        if any(re.fullmatch(r".{0,12}?(합|총|소)?계", flat(c)) for c in r[:rate] if c and _num(c) is None):
            total = total or u
        else:
            out.append(u)
    return out or ([{**total, "type": "전체", "area": None}] if total else [])


def read_rates(paths):
    out = []
    for p in paths:
        try:
            if p.suffix == ".xlsx":
                for rows in sheets(p):
                    out += rates(rows)
            else:
                sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
                import pdfplumber
                with pdfplumber.open(p) as f:
                    for pg in f.pages[:6]:
                        for t in pg.extract_tables():
                            out += rates(t)
        except Exception:
            continue
    return out[:200]


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    mode, args = (sys.argv[1], sys.argv[2:]) if sys.argv[1][:2] == "--" else ("", sys.argv[1:])
    if mode == "--dates":
        got = dates(paper_text([Path(a) for a in args[2:]]), *(a if a != "-" else None for a in args[:2]))
    elif mode == "--facts":
        got = facts(paper_text([Path(a) for a in args]))
    else:
        got = (read_rates if mode == "--rates" else read)([Path(a) for a in args])
    print(json.dumps(got, ensure_ascii=False))
