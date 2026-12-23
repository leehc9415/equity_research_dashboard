"""일별 투자자별 순매수(+매수 우위) → market_flows(코스피·코스닥 전체), stock_flows(종목별).

venue: KRX = KRX 하루 전체(정규장만이 아님. 키움은 정규장만의 수급을 주지 않는다), AL = KRX+NXT 통합(NXT_START 이후).

  시장  ka10051 업종별투자자순매수(base_dt 하루, '종합' 행), 억원. 2016년도 받아짐.
        ka90007 프로그램매매누적추이(date 부터 오늘까지, 최근 100거래일까지만): 차익·비차익·전체 당일.
  종목  ka10059 종목별투자자기관별(dt 부터 거꾸로 100거래일씩), 백만원. 2015년도 받아짐, 상장폐지 종목은 안 줌.

장 직후 값은 잠정치라 매 실행마다 최근 값을 다시 받아 덮는다(시장 REFETCH 거래일, 종목 100거래일 중 바뀐 행).
시장은 kiwoom_kr daily 가 끝에 update() 를 부르고, 종목은 20:15 실행이 게시 뒤 따로 돌린다(run_daily.bat).
조회는 단위를 원으로 맞춘 v_flows(또는 v_daily)를 쓴다.

    python -m src.prices.kiwoom_flows stocks                      # 매일: 종목별 최근 100거래일
    python -m src.prices.kiwoom_flows stocks --start 2016-01-01   # 처음 쌓기(약 6시간, 끊기면 다시 실행해 이어받음)
    python -m src.prices.kiwoom_flows market --start 2016-01-01
"""
from __future__ import annotations

import argparse
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import duckdb
import pandas as pd

from src.prices.db import connect
from src.prices.kiwoom_kr import NXT_START, WORKERS, Kiwoom, today_cutoff

# 컬럼 → (ka10059 필드, ka10051 필드). 기관계 inst = fin_inv ~ natn 의 합, 전체 투자자의 합은 0
INVESTORS = {
    "indiv": ("ind_invsr", "ind_netprps"), "frgn": ("frgnr_invsr", "frgnr_netprps"),
    "inst": ("orgn", "orgn_netprps"),
    "fin_inv": ("fnnc_invt", "sc_netprps"), "insur": ("insrnc", "insrnc_netprps"),
    "trust": ("invtrt", "invtrt_netprps"), "etc_fin": ("etc_fnnc", "jnsinkm_netprps"),
    "bank": ("bank", "bank_netprps"), "pension": ("penfnd_etc", "endw_netprps"),
    "pef": ("samo_fund", "samo_fund_netprps"), "natn": ("natn", "natn_netprps"),
    "corp": ("etc_corp", "etc_corp_netprps"), "natfor": ("natfor", "native_trmt_frgnr_netprps"),
}
DETAIL = ["fin_inv", "insur", "trust", "etc_fin", "bank", "pension", "pef", "natn"]
PROG = ["prog_arb", "prog_nonarb", "prog_total"]   # 프로그램 순매수(억원), 받은 날 기준 최근 100거래일만 있음
MARKET_COLS = ["date", "market", "venue", *INVESTORS, *PROG, "fetched_at"]
STOCK_COLS = ["symbol_id", "venue", "date", *INVESTORS, "fetched_at"]

