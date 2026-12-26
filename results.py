"""공공임대의 과거 경쟁률. LH·SH 가 공식 게시판에 올린 '신청현황·접수 결과·최종 경쟁률'을 모은다.

SH 는 게시글 본문의 총 경쟁률을, LH 는 첨부 파일(PDF·엑셀)의 표를 읽는다.
LH 표는 모집 수와 신청 수를 나눈 값이 표에 적힌 경쟁률과 맞는 줄만 쓴다(readdoc.py 의 rates).
"""
import json
import re
import subprocess
import sys
import time
import urllib.parse
from datetime import date, timedelta
from pathlib import Path

import collector as c
import docs
import news
import regions

SH = "https://www.i-sh.co.kr/app/lay2/program/S48T1581C563/www/brd/m_247/"
AN = "https://apply.lh.or.kr/lhapply/apply/noti/an/"
IS = re.compile(r"경쟁률|신청\s?현황|접수\s?(?:결과|현황)")
NOT = re.compile(r"(?<!·)1순위|1·2순위|분양주택|공공분양|오피스텔|상가|용지|특별공급|자립준비청년")
OFFICE = {"인천": "인천", "경기": "경기", "서울": "서울", "전북": "전북", "충북": "충북", "강원": "강원", "제주": "제주", "경남": "경남", "광주전남": "광주·전남"}


def kind(text):
    """임대 유형. 같은 유형끼리만 경쟁률을 견준다."""
    t = re.sub(r"\s", "", text)
    if "미리내" in t:
        return "미리내집(아파트)" if "장기전세" in t else "미리내집(매입)"
    if re.search(r"안심주택|역세권청년주택", t):
        return "청년안심주택"
    if re.search(r"국민\(매입\)", t):
        return "국민임대"
    for k in ("장기전세", "행복주택", "통합공공임대", "국민임대", "영구임대", "전세임대"):
        if k in t:
            return k
    if "매입임대" in t:
        return "신혼 매입임대" if re.search("신혼|신생아", t) else "청년 매입임대" if "청년" in t else None
    return None


def _item(source, key, title, posted, url, sub="", office=""):
    where = dict(news.regions(title, ""))
    sido = "서울" if source == "sh" else next(iter(where)) if len(where) == 1 else \
        next((v for k, v in OFFICE.items() if k in office), None)
    towns = sorted({x.split()[0] for x in where.get(sido, ())} | {x.split()[0] for x in news.nearby(sido, title)} if source != "sh" else set())
    return {"id": f"{source}:{key}", "title": title, "posted": posted, "url": url, "type": kind(title) or kind(sub), "sido": sido, "cities": towns}


def sh_list(pages=3):
    out, n = {}, 0
    for word in ("경쟁률", "접수 결과", "접수결과"):
        for p in range(1, pages + 1 if word == "경쟁률" else 2):
            for r, x in c.rows(c.fetch(f"{SH}list.do?" + urllib.parse.urlencode({"multi_itm_seq": 2, "srchTp": 0, "srchWord": word, "page": p}))):
                m = re.search(r"getDetailView\('(\d+)'\)", r)
                if m:
                    n += 1
                    if IS.search(x[1]) and not NOT.search(x[1]):
                        i = _item("sh", m[1], x[1], c.day(x[3]), f"{SH}view.do?seq={m[1]}&multi_itm_seq=2")
                        out[i["id"]] = i
    return c.need(list(out.values()), n, "SH 경쟁률")


def lh_list(days=30):
    """게시일을 30일씩 끊어 읽는다(한 번에 50건까지만 나온다)."""
    out, n, today = {}, 0, date.today()
    for back in range(0, days, 30):
        for word in ("신청현황", "접수결과", "접수 결과", "접수현황"):
            time.sleep(.3)
            h = c.fetch(AN + "list.do", {"mi": "1079", "srchNm": word, "bbsTl": word, "listCo": 50, "srchY": "Y", "srchRes": "Y", "indVal": "N", "currPage": 1,
                                         "startDt": today - timedelta(back + 30), "endDt": today - timedelta(back)})
            n += "bbs_srch" in h
            for r, x in c.rows(h):
                m = re.search(r'data-id1="(\d+)" data-id2="(\w+)"', r)
                if m and len(x) > 6 and IS.search(x[3]) and not NOT.search(x[2] + x[3]):
                    i = _item("lh", m[1], x[3], c.day(x[-2]), f"{AN}view.do?mi=1079&bbsSn={m[1]}&ccrCnntSysDsCd={m[2]}", x[2], x[4])
                    out[i["id"]] = i
    return c.need(list(out.values()), n, "LH 신청현황")


def sh_body(t):
    """'최종 경쟁률 : 42.2 : 1 (1,484세대 공급, 총 62,635명 신청)' → [{rate, count, applied}]. 세대나 신청 수는 없을 수 있다."""
    t, out = re.sub(r"\s+", " ", t.replace("|", " ")), []
    whole = lambda m: int(m[1].replace(",", "")) if m else None
    for m in re.finditer(r"경쟁률[^0-9]{0,12}([\d,]+(?:\.\d+)?)\s*(?::|대)\s*1(?!\d)(?:\s*\(([^)]{3,60})\))?", t):
        rate, more = float(m[1].replace(",", "")), m[2] or ""
        count, applied = whole(re.search(r"([\d,]+)\s*(?:세대|호|가구)", more)), whole(re.search(r"([\d,]+)\s*(?:명|건)", more))
        if rate and not (count and applied and abs(applied / count - rate) > max(.05 * rate, .1)):
            out.append({"type": "전체", "area": None, "count": count, "applied": applied, "rate": rate})
    return out


def read(item, tmp):
    """게시물 하나 → 주택형별 [{type, area, count, applied}]. 읽지 못하면 []."""
    h = c.fetch(item["url"])
    if item["id"].startswith("sh"):
        return sh_body(c.piped(h))
    paths = []
    for k, (a, name) in enumerate(re.findall(r'lhFile\.do\?fileid=(\d+)"[^>]*>([^<]+)', h)[:3]):
        m = re.search(r"\.(pdf|xlsx)\s*$", name, re.I)
        if m:
            path = Path(tmp) / f"r{item['id'].split(':')[1]}_{k}.{m[1].lower()}"
            docs.download({"url": f"https://apply.lh.or.kr/lhapply/lhFile.do?fileid={a}", "ext": m[1].lower()}, path)
            paths.append(path)
    try:
        return docs.isolated("--rates", paths) or [] if paths else []
    finally:
        for p in paths:
            p.unlink(missing_ok=True)
