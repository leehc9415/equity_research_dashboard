"""종목 마스터 등록: 키움 종목목록에만 있는 신규 상장·ETF 가 symbols 에 들어가는지 (네트워크 없이)."""
import duckdb

from src import catalog
from src.prices.db import DDL as PRICES_DDL
from src.prices.kiwoom_kr import DDL as KIWOOM_DDL
from src.universe.load_universe import DDL as UNIVERSE_DDL


def test_register_kiwoom_listing(tmp_path, monkeypatch):
    monkeypatch.setattr(catalog, "DATA_DIR", tmp_path)            # marcap·krx_listing 파일 없음
    con = duckdb.connect()
    for ddl in (UNIVERSE_DDL, PRICES_DDL, KIWOOM_DDL):
        con.execute(ddl)
    con.execute("""INSERT INTO kiwoom_listing VALUES
        ('2026-11-18', '471800', '에이엘로봇', '코스닥', 1, FALSE),
        ('2026-12-10', '471800', '에이엘로봇', '코스닥', 1, FALSE),
        ('2026-12-10', '069500', 'KODEX 200', 'ETF', 1, FALSE),
        ('2026-12-10', '094800', '맵스리얼티', '리츠', 1, FALSE),
        ('2026-12-10', '999990', '시세없음', '코스닥', 1, FALSE)""")
    con.execute("""INSERT INTO prices_daily (symbol_id, date, close, source) VALUES
        ('471800', '2026-12-10', 1, 'kiwoom'), ('069500', '2026-12-10', 1, 'kiwoom'),
        ('094800', '2026-12-10', 1, 'kiwoom')""")
    assert catalog.register_all_kr(con) == 3                     # 시세 없는 999990 은 등록 안 함
    got = {r[0]: r[1:] for r in con.execute("SELECT id, asset_class, subclass, name FROM symbols").fetchall()}
    assert got == {"471800": ("stock", "KOSDAQ", "에이엘로봇"), "069500": ("etf", "ETF", "KODEX 200"),
                   "094800": ("stock", "KOSPI", "맵스리얼티")}
    assert catalog.register_all_kr(con) == 0                     # 매일 다시 돌려도 새로 넣는 것 없음
    assert con.execute("SELECT count(*) FROM symbols").fetchone()[0] == 3


def test_rename_follows_latest_kiwoom_name_and_keeps_delisted(tmp_path, monkeypatch):
    """이름이 바뀌면 기존 종목도 키움 최신 이름으로 (086450 동국제약 → DK센텔리안, 2026-12-21).
    키움 목록에서 빠진(상장폐지) 종목은 지우지 않고 마지막 이름을 둔다."""
    monkeypatch.setattr(catalog, "DATA_DIR", tmp_path)
    con = duckdb.connect()
    for ddl in (UNIVERSE_DDL, PRICES_DDL, KIWOOM_DDL):
        con.execute(ddl)
    con.execute("""INSERT INTO symbols (id, market, asset_class, subclass, name, origin) VALUES
        ('086450', 'KR', 'stock', 'KOSDAQ', '동국제약', 'kr_sector_map'),
        ('097780', 'KR', 'stock', 'KOSDAQ', '에코볼트', 'krx_all')""")
    con.execute("""INSERT INTO kiwoom_listing VALUES
        ('2026-12-17', '086450', '동국제약', '코스닥', 1, FALSE),
        ('2026-12-21', '086450', 'DK센텔리안', '코스닥', 1, FALSE),
        ('2026-11-18', '097780', '에코볼트', '코스닥', 1, FALSE)""")
    con.execute("INSERT INTO prices_daily (symbol_id, date, close, source) VALUES ('086450', '2026-12-21', 1, 'kiwoom')")
    assert catalog.register_all_kr(con) == 0
    got = dict(con.execute("SELECT id, name FROM symbols").fetchall())
    assert got == {"086450": "DK센텔리안", "097780": "에코볼트"}
