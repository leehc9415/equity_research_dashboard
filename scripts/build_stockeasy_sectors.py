"""화면용 섹터 JSON(dashboard/data/stockeasy-sectors.json)을 DB 의 se_sector_map 에서 다시 만든다.
매일 PC 게시(collectors/stockdb/local_publish.py)가 같은 일을 하므로 손으로 돌릴 일은 거의 없다.

    STOCKDB_DATA=<데이터 폴더> python scripts/build_stockeasy_sectors.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'collectors/stockdb'))

import duckdb  # noqa: E402
from src.indicators.sector_index import write_sectors_json  # noqa: E402
from src.prices.db import DB_PATH  # noqa: E402

OUT = ROOT / 'dashboard/data/stockeasy-sectors.json'
with duckdb.connect(str(DB_PATH), read_only=True) as con:
    print(f'{write_sectors_json(con, OUT)} stocks -> {OUT.relative_to(ROOT)}')
