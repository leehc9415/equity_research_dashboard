import sys
from datetime import date
from pathlib import Path

import duckdb
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.prices import kiwoom_flows as flows
from src.prices.db import DDL as PRICES_DDL
from src.prices.kiwoom_flows import num
from src.prices.kiwoom_kr import DDL as KIWOOM_DDL


def test_kiwoom_signed_numbers():
    assert num("+2910") == 2910
    assert num("-1523") == -1523
    assert num("--52210") == -52210   # ka90007 은 음수에 '-' 가 두 번 붙어 온다
    assert num("0") == 0
    assert num("") is None and num(None) is None


# --------------------------------------------------------------------------- 저장·이어받기 (네트워크 없이)
def _mem():
    con = duckdb.connect()
    for ddl in (PRICES_DDL, KIWOOM_DDL, flows.STOCK_DDL):
        con.execute(ddl)
    return con


def _row(dt, frgn=5, natfor=0):
    r = {f: "0" for f, _ in flows.INVESTORS.values()}
    return {**r, "dt": dt, "ind_invsr": str(-frgn - 3 - natfor), "frgnr_invsr": f"{frgn:+d}", "natfor": str(natfor),
            "orgn": "+3", "fnnc_invt": "+3"}


class FakeApi:
    """days 의 거래일을 dt 부터 거꾸로 PAGE 개씩 준다."""
    def __init__(self, days, frgn=5):
        self.days, self.frgn, self.calls = sorted(days, reverse=True), frgn, []

    def call(self, api_id, path, body, next_key=None):
        self.calls.append((body["stk_cd"], body["dt"]))
        return {"stk_invsr_orgn": [_row(d, self.frgn) for d in self.days if d <= body["dt"]][:flows.PAGE]}, None


def test_market_flows_migration_keeps_values_and_old_program():
    con = duckdb.connect()
    con.execute("""CREATE TABLE market_flows (date DATE, market TEXT, frgn DOUBLE, inst DOUBLE, indiv DOUBLE, corp DOUBLE,
        prog_arb DOUBLE, prog_nonarb DOUBLE, prog_total DOUBLE, fetched_at TIMESTAMP, PRIMARY KEY (date, market))""")
    con.execute("INSERT INTO market_flows VALUES ('2026-01-02', 'KOSPI', 1, 2, 3, 4, 5, 6, 11, now())")
    flows.ensure_market(con)
    flows.ensure_market(con)                                     # 두 번 불러도 그대로
    q = "SELECT venue, frgn, inst, indiv, corp, prog_total, fin_inv FROM market_flows ORDER BY venue"
    assert con.execute(q).fetchall() == [("KRX", 1, 2, 3, 4, 11, None)]
    # 100거래일이 지나 프로그램 값 없이 다시 받아도 옛 값은 남는다
    flows.write_market(con, [{"date": date(2026, 1, 2), "market": "KOSPI", "venue": v, "frgn": 9.0, "fin_inv": 7.0}
                             for v in ("KRX", "AL")])
    assert [(r[0], r[1], r[5], r[6]) for r in con.execute(q).fetchall()] == [("AL", 9, None, 7), ("KRX", 9, 11, 7)]


def test_fetch_stock_pages_back_to_start():
    days = [d.strftime("%Y%m%d") for d in pd.bdate_range("2025-01-01", "2026-12-22")]
    api = FakeApi(days)
    d = flows.fetch_stock(api, "005930", "KRX", "20261222", "2026-01-01")
    assert len(d) == sum(x >= "20260101" for x in days) and d["date"].is_unique and min(d["date"]) == date(2026, 1, 1)
    assert len(flows.fetch_stock(api, "005930", "KRX", "20261222", None)) == flows.PAGE      # 매일: 한 페이지만
    al = flows.fetch_stock(api, "005930", "AL", "20261222", "2016-01-01")
    assert str(min(al["date"])) == flows.NXT_START and api.calls[-1][0] == "005930_AL"