MARKET_DDL = f"""
CREATE TABLE IF NOT EXISTS market_flows (
  date DATE, market TEXT, venue TEXT,             -- KOSPI / KOSDAQ, KRX / AL
  {", ".join(f"{c} DOUBLE" for c in [*INVESTORS, *PROG])},   -- 억원
  fetched_at TIMESTAMP,
  PRIMARY KEY (date, market, venue)
);
"""
# v_flows: KRX 전체 투자자 + 통합(_al) 외국인·기관·개인. 통합 값이 없으면(NXT 미거래 종목·이전 기간) KRX 값
STOCK_DDL = f"""
CREATE TABLE IF NOT EXISTS stock_flows (
  symbol_id TEXT, venue TEXT, date DATE,
  {", ".join(f"{c} INTEGER" for c in INVESTORS)},   -- 백만원
  fetched_at TIMESTAMP,
  PRIMARY KEY (symbol_id, venue, date)
);
CREATE OR REPLACE VIEW v_flows AS
SELECT k.symbol_id, k.date,
  {", ".join(f"k.{c} * 1000000::BIGINT AS {c}" for c in INVESTORS)},
  {", ".join(f"coalesce(a.{c}, k.{c}) * 1000000::BIGINT AS {c}_al" for c in ("frgn", "inst", "indiv"))}
FROM (SELECT * FROM stock_flows WHERE venue = 'KRX') k
LEFT JOIN (SELECT * FROM stock_flows WHERE venue = 'AL') a USING (symbol_id, date);
"""
MARKETS = {"KOSPI": ("0", "001"), "KOSDAQ": ("1", "101")}   # 시장 → (mrkt_tp, 종합 업종코드)
STEX = {"KRX": "1", "AL": "3"}                               # venue → stex_tp
REFETCH = 3
PAGE = 100      # ka10059 한 번에 주는 거래일 수
BATCH = 100     # 이만큼 종목을 모아 한 번에 쓴다


def num(s) -> float | None:
    """키움 부호 숫자: '+2910', '-1523', '--52210'(음수가 두 번 붙어 옴) → float."""
    s = str(s or "").strip()
    if not s.lstrip("+-"):
        return None
    return -float(s.lstrip("+-")) if s.startswith("-") else float(s.lstrip("+-"))


# --------------------------------------------------------------------------- 시장 전체
def ensure_market(con):
    """market_flows 를 만든다. venue 가 없던 옛 표(2026-12-22 이전, KRX 만)는 값을 그대로 옮긴다."""
    old = [r[0] for r in con.execute(
        "SELECT column_name FROM duckdb_columns() WHERE table_name = 'market_flows'").fetchall()]
    if old and "venue" not in old:
        con.execute("BEGIN")
        try:
            con.execute("CREATE TEMP TABLE _old AS SELECT * FROM market_flows")
            con.execute("DROP TABLE market_flows")
            con.execute(MARKET_DDL)
            con.execute("INSERT INTO market_flows BY NAME SELECT *, 'KRX' AS venue FROM _old")
            con.execute("DROP TABLE _old")
            con.execute("COMMIT")
        except Exception:
            con.execute("ROLLBACK")
            raise
    con.execute(MARKET_DDL)


def investors(api: Kiwoom, market: str, day: str, venue: str = "KRX") -> dict | None:
    mk, code = MARKETS[market]
    j, _ = api.call("ka10051", "/api/dostk/sect",
                    {"mrkt_tp": mk, "amt_qty_tp": "0", "base_dt": day, "stex_tp": STEX[venue]})
    row = next((r for r in j.get("inds_netprps") or [] if r.get("inds_cd", "").split("_")[0] == code), None)   # 통합은 001_AL
    return row and {c: num(row[f]) for c, (_, f) in INVESTORS.items()}


def program(api: Kiwoom, market: str, start: str, venue: str = "KRX") -> dict[str, dict]:
    """start(YYYYMMDD)~오늘 일별 프로그램 순매수. 키움은 최근 100거래일까지만 준다. 백만원 → 억원."""
    j, _ = api.call("ka90007", "/api/dostk/mrkcond",
                    {"date": start, "amt_qty_tp": "1", "mrkt_tp": MARKETS[market][0], "stex_tp": STEX[venue]})
    return {r["dt"]: {"prog_arb": num(r["dfrt_trde_tdy"]) / 100, "prog_nonarb": num(r["ndiffpro_trde_tdy"]) / 100,
                      "prog_total": num(r["all_tdy"]) / 100}
            for r in j.get("prm_trde_acc_trnsn") or [] if num(r.get("all_tdy")) is not None}


