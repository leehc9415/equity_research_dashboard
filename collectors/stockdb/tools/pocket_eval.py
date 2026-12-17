"""포켓피봇 검증: 전 기간 신호를 뽑아 '거래량 조건만 못 넘은 같은 자리'와 건별 매매 성과를 비교 (DB 읽기 전용).

    python tools/pocket_eval.py [--since 2017-01-01]
매매(건별, 겹침 허용): 신호일 종가 매수, 손절 −8%(갭이면 시가), 비용 왕복 0.3%, 최대 250거래일.
  A '10일선'  : 10일선 위반(종가 < 10일선, 다음 날 그날 저가 이탈)에 청산
  B '7주 규칙': 매수 후 35거래일 안에 10일선 위반이 나오면 그때부터 50일선 위반에 청산, 35일 동안 지켰으면 10일선 위반에 청산
출력: $STOCKDB_DATA/pocket/trades.csv
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.dashboard.setup_export import _ma, _pocket  # noqa: E402
from src.universe.config import DATA_DIR  # noqa: E402

SRC = "('marcap', 'naver', 'naver_fix', 'krx_cache', 'krx_daum', 'kiwoom')"  # setup_export 와 같은 소스
STOP, COST, MAXH = 0.08, 0.003, 250


def trade(o, h, l, c, ma10, ma50, e, rule):
    """e 일 종가 매수 → (수익률, 보유일, 청산 이유)."""
    buy, stop = c[e], c[e] * (1 - STOP)
    guide, pend = ma10, None  # pend = 위반 첫날(종가가 선 아래) 인덱스
    last = min(len(c) - 1, e + MAXH)
    for d in range(e + 1, last + 1):
        if l[d] <= stop:
            return min(o[d], stop) / buy - 1 - COST, d - e, "손절"
        if pend is not None and l[d] < l[pend]:
            if rule == "B" and guide is ma10 and d - e <= 35:  # 7주 안의 10일선 위반 → 50일선으로 바꾸고 계속 보유
                guide, pend = ma50, None
            else:
                return min(o[d], l[pend]) / buy - 1 - COST, d - e, "이평 위반"
        pend = d if c[d] < guide[d] else None
    return c[last] / buy - 1 - COST, last - e, "기간 끝" if last < len(c) - 1 else "보유 중"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default="2017-01-01")
    a = ap.parse_args()
    con = duckdb.connect(str(Path(DATA_DIR) / "market.duckdb"), read_only=True)
    px = con.execute(f"""
        SELECT p.symbol_id code, p.date, p.open, p.high, p.low, p.close,
               CASE WHEN p.volume > 0 THEN p.volume / p.adj_factor ELSE 0 END vol, p.mcap, p.value, r.rs
        FROM v_prices_adj p JOIN v_rs_universe u USING (symbol_id)
        LEFT JOIN rs_daily r ON r.symbol_id = p.symbol_id AND r.date = p.date
        WHERE p.close > 0 AND p.source IN {SRC} ORDER BY 1, 2""").df()
    px["date"] = pd.to_datetime(px["date"])
    since = pd.Timestamp(a.since)
    rows = []
    for code, g in px.groupby("code", sort=False):
        d = g["date"].to_numpy()
        o, h, l, c, v = (g[k].to_numpy(float) for k in ("open", "high", "low", "close", "vol"))
        if len(c) < 270:
            continue
        sig, m = _pocket(o, h, l, c, v)
        base = _pocket(o, h, l, c, v, need_vol=False)[0] & ~sig  # 같은 자리인데 거래량 조건만 못 넘은 날
        ok = (np.arange(len(c)) >= 260) & (d >= since) & (g["rs"].to_numpy(float) >= 70)
        ma10, ma50 = _ma(c, 10), _ma(c, 50)
        for grp, mask in (("포켓피봇", sig & ok), ("비교(거래량 미달)", base & ok)):
            for e in np.flatnonzero(mask):
                ra, ha, xa = trade(o, h, l, c, ma10, ma50, e, "A")
                rb, hb, xb = trade(o, h, l, c, ma10, ma50, e, "B")
                rows.append(dict(grp=grp, date=pd.Timestamp(d[e]).date(), code=code, kind=int(m["kind"][e]),
                                 vmult=m["vmult"][e], d10=m["d10"][e], vx=m["vx"][e],
                                 mcap=g["mcap"].iloc[e] / 1e8, value=g["value"].iloc[e] / 1e8,
                                 rA=ra * 100, hA=ha, xA=xa, rB=rb * 100, hB=hb, xB=xb,
                                 r20=(c[e + 20] / c[e] - 1) * 100 if e + 20 < len(c) else np.nan))
    df = pd.DataFrame(rows)
    out = Path(DATA_DIR) / "pocket"
    out.mkdir(parents=True, exist_ok=True)
    df.to_csv(out / "trades.csv", index=False, encoding="utf-8-sig")
    print(f"{len(df)}건 → {out / 'trades.csv'}")


if __name__ == "__main__":
    main()
