"""대량보유(일반)·최대주주변동 보고서 → 기업 페이지의 '최대주주 등 지분율' (현재 구성·추이·다른 주주)."""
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
    return [sorted(c[1], key=lambda f: f["rcept_no"]) for c in out]


def _daily(fs):
    """같은 날 보고서는 하나로: 0%(대표 보고자 교체·전량 이전)보다 남은 보유분, 그다음 담보까지 적힌 대량보유를 앞세운다."""
    days = {}
    for f in fs:
        rank = (f["group_pct_after"] > 0, f["form"] == "BULK_G", f["rcept_no"])
        if f["rcept_dt"] not in days or rank > days[f["rcept_dt"]][0]:
            days[f["rcept_dt"]] = (rank, f)
    return [days[d][1] for d in sorted(days)]


def _chain(fs):
    """한 묶음에서 대표 보고자 한 명의 보고서만 따라가고, 그 앞은 이전 대표 보고자로 잇는다.
    같은 편의 여러 사람이 서로 다른 범위로 보고하면 합계가 널뛰기 때문이다."""
    out = []
    while fs:
        by = {}
        for f in fs:
            r = f.get("reporter") or {}
            by.setdefault(re.sub(r"\D", "", r.get("id") or "") or _name(r.get("name") or f.get("filer")), []).append(f)
        last = {k: _daily(v)[-1] for k, v in by.items()}
        top = max(f["group_pct_after"] for f in last.values())
        # 가장 최근 보고자, 단 일부만 보고한 사람(가장 큰 보고의 70% 미만)은 제외
        lead = max((k for k in by if last[k]["group_pct_after"] >= top * 0.7), key=lambda k: last[k]["rcept_no"])
        out += by[lead]
        first = min(f["rcept_dt"] for f in by[lead])
        fs = [f for f in fs if f["rcept_dt"] < first]
    return _daily(out)


def _moved(before, after, min_pct=1):
    """구성원 사이에 지분이 옮겨 갔으면(한쪽 -1%p, 다른 쪽 +1%p 이상: 증여·승계) [[이름, 전, 후]]. 합계는 그대로일 수 있다."""
    b, a = ({i or _name(n): (_name(n), p) for n, i, _, p in f["holders"]} for f in (before, after))
    rows = [[(a.get(k) or b[k])[0], b.get(k, (0, 0))[1], a.get(k, (0, 0))[1]] for k in {**b, **a}]
    rows = [r for r in rows if abs(r[2] - r[1]) >= min_pct]
    return sorted(rows, key=lambda r: r[2] - r[1]) if min((r[2] - r[1] for r in rows), default=0) < 0 < max(
        (r[2] - r[1] for r in rows), default=0) else []


def ownership(filings, txs):
    """한 종목의 공시 → dict(cur, hist, others). 보고서가 없으면 None."""
    fs = [f for f in filings if f["form"] in ("BULK_G", "MAJOR") and not f.get("external")
          and f.get("group_pct_after") is not None and "holders" in f
          # 최대주주가 바뀐 변동신고서는 옛·새 주주 명세가 한 표에 섞여 합계와 어긋난다: 대량보유 보고서만 쓴다
          and (f["form"] == "BULK_G" or abs(sum(h[3] for h in f["holders"]) - f["group_pct_after"]) <= 0.5)]
    if not fs:
        return None
    groups = sorted((_chain(c) for c in _clusters(fs)), key=lambda c: c[-1]["group_pct_after"], reverse=True)
    main = groups[0]
    why = {}
    for t in txs:
        if t["form"] == "MAJOR" and t.get("reason"):
            why.setdefault(t["rcept_no"], {})[t["reason"]] = 1
    hist, last, before = [], None, None
    for f in main:
        point = (f["group_pct_after"], f.get("contract_pct"))
        moved = _moved(before, f) if before else []
        before = f
        if last and point[0] == last[0] and point[1] in (None, last[1]) and not moved:
            continue
        last = (point[0], last[1] if last and point[1] is None else point[1])
        reason = f.get("change_method") or f.get("reason_text") or ", ".join(why.get(f["rcept_no"], ()))
        reason = " / ".join(dict.fromkeys(_name(reason).split(" / ")))
        hist.append([f["rcept_dt"], *point, f["rcept_no"], reason[:120], moved])
    cur = main[-1]
    contract = next(((f["contract_pct"], f["rcept_dt"]) for f in reversed(main) if f.get("contract_pct") is not None), (None, None))
    return dict(
        cur=dict(rdt=cur["rcept_dt"], rno=cur["rcept_no"], pct=cur["group_pct_after"], contract=contract[0], cdt=contract[1],
                 holders=sorted(([_name(n), r, p] for n, _, r, p in cur["holders"] if p), key=lambda h: -h[2])),
        hist=hist,
        others=[[_name((c[-1].get("reporter") or {}).get("name") or c[-1].get("filer")).split(" 위 대리인")[0],
                 c[-1]["rcept_dt"], c[-1]["group_pct_after"], c[-1]["rcept_no"]]
                for c in groups[1:] if c[-1]["group_pct_after"] > 0])
