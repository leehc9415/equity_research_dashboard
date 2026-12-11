"""스탁이지 분류: 레포 CSV 위에 PC 의 최신(live) 분류를 덮어 se_sector_map 을 만든다 (네트워크 없이)."""
import duckdb

from src.indicators.sector_index import load_se_map


def test_live_overrides_and_adds(tmp_path):
    repo = tmp_path / "repo.csv"
    repo.write_text("code,name,wi26_l,wi26_m,se_l,se_m\n"
                    "005930,삼성전자,IT,반도체,반도체,메모리\n"
                    "000020,동화약품,건강관리,제약,바이오,제약\n", encoding="utf-8")
    live = tmp_path / "live.csv"
    live.write_text("code,name,se_l,se_m,date\n"
                    "471800,에이엘로봇,기계,로봇/자동화,2026-12-11\n"      # 신규상장 → 추가
                    "000020,동화약품,바이오,바이오시밀러,2026-12-11\n", encoding="utf-8")   # 재분류 → live 가 이김
    con = duckdb.connect()
    assert load_se_map(con, repo, live) == 3
    got = {r[0]: r[1:] for r in con.execute("SELECT code, name, se_l, se_m, src FROM se_sector_map").fetchall()}
    assert got == {"005930": ("삼성전자", "반도체", "메모리", "repo"),
                   "000020": ("동화약품", "바이오", "바이오시밀러", "live"),
                   "471800": ("에이엘로봇", "기계", "로봇/자동화", "live")}


def test_no_live_file(tmp_path):
    repo = tmp_path / "repo.csv"
    repo.write_text("code,name,wi26_l,wi26_m,se_l,se_m\n005930,삼성전자,IT,반도체,반도체,메모리\n", encoding="utf-8")
    con = duckdb.connect()
    assert load_se_map(con, repo, tmp_path / "missing.csv") == 1
    assert con.execute("SELECT src FROM se_sector_map").fetchone()[0] == "repo"