def write_market(con, rows: list[dict]):
    if not rows:
        return
    con.register("_f", pd.DataFrame(rows, columns=MARKET_COLS))
    # 프로그램은 100거래일 지나면 다시 못 받으므로 이미 있는 값을 지우지 않는다
    con.execute(f"""INSERT OR REPLACE INTO market_flows BY NAME
        SELECT n.* REPLACE ({", ".join(f"coalesce(n.{c}, o.{c}) AS {c}" for c in PROG)})
        FROM _f n LEFT JOIN market_flows o USING (date, market, venue)""")
    con.unregister("_f")


def update(con, start: str | None = None, api: Kiwoom | None = None) -> int:
    """거래일(삼성전자 KRX·정규장 일봉이 있는 날) 중 없는 날(기관 세부가 빈 날 포함) + 최근 REFETCH 거래일을 받는다.
    start 가 없으면 이미 받은 마지막 날의 30일 전부터 본다(처음이면 1년 전부터)."""
    ensure_market(con)
    if start is None:
        last = con.execute("SELECT max(date) FROM market_flows").fetchone()[0]
        start = str(last - timedelta(days=30) if last else (pd.Timestamp.today() - pd.DateOffset(years=1)).date())
    days = [r[0] for r in con.execute("""SELECT DISTINCT date FROM prices_kiwoom
        WHERE symbol_id = '005930' AND venue IN ('KRX', 'REG') AND date >= ? ORDER BY 1""", [start]).fetchall()]
    have = set(con.execute("SELECT date, market, venue FROM market_flows WHERE fin_inv IS NOT NULL").fetchall())
    if not days:
        return 0
    api = api or Kiwoom()
    n = 0
    for market in MARKETS:
        for venue in STEX:
            want = [d for d in days if (venue == "KRX" or str(d) >= NXT_START)
                    and ((d, market, venue) not in have or d in days[-REFETCH:])]
            if not want:
                continue
            prog, rows = program(api, market, want[0].strftime("%Y%m%d"), venue), []
            for d in want:
                ymd = d.strftime("%Y%m%d")
                inv = investors(api, market, ymd, venue)
                if inv is None:
                    print(f"  [경고] {market} {venue} {d} 투자자별 수급 없음")
                    continue
                rows.append({"date": d, "market": market, "venue": venue, **inv, **prog.get(ymd, {}),
                             "fetched_at": datetime.now()})
                if len(rows) == 200:
                    write_market(con, rows)
                    n, rows = n + len(rows), []
            write_market(con, rows)
            n += len(rows)
    print(f"  시장 수급: {n}행 ({days[0]} ~ {days[-1]} 중 없는 날 + 최근 {REFETCH}거래일)", flush=True)
    return n


# --------------------------------------------------------------------------- 종목별
def open_db():
    """쓸 때만 잠깐 연다(수집이 몇 시간 걸려도 다른 프로그램이 DB 를 쓸 수 있게). 잠겨 있으면 최대 30분 기다린다."""
    for _ in range(180):
        try:
            return connect()
        except duckdb.IOException as e:
            err = e
            time.sleep(10)
    raise err


def parse_stock(rows: list[dict], code: str, venue: str, start: str) -> pd.DataFrame:
    d = pd.DataFrame([{"symbol_id": code, "venue": venue, "date": datetime.strptime(r["dt"], "%Y%m%d").date(),
                       **{c: num(r[f]) for c, (f, _) in INVESTORS.items()}}
                      for r in rows if r["dt"] >= start.replace("-", "")], columns=STOCK_COLS)
    # 2016~2023 일부 날(코스닥 이전상장 종목 등)은 기관계만 0 으로 온다. 세부 합을 넣어 전체 합이 0 이 되면 그 값으로 고친다
    det = d[DETAIL].sum(axis=1)
    fix = (d["inst"] == 0) & (det.abs() > 10) & ((d[["indiv", "frgn", "corp", "natfor"]].sum(axis=1) + det).abs() <= 10)
    d["inst"] = d["inst"].mask(fix, det)
    d["fetched_at"] = pd.Timestamp(datetime.now())
    return d.astype({c: "Int32" for c in INVESTORS})


