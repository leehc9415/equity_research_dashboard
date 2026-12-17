"""포켓피봇 눈 검증 갤러리: pocket_eval.py 가 만든 trades.csv 에서 무작위 표본을 뽑아 차트 한 장짜리 HTML 로 (DB 읽기 전용).

    python tools/pocket_gallery.py [--n 100] [--seed 1]
대상: 포켓피봇 신호 중 대시보드와 같은 유동성(시총 1,000억·당일 거래대금 20억 이상).
출력: $STOCKDB_DATA/pocket/pocket_gallery_seed{seed}.html (같은 seed 파일이 있으면 덮어쓰지 않음)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.dashboard.setup_export import _ma  # noqa: E402
from src.universe.config import DATA_DIR  # noqa: E402
from tools.pocket_eval import SRC  # noqa: E402

PRE, POST = 120, 35  # 신호일 앞뒤로 보여줄 거래일


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=100)
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    out = Path(DATA_DIR) / "pocket"
    dst = out / f"pocket_gallery_seed{a.seed}.html"
    if dst.exists():
        sys.exit(f"{dst} 가 이미 있음 (판정 중일 수 있어 덮어쓰지 않음). 다른 --seed 를 주세요.")
    t = pd.read_csv(out / "trades.csv", dtype={"code": str})
    t = t[(t.grp == "포켓피봇") & (t.mcap >= 1000) & (t.value >= 20)]
    s = t.sample(min(a.n, len(t)), random_state=a.seed).sort_values("date")
    con = duckdb.connect(str(Path(DATA_DIR) / "market.duckdb"), read_only=True)
    codes = "', '".join(s.code.unique())
    px = con.execute(f"""
        SELECT p.symbol_id code, p.date, p.open, p.high, p.low, p.close,
               CASE WHEN p.volume > 0 THEN p.volume / p.adj_factor ELSE 0 END vol, r.rs
        FROM v_prices_adj p LEFT JOIN rs_daily r ON r.symbol_id = p.symbol_id AND r.date = p.date
        WHERE p.close > 0 AND p.source IN {SRC} AND p.symbol_id IN ('{codes}') ORDER BY 1, 2""").df()
    names = dict(con.execute(f"SELECT id, name FROM symbols WHERE id IN ('{codes}')").fetchall())
    px["date"] = px["date"].astype(str).str[:10]
    cases = []
    for _, r in s.iterrows():
        g = px[px.code == r.code].reset_index(drop=True)
        e = int(np.flatnonzero(g.date.to_numpy() == r.date)[0])
        c = g.close.to_numpy(float)
        lo, hi = max(0, e - PRE), min(len(g), e + POST + 1)
        w = g.iloc[lo:hi]
        rnd = lambda x: [None if not np.isfinite(v) else round(float(v), 2) for v in x[lo:hi]]
        cases.append(dict(
            code=r.code, name=names.get(r.code, r.code), date=r.date, e=e - lo, kind=int(r.kind),
            vmult=round(r.vmult, 2), vx=round(r.vx, 2), d10=round(r.d10, 1), mcap=round(r.mcap), rs=None if pd.isna(g.rs.iloc[e]) else int(g.rs.iloc[e]),
            rB=round(r.rB, 1), hB=int(r.hB), xB=r.xB, r20=None if pd.isna(r.r20) else round(r.r20, 1),
            dates=w.date.tolist(), ohlcv=w[["open", "high", "low", "close", "vol"]].round(2).to_numpy().tolist(),
            ma10=rnd(_ma(c, 10)), ma50=rnd(_ma(c, 50)), ma200=rnd(_ma(c, 200))))
    data = json.dumps(dict(total=len(t), seed=a.seed, cases=cases), ensure_ascii=False, default=float)
    tpl = (Path(__file__).with_name("pocket_gallery.tpl.html")).read_text(encoding="utf-8")
    dst.write_text(tpl.replace("__DATA__", data), encoding="utf-8")
    print(f"대상 {len(t)}건 중 {len(cases)}건 → {dst}")


if __name__ == "__main__":
    main()
