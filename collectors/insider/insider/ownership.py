"""대량보유(일반)·최대주주변동 보고서 → 기업 페이지의 '최대주주 등 지분율' (현재 구성)."""
import re


def _name(s):
    s = re.sub(r"&cr;|\s+", " ", s or "").strip()
    return s.replace(" ", "") if re.fullmatch(r"(?:[가-힣] )+[가-힣]", s) else s   # '정 몽 윤' → '정몽윤'


def _clusters(fs):
    """보유자가 한 명이라도 겹치는 보고서끼리 묶는다: 대표 보고자가 바뀌어도 같은 최대주주 측으로 이어진다."""
    out = []   # [(보유자 키 집합, 보고서들)]
    for f in fs:
        keys = {k for n, i, _, _ in f["holders"] for k in (i, _name(n)) if k}
        keys |= {_name((f.get("reporter") or {}).get("name") or f.get("filer"))}
        hit = [c for c in out if c[0] & keys]
        out = [c for c in out if not c[0] & keys]
        out.append((keys.union(*(c[0] for c in hit)), [x for c in hit for x in c[1]] + [f]))
    return [c[1] for c in out]


def _latest(fs):
    """한 묶음의 현재 보고서: 가장 최근 대표 보고자의 마지막 보고서.
    같은 편이라도 일부만 보고한 사람(가장 큰 보고의 70% 미만, 지분을 넘기고 0%가 된 사람 포함)은 제외한다."""
    last = {}
    for f in sorted(fs, key=lambda f: (f["rcept_dt"], f["form"] == "BULK_G", f["rcept_no"])):   # 같은 날이면 대량보유를 앞세운다
        r = f.get("reporter") or {}
        last[re.sub(r"\D", "", r.get("id") or "") or _name(r.get("name") or f.get("filer"))] = f
    top = max(f["group_pct_after"] for f in last.values())
    return max((f for f in last.values() if f["group_pct_after"] >= top * 0.7), key=lambda f: f["rcept_no"])


def ownership(filings):
    """한 종목의 공시 → dict(cur=가장 최근 구성). 보고서가 없으면 None."""
    fs = [f for f in filings if f["form"] in ("BULK_G", "MAJOR") and not f.get("external")
          and f.get("group_pct_after") is not None and "holders" in f
          # 최대주주가 바뀐 변동신고서는 옛·새 주주 명세가 한 표에 섞여 합계와 어긋난다: 대량보유 보고서만 쓴다
          and (f["form"] == "BULK_G" or abs(sum(h[3] for h in f["holders"]) - f["group_pct_after"]) <= 0.5)]
    if not fs:
        return None
    cur = max((_latest(c) for c in _clusters(fs)), key=lambda f: f["group_pct_after"])   # 지분이 가장 큰 쪽
    return dict(cur=dict(
        rdt=cur["rcept_dt"], rno=cur["rcept_no"], pct=cur["group_pct_after"],
        holders=sorted(([_name(n), r, p] for n, _, r, p in cur["holders"] if p), key=lambda h: -h[2])))