def fetch_stock(api: Kiwoom, code: str, venue: str, base: str, start: str | None) -> pd.DataFrame:
    """base(YYYYMMDD)부터 거꾸로. start 가 없으면 한 페이지(100거래일)만, 있으면 start 까지."""
    lo = max(start or "0", NXT_START) if venue == "AL" else start or "0"   # NXT 이전 통합 값은 KRX 와 같아 버린다
    frames = []
    while True:
        j, _ = api.call("ka10059", "/api/dostk/stkinfo",
                        {"dt": base, "stk_cd": code if venue == "KRX" else f"{code}_AL",
                         "amt_qty_tp": "1", "trde_tp": "0", "unit_tp": "1"})
        rows = j.get("stk_invsr_orgn") or []
        frames.append(parse_stock(rows, code, venue, lo))
        oldest = min((r["dt"] for r in rows), default="")
        if start is None or len(rows) < PAGE or oldest <= lo.replace("-", ""):
            return pd.concat(frames, ignore_index=True).drop_duplicates("date")
        base = (datetime.strptime(oldest, "%Y%m%d") - timedelta(days=1)).strftime("%Y%m%d")


def write_stocks(con, df: pd.DataFrame) -> int:
    """없거나 값이 바뀐 행만 쓴다(같은 값을 다시 쓰면 DuckDB 파일이 커진다, kiwoom_kr.SYNC_COLS 주석)."""
    con.register("_n", df)
    n = con.execute(f"""INSERT OR REPLACE INTO stock_flows BY NAME
        SELECT n.* FROM _n n LEFT JOIN stock_flows o USING (symbol_id, venue, date)
        WHERE o.symbol_id IS NULL OR {" OR ".join(f"n.{c} IS DISTINCT FROM o.{c}" for c in INVESTORS)}""").fetchone()[0]
    con.unregister("_n")
    return n


TARGET = """SELECT code FROM kiwoom_listing WHERE date = (SELECT max(date) FROM kiwoom_listing) AND market <> 'ETF'"""


def check(con, start: str, end: str) -> int:
    """거래가 있는데 수급이 없는 종목·날, 검산(투자자 합 0, 기관 = 세부 합)이 안 맞는 행을 센다. 문제 수를 돌려준다."""
    miss = con.execute(f"""SELECT p.date, p.venue, count(*) FROM prices_kiwoom p
        LEFT JOIN stock_flows f USING (symbol_id, venue, date)
        WHERE p.venue IN ('KRX', 'AL') AND p.volume > 0 AND p.date BETWEEN ? AND ? AND f.symbol_id IS NULL
          AND p.symbol_id IN ({TARGET}) GROUP BY 1, 2 ORDER BY 3 DESC""", [start, end]).fetchall()
    # 백만원 반올림이라 몇 백만원은 어긋난다
    bad = con.execute("""SELECT count(*) FROM stock_flows WHERE date BETWEEN ? AND ?
        AND (abs(indiv + frgn + inst + corp + natfor) > 10
             OR abs(inst - (fin_inv + insur + trust + etc_fin + bank + pension + pef + natn)) > 10)""",
                      [start, end]).fetchone()[0]
    n = sum(r[2] for r in miss)
    if n:
        print(f"  [경고] 거래가 있는데 수급이 없는 행 {n:,}개, 많은 날: "
              + ", ".join(f"{d} {v} {c}" for d, v, c in miss[:5]))
    if bad:
        print(f"  [경고] 투자자 합이 맞지 않는 행 {bad:,}개")
    print(f"  수급 검사 {start} ~ {end}: 빠짐 {n:,}, 합 불일치 {bad:,}", flush=True)
    return n + bad


