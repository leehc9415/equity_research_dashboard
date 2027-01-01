"""섹터 지수 (시총가중, 전일 시총 비중으로 매일 리밸런싱).

  섹터 수익률_t = Σ (전일 시총_i × 수익률_i,t) / Σ 전일 시총_i
      수익률_i,t = 수정종가_t / 수정종가_(t-1) - 1  (액면분할·병합에도 지수가 튀지 않음)
  지수_t = 100 × Π (1 + 섹터 수익률)    (데이터 첫 거래일 = 100)

스탁이지 분류로 만든다 (prices_daily 에 저장 → ind_daily·bars 등 지표가 일반 종목처럼 계산됨)
  symbol_id 'SEL:<대분류>' (15개), 'SEM:<중분류>' (47개)   source 'se_sector_idx'
  구성 = se_sector_map (load_se_map: 레포 CSV + 최신 스탁이지 + 리츠 규칙) 의 전 종목. 차트북·RS 랭킹 RRG 에 쓴다.
  (네이버 업종 기반 옛 21개 섹터 'KRSEC:' 는 2026-12-21 에 없앴다)

close = 지수, open/high/low = close (장중 값 없음), value = 구성 종목 거래대금 합,
mcap = 구성 종목 시총 합, volume = 구성 종목 수(참고용)

주의: 현재 구성 종목을 과거에도 그대로 적용하므로 생존 편향이 있다. 추세 확인용.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

BASE = 100.0
SE_CSV = Path(__file__).resolve().parents[2] / "config" / "universe" / "stockeasy_sectors.csv"

SQL = """
CREATE OR REPLACE TEMP TABLE _sec_r AS
WITH m AS (
  SELECT p.symbol_id, p.date, s.sector_id,
         p.close * p.adj_factor AS adj,
         coalesce(p.mcap, p.close * p.shares) AS mcap,
         p.value
  FROM prices_daily p
  JOIN ({members}) s ON s.code = p.symbol_id
  WHERE p.source IN ('marcap', 'naver', 'naver_fix', 'krx_cache', 'krx_daum', 'kiwoom') AND p.close > 0
)
SELECT sector_id, date, symbol_id, mcap, value,
       adj / lag(adj) OVER w - 1 AS r,
       lag(mcap) OVER w          AS w_prev
FROM m
WINDOW w AS (PARTITION BY symbol_id, sector_id ORDER BY date);

CREATE OR REPLACE TEMP TABLE _sec AS
WITH d AS (
  SELECT sector_id, date,
         sum(w_prev * r) FILTER (WHERE r IS NOT NULL AND w_prev > 0)
           / nullif(sum(w_prev) FILTER (WHERE r IS NOT NULL AND w_prev > 0), 0) AS ret,
         count(*)    AS n_members,
         sum(mcap)   AS mcap,
         sum(value)  AS value
  FROM _sec_r
  GROUP BY 1, 2
)
SELECT sector_id AS symbol_id, date, ret, n_members, mcap, value,
       {base} * exp(sum(ln(1 + coalesce(ret, 0))) OVER (PARTITION BY sector_id ORDER BY date)) AS idx
FROM d;

DELETE FROM prices_daily WHERE source = '{source}';
INSERT INTO prices_daily (symbol_id, date, open, high, low, close, ref_price, adj_factor,
                          volume, value, value_is_est, mcap, shares, source, fetched_at)
SELECT symbol_id, date, idx, idx, idx, idx, NULL, 1.0,
       n_members, value, FALSE, mcap, NULL, '{source}', now()
