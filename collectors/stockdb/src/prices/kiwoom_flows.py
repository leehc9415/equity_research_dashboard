"""시장 전체 일별 수급(코스피·코스닥, KRX) → market_flows. 단위 억원, 순매수(+매수 우위).

  투자자별  ka10051 업종별투자자순매수(base_dt 하루, '종합' 행): 외국인·기관계·개인·기타법인. 2023년도 받아짐.
  프로그램  ka90007 프로그램매매누적추이(date 부터 오늘까지, 최근 100거래일까지만): 차익·비차익·전체 당일.

장 직후 값은 잠정치라 매 실행마다 최근 REFETCH 거래일을 다시 받아 확정치로 덮는다(20:15 실행).
매일은 kiwoom_kr daily 가 끝에 update() 를 부른다. 처음 쌓기:

    python -m src.prices.kiwoom_flows --start 2024-01-01
"""
from __future__ import annotations

import argparse
from datetime import datetime

import pandas as pd

from src.prices.db import connect
from src.prices.kiwoom_kr import Kiwoom

DDL = """
CREATE TABLE IF NOT EXISTS market_flows (
  date DATE, market TEXT,                         -- KOSPI / KOSDAQ
  frgn DOUBLE, inst DOUBLE, indiv DOUBLE, corp DOUBLE,   -- 투자자별 순매수(억원). corp = 기타법인
  prog_arb DOUBLE, prog_nonarb DOUBLE, prog_total DOUBLE, -- 프로그램 순매수(억원), 최근 100거래일만 있음
  fetched_at TIMESTAMP,
  PRIMARY KEY (date, market)
);
"""
MARKETS = {"KOSPI": ("0", "001"), "KOSDAQ": ("1", "101")}   # 시장 → (mrkt_tp, 종합 업종코드)
REFETCH = 3


def num(s) -> float | None:
    """키움 부호 숫자: '+2910', '-1523', '--52210'(음수가 두 번 붙어 옴) → float."""
    s = str(s or "").strip()
    if not s.lstrip("+-"):
        return None
    return -float(s.lstrip("+-")) if s.startswith("-") else float(s.lstrip("+-"))


def investors(api: Kiwoom, market: str, day: str) -> dict | None:
    mk, code = MARKETS[market]
    j, _ = api.call("ka10051", "/api/dostk/sect", {"mrkt_tp": mk, "amt_qty_tp": "0", "base_dt": day, "stex_tp": "1"})
    row = next((r for r in j.get("inds_netprps") or [] if r.get("inds_cd") == code), None)
    if row is None:
        return None
    return {"frgn": num(row["frgnr_netprps"]), "inst": num(row["orgn_netprps"]),
            "indiv": num(row["ind_netprps"]), "corp": num(row["etc_corp_netprps"])}


def program(api: Kiwoom, market: str, start: str) -> dict[str, dict]:
    """start(YYYYMMDD)~오늘 일별 프로그램 순매수. 키움은 최근 100거래일까지만 준다. 백만원 → 억원."""
    j, _ = api.call("ka90007", "/api/dostk/mrkcond",
                    {"date": start, "amt_qty_tp": "1", "mrkt_tp": MARKETS[market][0], "stex_tp": "1"})
    return {r["dt"]: {"prog_arb": num(r["dfrt_trde_tdy"]) / 100, "prog_nonarb": num(r["ndiffpro_trde_tdy"]) / 100,
                      "prog_total": num(r["all_tdy"]) / 100}
            for r in j.get("prm_trde_acc_trnsn") or [] if num(r.get("all_tdy")) is not None}


def update(con, start: str | None = None, api: Kiwoom | None = None) -> int:
    """거래일(삼성전자 KRX·정규장 일봉이 있는 날) 중 없는 날 + 최근 REFETCH 거래일을 받는다.
    start 가 없으면 이미 받은 마지막 날부터(처음이면 1년 전부터)."""
    con.execute(DDL)
    have = {r[0] for r in con.execute("SELECT DISTINCT date FROM market_flows").fetchall()}
    if start is None:
        start = str(max(have)) if have else str((pd.Timestamp.today() - pd.Timedelta(days=365)).date())
    days = [r[0] for r in con.execute("""SELECT DISTINCT date FROM prices_kiwoom
        WHERE symbol_id = '005930' AND venue IN ('KRX', 'REG') AND date >= ? ORDER BY 1""", [start]).fetchall()]
    want = [d for d in days if d not in have] + days[-REFETCH:]
    want = sorted(set(want))
    if not want:
        return 0
    api = api or Kiwoom()
    rows = []
    for market in MARKETS:
        prog = program(api, market, want[0].strftime("%Y%m%d"))
        for d in want:
            ymd = d.strftime("%Y%m%d")
            inv = investors(api, market, ymd)
            if inv is None:
                print(f"  [경고] {market} {d} 투자자별 수급 없음")
                continue
            rows.append({"date": d, "market": market, **inv,
                         **prog.get(ymd, {"prog_arb": None, "prog_nonarb": None, "prog_total": None}),
                         "fetched_at": datetime.now()})
    df = pd.DataFrame(rows)
    if not df.empty:
        con.register("_f", df)
        con.execute("INSERT OR REPLACE INTO market_flows SELECT date, market, frgn, inst, indiv, corp, "
                    "prog_arb, prog_nonarb, prog_total, fetched_at FROM _f")
        con.unregister("_f")
    print(f"  시장 수급: {len(want)}거래일 {len(df)}행 ({want[0]} ~ {want[-1]})")
    return len(df)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default=None, help="이 날짜부터 없는 날을 받는다 (YYYY-MM-DD)")
    a = ap.parse_args()
    con = connect()
    update(con, a.start)
    con.execute("CHECKPOINT")
    con.close()


if __name__ == "__main__":
    main()