def test_write_only_changed_rows_and_view_in_won():
    con = _mem()
    days = ["20261221", "20261222"]
    krx = flows.parse_stock([_row(d) for d in days], "005930", "KRX", "0")
    assert flows.write_stocks(con, krx) == 2
    assert flows.write_stocks(con, krx) == 0                     # 같은 값은 다시 쓰지 않는다
    assert flows.write_stocks(con, flows.parse_stock([_row(days[0]), _row(days[1], 8)], "005930", "KRX", "0")) == 1
    flows.write_stocks(con, flows.parse_stock([_row(days[1], -2)], "005930", "AL", "0"))
    assert con.execute("SELECT frgn, inst, frgn_al FROM v_flows ORDER BY date").fetchall() == [
        (5_000_000, 3_000_000, 5_000_000), (8_000_000, 3_000_000, -2_000_000)]   # 통합이 없는 날은 KRX 값


def test_check_counts_missing_and_unbalanced():
    con = _mem()
    con.execute("INSERT INTO kiwoom_listing VALUES ('2026-12-22', '005930', '삼성전자', '거래소', 1, TRUE), "
                "('2026-12-22', '069500', 'KODEX 200', 'ETF', 1, TRUE)")
    con.execute("""INSERT INTO prices_kiwoom (symbol_id, venue, date, close, volume) VALUES
        ('005930', 'KRX', '2026-12-21', 1, 10), ('005930', 'KRX', '2026-12-22', 1, 10),
        ('005930', 'KRX', '2026-12-18', 1, 0), ('069500', 'KRX', '2026-12-22', 1, 10)""")   # 거래 없는 날·ETF 는 세지 않음
    flows.write_stocks(con, flows.parse_stock([_row("20261221")], "005930", "KRX", "0"))
    assert flows.check(con, "2026-12-01", "2026-12-22") == 1
    con.execute("UPDATE stock_flows SET indiv = 500")
    assert flows.check(con, "2026-12-01", "2026-12-22") == 2


def test_stocks_resumes_without_refetching(tmp_path, monkeypatch):
    db = tmp_path / "t.duckdb"
    con = duckdb.connect(str(db))
    for ddl in (PRICES_DDL, KIWOOM_DDL):
        con.execute(ddl)
    days = pd.bdate_range("2026-01-05", "2026-12-22")
    con.execute("INSERT INTO kiwoom_listing VALUES ('2026-12-22', '005930', '삼성전자', '거래소', 1, TRUE)")
    for v in ("KRX", "AL"):
        con.executemany(f"INSERT INTO prices_kiwoom (symbol_id, venue, date, close, volume) VALUES ('005930', '{v}', ?, 1, 1)",
                        [[d.date()] for d in days])
    con.close()
    api = FakeApi([d.strftime("%Y%m%d") for d in days])
    monkeypatch.setattr(flows, "connect", lambda: duckdb.connect(str(db)))
    monkeypatch.setattr(flows, "Kiwoom", lambda: api)
    monkeypatch.setattr(flows, "today_cutoff", lambda v: "20261222")
    assert flows.stocks("2016-01-01") == 0
    n = len(api.calls)
    assert flows.stocks("2016-01-01") == 0 and len(api.calls) == n       # 다 받은 종목은 건너뜀
    assert flows.stocks() == 0 and len(api.calls) == n + 2               # 매일: KRX·AL 한 번씩
    con = duckdb.connect(str(db))
    assert con.execute("SELECT count(*) FROM stock_flows").fetchone()[0] == 2 * len(days)
    assert flows.check(con, "2026-01-01", "2026-12-22") == 0


def test_parse_fills_institution_total_when_kiwoom_sends_zero():
    r = {**_row("20160128", 0), "ind_invsr": "56", "orgn": "0", "fnnc_invt": "-6", "etc_fnnc": "-5098", "etc_corp": "5048"}
    unbalanced = {**r, "dt": "20160129", "etc_corp": "0"}        # 세부 합으로도 안 맞으면 원문 그대로 둔다
    assert list(flows.parse_stock([r, unbalanced], "183490", "KRX", "0")["inst"]) == [-5104, 0]