FROM _sec;
"""

SE_MEMBERS = ("SELECT code, 'SEL:' || se_l AS sector_id FROM se_sector_map "
              "UNION ALL SELECT code, 'SEM:' || se_m AS sector_id FROM se_sector_map")
# 리츠·인프라펀드·뮤추얼펀드(키움 시장명)는 스탁이지 종합 RS 목록에 없다 → 레포 CSV 의 기존 리츠 분류를 붙인다
REIT_MARKETS = ("리츠", "인프라투자금융", "뮤추얼펀드")
REIT_SECTOR = ("금융", "리츠/부동산")


def load_se_map(con, path: Path = SE_CSV, live: Path | None = None) -> int:
    """한국 섹터의 단일 출처 se_sector_map 을 만든다 (매번 다시 만듦). 앞 순서가 이긴다:
      1) 레포 CSV: 직접 고치는 분류의 기준 (2026-10-02 스탁이지 구성에서 출발)
      2) 레포 CSV 에 없는 종목(신규상장)만 se_sector_live: 최신 스탁이지 대·중분류(stockeasy-setup-xval 스킬이 '종합 RS' 화면에서 받음).
         PC 에서는 live CSV(데이터 폴더)가 있으면 이 테이블을 그 내용으로 바꾼다. 클라우드는 PC 가 올린
         키움 스냅샷에 든 테이블을 그대로 쓴다 → PC·클라우드가 같은 분류를 본다.
      3) 리츠·인프라·뮤추얼펀드: 분류가 없으면 REIT_SECTOR
    src 열: repo / live / rule."""
    from ..prices.kiwoom_kr import DDL as KIWOOM_DDL
    con.execute(KIWOOM_DDL)                                   # se_sector_live·kiwoom_listing 이 없을 때 빈 테이블
    live = live or LIVE_CSV()
    if live.exists():
        lv = pd.read_csv(live, dtype=str)[["code", "name", "se_l", "se_m", "date"]].dropna(subset=["code", "se_l"])
        lv["code"] = lv["code"].str.zfill(6)
        con.register("_lv", lv.drop_duplicates("code", keep="last"))
        con.execute("""BEGIN; DELETE FROM se_sector_live;
            INSERT INTO se_sector_live SELECT code, name, se_l, nullif(se_m, ''), try_cast(date AS DATE) FROM _lv; COMMIT""")
        con.unregister("_lv")
    con.register("_se", pd.read_csv(path, dtype=str))
    con.execute(f"""CREATE OR REPLACE TABLE se_sector_map AS
        WITH b AS (
          SELECT coalesce(r.code, l.code) AS code, coalesce(l.name, r.name) AS name, r.wi26_l, r.wi26_m,
                 coalesce(r.se_l, l.se_l) AS se_l, coalesce(r.se_m, l.se_m) AS se_m,
                 CASE WHEN r.code IS NULL THEN 'live' ELSE 'repo' END AS src
          FROM _se r FULL JOIN se_sector_live l ON l.code = r.code),
        reit AS (SELECT code, arg_max(name, date) AS name FROM kiwoom_listing
                 WHERE market IN {REIT_MARKETS} GROUP BY 1)
        SELECT * FROM b WHERE b.se_l IS NOT NULL OR b.code NOT IN (SELECT code FROM reit)
        UNION ALL
        SELECT reit.code, reit.name, NULL, NULL, '{REIT_SECTOR[0]}', '{REIT_SECTOR[1]}', 'rule' FROM reit
        WHERE reit.code NOT IN (SELECT code FROM b WHERE se_l IS NOT NULL)""")
    con.unregister("_se")
    # 이름은 종목 마스터(symbols = 키움 최신 이름)에서. CSV·스탁이지 이름은 옛 이름일 수 있다
    if con.execute("SELECT count(*) FROM duckdb_tables() WHERE table_name = 'symbols'").fetchone()[0]:
        con.execute("""UPDATE se_sector_map m SET name = s.name FROM symbols s
                       WHERE s.id = m.code AND s.name IS NOT NULL AND m.name IS DISTINCT FROM s.name""")
    # 섹터 없는 현재 상장 RS 대상 종목 → 로그 (스킬이 아직 못 받은 신규상장). 상장폐지 종목은 화면에 안 나와 뺀다
    miss = con.execute("""SELECT u.symbol_id FROM v_rs_universe u
        JOIN kiwoom_listing k ON k.code = u.symbol_id AND k.date = (SELECT max(date) FROM kiwoom_listing)
        LEFT JOIN se_sector_map m ON m.code = u.symbol_id WHERE m.se_l IS NULL ORDER BY 1""").fetchall() \
        if con.execute("SELECT count(*) FROM duckdb_views() WHERE view_name = 'v_rs_universe'").fetchone()[0] else []
    if miss:
        print(f"  [섹터] 스탁이지 분류 없는 상장 종목(RS 대상) {len(miss)}개: {', '.join(r[0] for r in miss[:15])}")
    return con.execute("SELECT count(*) FROM se_sector_map").fetchone()[0]


def LIVE_CSV() -> Path:   # 데이터 폴더는 실행 때 정해짐(STOCKDB_DATA) → 함수로
    from ..universe.config import DATA_DIR
    return DATA_DIR / "universe" / "stockeasy_sectors_live.csv"


def write_sectors_json(con, out: Path) -> int:
    """공시 캘린더·분기 실적 화면용 {종목코드: [대분류, 중분류]} (dashboard/data/stockeasy-sectors.json).
    se_sector_map 에서 만들어 모든 화면이 같은 분류를 쓴다."""
    import json
    rows = con.execute("SELECT code, se_l, se_m FROM se_sector_map WHERE se_l IS NOT NULL ORDER BY code").fetchall()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"source": "se_sector_map", "sectors": {c: [l, m] for c, l, m in rows}},
                              ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return len(rows)


def _build(con, members: str, source: str) -> int:
    con.execute(SQL.format(members=members, source=source, base=BASE))
    n = con.execute("SELECT count(*) FROM _sec").fetchone()[0]
    con.execute("DROP TABLE IF EXISTS _sec_r; DROP TABLE IF EXISTS _sec;")
    return n


def build_sector_index(con, verbose: bool = True) -> int:
    # 옛 네이버 업종 기반 21개 섹터 지수(KRSEC:, source 'sector_idx')는 2026-12-21 부터 안 쓴다 → 남은 행 정리
    con.execute("DELETE FROM prices_daily WHERE source = 'sector_idx'")
    load_se_map(con)
    n = _build(con, SE_MEMBERS, "se_sector_idx")
    if verbose:
        s = con.execute("""SELECT count(DISTINCT symbol_id), min(date), max(date) FROM prices_daily
                           WHERE source = 'se_sector_idx'""").fetchone()
        print(f"  섹터 지수(se_sector_idx): {s[0]}개, {s[1]} ~ {s[2]}")
    return n


if __name__ == "__main__":
    from ..prices.db import connect
    c = connect()
    build_sector_index(c)
    c.execute("CHECKPOINT")
    c.close()
