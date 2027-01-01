"""스탁이지 분류: 레포 CSV 가 기준이고, 거기 없는 종목만 PC 의 최신(live) 분류로 채워 se_sector_map 을 만든다 (네트워크 없이)."""
import duckdb

from src.indicators.sector_index import load_se_map


def test_repo_wins_and_live_adds_new(tmp_path):
    repo = tmp_path / "repo.csv"
    repo.write_text("code,name,wi26_l,wi26_m,se_l,se_m\n"
                    "005930,삼성전자,IT,반도체,반도체,메모리\n"
                    "000020,동화약품,건강관리,제약,바이오,제약\n", encoding="utf-8")
    live = tmp_path / "live.csv"
    live.write_text("code,name,se_l,se_m,date\n"
                    "471800,에이엘로봇,기계,로봇/자동화,2026-12-11\n"      # 신규상장 → 추가
                    "000020,동화약품,바이오,바이오시밀러,2026-12-11\n", encoding="utf-8")   # 재분류 → 레포 CSV 가 이김
    con = duckdb.connect()
    assert load_se_map(con, repo, live) == 3
    got = {r[0]: r[1:] for r in con.execute("SELECT code, name, se_l, se_m, src FROM se_sector_map").fetchall()}
    assert got == {"005930": ("삼성전자", "반도체", "메모리", "repo"),
                   "000020": ("동화약품", "바이오", "제약", "repo"),
                   "471800": ("에이엘로봇", "기계", "로봇/자동화", "live")}


def test_no_live_file(tmp_path):
    repo = tmp_path / "repo.csv"
    repo.write_text("code,name,wi26_l,wi26_m,se_l,se_m\n005930,삼성전자,IT,반도체,반도체,메모리\n", encoding="utf-8")
    con = duckdb.connect()
    assert load_se_map(con, repo, tmp_path / "missing.csv") == 1
    assert con.execute("SELECT src FROM se_sector_map").fetchone()[0] == "repo"


def test_reit_rule_and_rs_universe_includes_reit_infra_excludes_fund_spac(tmp_path, capsys):
    """리츠·인프라·뮤추얼펀드는 '금융 / 리츠/부동산' 섹터를 받고, RS 모수·화면 목록(v_rs_universe)에는 리츠·인프라가 들어가고 뮤추얼펀드·스팩은 빠진다.
    섹터 없음 경고는 현재 상장 종목만 센다."""
    from src.indicators.build import build_rs
    from src.prices.kiwoom_kr import DDL
    from src.universe.load_universe import DDL as UNIVERSE_DDL
    repo = tmp_path / "repo.csv"
    repo.write_text("code,name,wi26_l,wi26_m,se_l,se_m\n005930,삼성전자,IT,반도체,반도체,메모리\n", encoding="utf-8")
    con = duckdb.connect()
    con.execute(UNIVERSE_DDL)
    con.execute(DDL)
    rows = [("005930", "삼성전자", "거래소"), ("293940", "신한알파리츠", "리츠"), ("088980", "맥쿼리인프라", "인프라투자금융"),
            ("094800", "맵스리얼티1", "뮤추얼펀드"), ("0205H0", "에스케이증권제14호기업인수목적", "코스닥"),
            ("471800", "에이엘로봇", "코스닥")]
    for code, name, market in rows:
        con.execute("INSERT INTO kiwoom_listing VALUES ('2026-12-21', ?, ?, ?, 1, FALSE)", [code, name, market])
        con.execute("INSERT INTO symbols (id, market, asset_class, subclass, name) VALUES (?, 'KR', 'stock', 'KOSPI', ?)",
                    [code, name])
    con.execute("INSERT INTO symbols (id, market, asset_class, subclass, name) VALUES ('140910', 'KR', 'stock', 'KOSPI', '에이리츠')")
    con.execute("CREATE TABLE px AS SELECT '005930' AS symbol_id, DATE '2026-12-21' AS date, 1.0 AS close, FALSE AS mtt_px")
    build_rs(con, src="px", out="rs", where="TRUE", ind="px")
    assert {r[0] for r in con.execute("SELECT symbol_id FROM v_rs_universe").fetchall()} == {"005930", "471800", "293940", "088980", "140910"}
    load_se_map(con, repo, tmp_path / "missing.csv")
    got = {r[0]: r[1:] for r in con.execute("SELECT code, se_l, se_m, src FROM se_sector_map").fetchall()}
    assert got["293940"] == got["088980"] == got["094800"] == ("금융", "리츠/부동산", "rule")
    assert "0205H0" not in got
    out = capsys.readouterr().out                      # 상장 RS 대상 중 섹터 없는 건 에이엘로봇 하나 (상장폐지 140910 은 안 셈)
    assert "1개: 471800" in out
