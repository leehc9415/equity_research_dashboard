"""스탁이지 스크리너 결과 ↔ 우리 차트 셋업 교차검증.

두 단계로 나뉜다. 계산은 DB 가 있는 PC 한 곳에서만 하고(run_daily.bat), 클라우드 xval 스킬은 파일만 비교한다.
  python tools/xval_setups.py compute [YYYY-MM-DD]     PC: DB 로 판정 (날짜 생략 = 최신 키움 종가일)
  python tools/xval_setups.py compare data/xval/stockeasy/<날짜>.json    DB 없이 PC 판정과 스탁이지 화면 대조
  python tools/xval_setups.py trim                       PC: compute 뒤에 돌아 report 가 있는 날짜의 ours 를 스탁이지·우리 종목만 남게 줄인다
xval 폴더 = $STOCKDB_DATA/xval (없으면 collectors/stockdb/data/xval).

compute 출력  xval/ours/<날짜>.json       — 그날 전 종목 셋업 판정과 탈락 이유 (시총·거래대금 필터 없이 전체)
              xval/features/<날짜>.csv.gz — 그날 전 종목 판정용 수치 (누적 학습용, tools/xval_fit.py 가 읽음)
compare 입력  xval/stockeasy/<날짜>.json  — 스탁이지 스크리너 프리셋별 종목 (code 포함) + 위 ours
        출력  xval/report/<날짜>.md       — 일치/누락/추가 종목과 누락 이유
              xval/log.csv                — 날짜·셋업·종목별 누적 기록 (같은 날짜를 다시 돌리면 덮어씀)

비교 대상: 강세 선두↔lead, 추세 시작↔trend, 돌파 대기↔vcp, 컵위드핸들↔cup, HTF 급등 깃발↔htf, IPO 셋업↔ipo
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

# compare(클라우드)는 pandas·numpy 만 쓴다. duckdb·셋업 규칙(src)은 compute(PC)에서만 불러온다.
S = None
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # PYTHONPATH 없이도 src 를 찾게
DATA_DIR = Path(os.environ.get("STOCKDB_DATA") or Path(__file__).resolve().parents[1] / "data")

MAP = {"강세 선두": "lead", "추세 시작": "trend", "돌파 대기": "vcp", "컵위드핸들": "cup", "HTF 급등 깃발": "htf", "IPO 셋업": "ipo"}
NAME = {v: k for k, v in MAP.items()}
XV = DATA_DIR / "xval"


def cup_diag(hi, lo, c, t, dates=None):
    """setup_export._cup_eval(컵 v3)의 탈락 이유 (통과면 None)."""
    return S._cup_eval(hi, lo, c, t, dates)[1]


def cup_candidates(hi, lo, c, t):
    """느슨한 컵 후보: 1~60일 전 확정 스윙 고점 각각을 피봇으로 보고, 가장 가까운 유효 왼쪽 고점과 짝지은 지표.
    (규칙 학습용 — 조건 없이 수치만 기록)"""
    w0 = max(0, t - 380)
    sw = [(k, i + w0, p) for k, i, p in S._swings(hi[w0:t + 1], lo[w0:t + 1])]
    out = []
    for _, ip, pivot in [x for x in sw if x[0] == "H" and t - 60 <= x[1] <= t - 1]:
        hl = lo[ip + 1:t + 1].min()
        for _, il, lip in reversed([x for x in sw if x[0] == "H" and x[1] < ip]):
            if ip - il < 35:
                continue
            if ip - il > 325:
                break
            if lip < hi[max(0, il - 20):il].max(initial=0):
                continue
            ib = il + int(np.argmin(lo[il:ip + 1]))
            bottom = lo[ib]
            depth = 1 - bottom / lip
            if not (0.05 <= depth <= 0.5 and ib - il >= 5 and ip - ib >= 5):
                continue
            out.append({"age": int(t - ip), "pivot": float(pivot), "gap": round(float(c[t] / pivot - 1), 4),
                        "brk": round(float(hi[ip + 1:t + 1].max() / pivot - 1), 4), "hd": round(float(1 - hl / pivot), 4),
                        "depth": round(float(depth), 4), "rec": round(float(c[t] / lip), 4), "lip": float(lip),
                        "pocket": round(float(hi[ib:ip + 1].max() / pivot), 4), "weeks": round((ip - il) / 5, 1),
                        "hlow_pos": round(float((hl - bottom) / (lip - bottom)), 3) if lip > bottom else None})
            break
    return out


def evaluate(con, day: str) -> dict:
    con.execute("SET enable_progress_bar=false")
    d = pd.Timestamp(day).date()
    px = con.execute("""
        SELECT p.symbol_id code, p.date, p.open, p.high, p.low, p.close,
               CASE WHEN p.volume > 0 THEN p.volume / p.adj_factor ELSE 0 END vol, p.value, p.mcap
        FROM v_prices_adj p JOIN v_rs_universe u USING (symbol_id)
        WHERE p.date <= ? AND p.close > 0 AND p.source = 'kiwoom'
        ORDER BY 1, 2""", [d]).df()
    px["date"] = pd.to_datetime(px["date"]).dt.date
    first = px.groupby("code")["date"].min()
    db0 = first.min()
    rs = con.execute("SELECT symbol_id code, rs, rs_1m, rs_3m, rs_6m, rs_12m FROM rs_daily WHERE date = ?", [d]).df().set_index("code")
    names = dict(con.execute("SELECT id, name FROM symbols").fetchall())
    noreit = S.trend_excluded(con)
    out = {}
    for code, g in px.groupby("code", sort=False):
        if g["date"].iloc[-1] != d or len(g) < 6:
            continue
        o, h, l, c = (g[k].to_numpy(float) for k in ("open", "high", "low", "close"))
        v, val, mc = (g[k].to_numpy(float) for k in ("vol", "value", "mcap"))
        t = len(c) - 1
        R = float(rs.at[code, "rs"]) if code in rs.index and pd.notna(rs.at[code, "rs"]) else np.nan
        R1 = float(rs.at[code, "rs_1m"]) if code in rs.index and pd.notna(rs.at[code, "rs_1m"]) else np.nan
        ma50, ma150, ma200 = S._ma(c, 50)[t], S._ma(c, 150)[t], S._ma(c, 200)[t]
        ma200_1m = S._ma(c, 200)[t - 21] if t >= 221 else np.nan
        l52 = l[max(0, t - 249):t + 1].min()
        h52p = h[max(0, t - 250):t].max() if t >= 1 else np.nan
        h52 = h52p  # 52주 고가 = 전일까지 (스탁이지 '52주 최고가 대비' 정의, setup_export 와 같음, 2026-12-21)
        parts = {"상장 220일 이상": t >= 220, "종가>150일선": c[t] > ma150, "종가>200일선": c[t] > ma200, "150일선>200일선": ma150 > ma200,
                 "200일선 1개월 상승": ma200 > ma200_1m, "50일선>150·200일선": ma50 > ma150 and ma50 > ma200, "종가>50일선": c[t] > ma50,
                 "종가≥52주 저가×1.3": c[t] >= 1.3 * l52, "종가≥52주 고가×0.75": c[t] >= 0.75 * h52}
        mtt_px = all(parts.values())
        failed_px = [k for k, ok in parts.items() if not ok]
        mtt = mtt_px and R >= 70
        v50 = v[max(0, t - 50):t].mean() if t >= 20 else np.nan
        info = {"name": names.get(code, code), "close": c[t], "mcap": mc[t] / 1e8 if np.isfinite(mc[t]) else None,
                "v20": float(np.mean(val[max(0, t - 20):t])) / 1e8 if t else None, "rs": R, "rs1m": R1,
                "gap52": (c[t] / h52 - 1) * 100, "upl": (c[t] / l52 - 1) * 100}
        why = {}
        # lead
        f = failed_px + ([] if R >= 70 else [f"RS {R:.0f}<70"]) + ([] if R >= 78 else [f"RS {R:.0f}<78"]) \
            + ([] if R1 >= 78 else [f"RS1M {R1:.0f}<78"]) + ([] if c[t] >= 0.80 * h52 else [f"52주 고점 대비 {info['gap52']:.1f}% (<−20%)"])
        why["lead"] = f
        # trend (setup_export._trend v2 와 같은 정의, 2026-12-27)
        R3 = float(rs.at[code, "rs_3m"]) if code in rs.index and pd.notna(rs.at[code, "rs_3m"]) else np.nan
        why["trend"] = failed_px + ([] if t >= 249 else ["상장 250일 미만"]) \
            + ([] if R3 >= 80 else [f"RS3M {R3:.0f}<80"]) \
            + ([] if c[t] >= 0.80 * h52p else [f"전일까지 52주 고점 대비 {(c[t] / h52p - 1) * 100:.1f}% (<−20%)"]) \
            + ([] if 1.3 <= c[t] / l52 <= 2.5 else [f"52주 저점 대비 +{info['upl']:.0f}% (+30~150% 밖)"]) \
            + ([] if c[t] <= 1.35 * ma50 else [f"종가/50일선 {c[t] / ma50:.2f} (>1.35)"]) \
            + ([] if code not in noreit else ["리츠·외국주"])
        # vcp (이평 정배열 + 52주 고가×0.8, RS 조건 없음)
        ma_ok = t >= 220 and c[t] > ma50 and c[t] > ma150 and c[t] > ma200 and ma50 > ma150 and ma150 > ma200 and ma200 > ma200_1m
        vf = ([] if ma_ok else ["이평 정배열 아님"]) + ([] if c[t] >= 0.8 * h52 else [f"52주 고점 대비 {info['gap52']:.1f}% (<−20%)"])
        swing = S._swing_flags(h[max(0, t - 140):], l[max(0, t - 140):])
        o140 = max(0, t - 140)
        vc = S._vcp(h[o140:], l[o140:], c[o140:], v[o140:], t - o140, swing) if t >= 60 else None
        if not vf and not vc:
            vf.append("수축 패턴·거래량 수축 불충족")
        rc = S._rng_contract(h, l, c, t)
        if not rc <= 0.95:
            vf.append(f"고저폭 수축 {rc:.2f} (>0.95)")
        why["vcp"] = vf
        # cup
        cf = []
        if not R >= 65: cf.append(f"RS {R:.0f}<65")
        if not cf:
            r = cup_diag(h, l, c, t, g["date"].to_numpy())
            if r: cf.append(r)
        why["cup"] = cf
        # htf (setup_export._htf 와 같은 정의)
        hf = {}
        if t >= 70:
            W = 42; ip = t - W + 1 + int(np.argmax(h[t - W + 1:t + 1])); pk = h[ip]
            rr = (h - l) / c; vb = v[t - 59:t - 9].mean(); rb = rr[t - 69:t - 9].mean()
            hf = {"up": pk / l[t - W + 1:ip + 1].min() - 1, "pull": 1 - l[ip:t + 1].min() / pk, "age": t - ip,
                  "volc": v[t - 9:t + 1].mean() / vb if vb > 0 else np.nan, "rngc": rr[t - 9:t + 1].mean() / rb if rb > 0 else np.nan}
            why["htf"] = [x for x, ok in [(f"8주 상승률 {hf['up'] * 100:.0f}% (<50%)", hf["up"] >= 0.50), (f"고점 대비 {hf['pull'] * 100:.1f}% (>25%)", hf["pull"] <= 0.25),
                                         ("종가<50일선", c[t] > ma50),
                                         (f"거래량 수축 {hf['volc']:.2f} (>1.10)", hf["volc"] <= 1.10), (f"고저폭 수축 {hf['rngc']:.2f} (>1.40)", hf["rngc"] <= 1.40),
                                         (f"RS {R:.0f}<80", R >= 80), (f"52주 고점 대비 {info['gap52']:.1f}% (<−20%)", c[t] >= 0.8 * h52),
                                         ("1년 내 거래정지 이력", not (v[max(0, t - 249):t + 1] <= 0).any())] if not ok]
        else:
            why["htf"] = ["상장 70일 미만"]
        # ipo
        listed_new = first[code] > db0
        if not listed_new or t >= 250:
            why["ipo"] = ["상장 1년 초과 또는 DB 이전 상장"]
        else:
            why["ipo"] = [] if S._ipo(o[0], c, l, t, v) else ["첫날 시가 −15~0%·거래량 ≤20일 평균 0.6배·등락 ±4% 조건 불충족"]
        info["why"] = why
        pre = {s_: int(not why[s_]) for s_ in MAP.values()}  # 유동성 기준 적용 전 통과 여부
        for s_, (cap, vmin, *rest) in S.LIQ.items():  # 셋업 정의의 유동성 기준 (시총, 20일 대금, 당일 대금)
            if s_ not in why:  # 스탁이지 화면에 없는 대시보드 전용 셋업(포켓피봇 등)은 교차검증하지 않는다
                continue
            dmin = rest[0] if rest else 0
            if info["mcap"] is not None and info["mcap"] < cap:
                why[s_] = why[s_] + [f"시총 {info['mcap']:.0f}억<{cap}"]
            if info["v20"] is not None and info["v20"] < vmin:
                why[s_] = why[s_] + [f"거래대금 {info['v20']:.1f}억<{vmin}"]
            if dmin and val[t] / 1e8 < dmin:
                why[s_] = why[s_] + [f"당일 거래대금 {val[t] / 1e8:.1f}억<{dmin}"]
        g3 = lambda k: float(rs.at[code, k]) if code in rs.index and pd.notna(rs.at[code, k]) else np.nan
        v10 = v[max(0, t - 9):t + 1].mean()
        rng = (h - l) / c
        feat = {"code": code, "name": info["name"], "mcap": info["mcap"], "v20": info["v20"], "val0": val[t] / 1e8, "chg": c[t] / c[t - 1] - 1,
                "rs": R, "rs1m": R1, "rs3m": g3("rs_3m"), "rs6m": g3("rs_6m"), "rs12m": g3("rs_12m"),
                "g52": c[t] / h52, "upl": c[t] / l52, "bars": t + 1, "mtt_px": int(mtt_px),
                **{f"p_{i}": int(bool(ok)) for i, ok in enumerate(parts.values())},
                "c_ma50": c[t] / ma50 if ma50 else np.nan, "c_ma200": c[t] / ma200 if ma200 else np.nan,
                "r40": c[t] / c[t - 40] - 1 if t >= 40 else np.nan, "dd8w": 1 - c[t] / h[max(0, t - 39):t + 1].max(),
                "vol10_50": v10 / v50 if v50 else np.nan,
                "rng10_50": rng[max(0, t - 9):t + 1].mean() / rng[max(0, t - 49):t + 1].mean() if t >= 50 else np.nan,
                "vcp_ok": int(vc is not None), "vcp_last": (vc["depths"][-1] if vc else np.nan), "vcp_pgap": (vc["pgap"] if vc else np.nan),
                "htf_up": hf.get("up", np.nan), "htf_pull": hf.get("pull", np.nan), "htf_age": hf.get("age", np.nan),
                "htf_volc": hf.get("volc", np.nan), "htf_rngc": hf.get("rngc", np.nan),
                "ipo_days": t + 1 if listed_new else np.nan, "ipo_vsopen": c[t] / o[0] - 1 if listed_new else np.nan,
                **{f"is_{s}": int(not why[s]) for s in MAP.values()},
                **{f"liq_{s}": pre[s] for s in MAP.values()},
                "cup_cands": json.dumps(cup_candidates(h, l, c, t)) if t >= 120 and c[t] > ma200 else "[]"}
        info["feat"] = feat
        out[code] = info
    return out


def compute(day, db):
    global S
    import duckdb
    from src.dashboard import setup_export as S
    con = duckdb.connect(str(db), read_only=True)
    day = day or str(con.execute("SELECT max(date) FROM prices_daily WHERE source = 'kiwoom'").fetchone()[0])
    with np.errstate(invalid="ignore", divide="ignore"):   # 거래 없는 구간의 0/0 은 NaN 으로 둔다
        ev = evaluate(con, day)
    if not ev:
        raise SystemExit(f"DB에 {day} 키움 정규장 종가(source=kiwoom)가 없습니다 — 다른 소스(KRX·네이버)는 쓰지 않습니다.")
    (XV / "ours").mkdir(parents=True, exist_ok=True)
    (XV / "features").mkdir(parents=True, exist_ok=True)
    ours = {s: sorted(c for c, i in ev.items() if not i["why"][s]) for s in MAP.values()}
    pd.DataFrame([i["feat"] for i in ev.values()]).to_csv(XV / "features" / f"{day}.csv.gz", index=False)
    # detail 은 전 종목: compare 가 스탁이지에만 있는 종목의 탈락 이유를 DB 없이 읽는다
    json.dump({"date": day, "setups": ours, "detail": {c: {k: v for k, v in i.items() if k != "feat"} for c, i in ev.items()}},
              open(XV / "ours" / f"{day}.json", "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"), default=float)
    print(f"ours {day}: " + ", ".join(f"{s} {len(v)}" for s, v in ours.items()))


def compare(stockeasy_json):
    se = json.load(open(stockeasy_json, encoding="utf-8"))
    day = se["date"]
    f = XV / "ours" / f"{day}.json"
    if not f.exists():
        raise SystemExit(f"PC 판정 파일 {f} 이 없습니다 — PC 일일 작업(run_daily.bat)이 그날 돌지 않았거나 실패했습니다.")
    o = json.load(open(f, encoding="utf-8"))
    ours, ev = o["setups"], o["detail"]
    (XV / "report").mkdir(parents=True, exist_ok=True)
    fmt = lambda x: "–" if x is None or (isinstance(x, float) and not np.isfinite(x)) else f"{x:,.0f}"
    lines = [f"# 셋업 교차검증 {day}", "", "| 셋업 | 스탁이지 | 우리 | 일치 | 스탁이지만 | 우리만 | 재현율 |", "|---|---|---|---|---|---|---|"]
    detail, rows = [], []
    for kn, s in MAP.items():
        A = {r["code"] for r in se["presets"].get(kn, [])}
        B = set(ours[s])
        both, se_only, our_only = A & B, A - B, B - A
        rec = f"{len(both) / len(A) * 100:.0f}%" if A else "–"
        lines.append(f"| {kn} | {len(A)} | {len(B)} | {len(both)} | {len(se_only)} | {len(our_only)} | {rec} |")
        detail.append(f"\n## {kn} ({s})")
        if se_only:
            detail.append("**스탁이지에만 있음 — 우리 기준 탈락 이유**")
            for c in sorted(se_only):
                i = ev.get(c)
                detail.append(f"- {i['name'] if i else c} ({c}): " + ("; ".join(i["why"][s]) if i else "DB에 그날 데이터 없음"))
        if our_only:
            detail.append("**우리에만 있음** (시총·거래대금·RS·RS1M·52주 고점 대비)")
            for c in sorted(our_only, key=lambda c: -(ev[c]["mcap"] or 0)):
                i = ev[c]
                detail.append(f"- {i['name']} ({c}): {fmt(i['mcap'])}억 · {fmt(i['v20'])}억 · RS {fmt(i['rs'])} · {fmt(i['rs1m'])} · {i['gap52']:.1f}%")
        if both:
            detail.append("**일치**: " + ", ".join(ev[c]["name"] for c in sorted(both)))
        for c in sorted(A | B):
            i = ev.get(c, {})
            rows.append([day, kn, s, c, i.get("name", c), int(c in A), int(c in B),
                         "; ".join(i["why"][s]) if i and c in A - B else "",
                         round(i["mcap"]) if i.get("mcap") else "", round(i["v20"], 1) if i.get("v20") else "",
                         i.get("rs", ""), i.get("rs1m", "")])
    (XV / "report" / f"{day}.md").write_text("\n".join(lines + detail) + "\n", encoding="utf-8")
    log = XV / "log.csv"
    old = []
    if log.exists():
        with log.open(encoding="utf-8-sig") as f:
            old = [r for r in csv.reader(f)][1:]
        old = [r for r in old if r[0] != day]
    with log.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["date", "preset", "setup", "code", "name", "stockeasy", "ours", "why_missed", "mcap_eok", "value20_eok", "rs", "rs1m"])
        w.writerows(old + rows)
    print("\n".join(lines))


def trim():
    """비교(report)가 끝난 날짜의 ours 를 스탁이지·우리 종목 판정만 남게 줄인다. 전 종목 탈락 이유는 비교 때만 필요하다."""
    n = 0
    for f in sorted((XV / "ours").glob("*.json")):
        se = XV / "stockeasy" / f.name
        if not ((XV / "report" / f"{f.stem}.md").exists() and se.exists()):
            continue   # 아직 비교 전: 전 종목 그대로 둔다
        o = json.load(open(f, encoding="utf-8"))
        keep = {c for v in o["setups"].values() for c in v}
        keep |= {r["code"] for v in json.load(open(se, encoding="utf-8"))["presets"].values() for r in v}
        if len(o["detail"]) > len(keep):
            o["detail"] = {c: i for c, i in o["detail"].items() if c in keep}
            json.dump(o, open(f, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
            n += 1
    print(f"ours trim: {n}개 날짜 줄임")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("compute")
    c.add_argument("day", nargs="?")
    c.add_argument("--db", default=DATA_DIR / "market.duckdb")
    sub.add_parser("compare").add_argument("stockeasy_json")
    sub.add_parser("trim")
    a = ap.parse_args()
    if a.cmd == "compute":
        compute(a.day, a.db)
    elif a.cmd == "compare":
        compare(a.stockeasy_json)
    else:
        trim()


if __name__ == "__main__":
    main()