def stocks(start: str | None = None, codes: list[str] | None = None) -> int:
    """종목별 수급. start 가 있으면 그날까지 거슬러 받는다(이미 다 받은 종목은 건너뜀). 실패한 종목 수를 돌려준다."""
    end = today_cutoff("AL")          # NXT 마감(20:10) 전이면 어제까지
    con = open_db()
    con.execute(STOCK_DDL)
    # 지금 NXT 대상이거나, 예전에 NXT 에서 거래된 적 있는(대상에서 빠진) 종목
    nxt = {r[0] for r in con.execute("""SELECT code FROM kiwoom_listing
        WHERE nxt AND date = (SELECT max(date) FROM kiwoom_listing)
        UNION SELECT symbol_id FROM prices_kiwoom WHERE venue = 'AL' AND volume > 0""").fetchall()}
    codes = codes or [r[0] for r in con.execute(TARGET + " ORDER BY 1").fetchall()]
    jobs = [(c, v) for c in codes for v in STEX if v == "KRX" or c in nxt]
    last = {}
    if start:
        # 오래 거래정지인 종목은 오늘 기준으로 물으면 빈 응답이 와서(080420), 마지막 거래일부터 거슬러 받는다
        last = {(c, v): d.strftime("%Y%m%d") for c, v, d in con.execute("""SELECT symbol_id, venue, max(date)
            FROM prices_kiwoom WHERE volume > 0 GROUP BY ALL""").fetchall()}
        # 첫 시세일(또는 start) 근처까지 이미 있으면 끝난 종목
        done = set(con.execute("""SELECT f.symbol_id, f.venue
            FROM (SELECT symbol_id, venue, min(date) d FROM stock_flows GROUP BY ALL) f
            JOIN (SELECT symbol_id, venue, min(date) d FROM prices_kiwoom WHERE date >= ? AND volume > 0 GROUP BY ALL) p
              USING (symbol_id, venue) WHERE f.d <= p.d + 10""", [start]).fetchall())
        jobs = [j for j in jobs if j not in done]
    con.close()
    print(f"  종목별 수급: {len(jobs)}건 (종목 {len(codes)}, NXT {len(nxt & set(codes))}), {start or '최근 100거래일'} ~ {end}", flush=True)
    api, t, written, failed = Kiwoom(), time.time(), 0, []

    def one(job):
        try:
            return fetch_stock(api, *job, last.get(job, end), start)
        except Exception as e:  # noqa: BLE001 - 기록하고 다음 종목으로. 빠진 날은 다음 실행이 채운다
            failed.append(f"{job[0]}_{job[1]}: {e}"[:120])
            return None

    with ThreadPoolExecutor(WORKERS) as ex:
        for i in range(0, len(jobs), BATCH):
            got = [f for f in ex.map(one, jobs[i:i + BATCH]) if f is not None and len(f)]
            if got:
                con = open_db()
                written += write_stocks(con, pd.concat(got, ignore_index=True))
                con.close()
            print(f"  {min(i + BATCH, len(jobs))}/{len(jobs)}건, 바뀐 행 {written:,}, 실패 {len(failed)}, {time.time() - t:.0f}초", flush=True)
    for f in failed[:20]:
        print("  실패", f)
    con = open_db()
    check(con, start or str((pd.Timestamp(end) - pd.DateOffset(days=30)).date()), str(pd.Timestamp(end).date()))
    con.execute("INSERT INTO collect_log VALUES (?, ?, ?, ?, ?, NULL, NULL, ?)",
                [datetime.now(), "kiwoom_stock_flows", "partial" if failed else "ok", len(codes), written,
                 ";".join(failed)[:500]])
    con.close()
    return len(failed)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", nargs="?", choices=["market", "stocks"], default="market")
    ap.add_argument("--start", default=None, help="이 날짜부터 없는 것을 받는다 (YYYY-MM-DD)")
    ap.add_argument("--codes", default=None, help="stocks: 쉼표 구분 종목코드")
    a = ap.parse_args()
    if a.mode == "stocks":
        sys.exit(1 if stocks(a.start, a.codes.split(",") if a.codes else None) else 0)
    con = connect()
    update(con, a.start)
    con.execute("CHECKPOINT")
    con.close()


if __name__ == "__main__":
    main()
