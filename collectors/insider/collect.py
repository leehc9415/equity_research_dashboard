"""내부자 거래공시 수집기 (1단계).

사용 예
  python collect.py                       # 최근 3일 다시 수집 + feed 갱신
  python collect.py --date 20261106       # 하루
  python collect.py --from 20260901 --to 20261106   # 기간(최신 날짜부터, 이미 받은 날은 건너뜀)
  python collect.py --from 20200101 --to 20260806 --data-root D --max-calls 16000 --no-feed   # 과거 백필(날마다 이어서)
  python collect.py --stock 005930 --data-root D --price-db market.duckdb --no-feed   # 종목 하나를 2020년부터 오늘까지(--from/--to 로 변경)
  python collect.py --feed-only           # 수집 없이 feed만 다시 만들기

API 키는 환경변수 OPENDART_API_KEY 또는 이 폴더의 .env 파일에서 읽는다.
"""
import argparse
import datetime as dt
import shutil
import sys
from pathlib import Path

from insider.dart import Dart, LimitExceeded, load_api_key
from insider.feed import build_feed
from insider.pipeline import Store, collect_corp, collect_day

ROOT = Path(__file__).resolve().parent
KST = dt.timezone(dt.timedelta(hours=9))
MIN_FREE = 2.5e9   # 디스크 여유가 이보다 적으면 수집을 멈춘다


def daterange(a: dt.date, b: dt.date):
    d = a
    while d <= b:
        yield d
        d += dt.timedelta(days=1)


def main(argv=None):
    ap = argparse.ArgumentParser(description="OpenDART 내부자 거래공시 수집")
    ap.add_argument("--date")
    ap.add_argument("--stock", help="종목코드 또는 회사명: 이 종목만 기간 전체를 받음")
    ap.add_argument("--from", dest="start")
    ap.add_argument("--to", dest="end")
    ap.add_argument("--recent", type=int, default=3, help="인자 없이 실행할 때 다시 받을 최근 일수")
    ap.add_argument("--force", action="store_true", help="이미 받은 날도 다시 수집")
    ap.add_argument("--feed-days", type=int, default=120, help="feed에 담을 기간(일)")
    ap.add_argument("--feed-only", action="store_true")
    ap.add_argument("--no-feed", action="store_true")
    ap.add_argument("--price-db", help="종가 DuckDB 경로(기본: ../data/market.duckdb 또는 STOCKDB_DB)")
    ap.add_argument("--no-estimate", action="store_true", help="단가 없는 거래의 종가 추정 안 함")
    ap.add_argument("--workers", type=int, default=4, help="원문 동시 다운로드 수")
    ap.add_argument("--no-raw", action="store_true", help="공시 원문 캐시를 저장하지 않음")
    ap.add_argument("--max-calls", type=int, help="이만큼 호출하면 멈춤(같은 키를 쓰는 매일 수집 몫을 남김)")
    ap.add_argument("--data-root", type=Path, default=ROOT, help="data/ 와 .env 가 있는 폴더(기본: 이 폴더)")
    a = ap.parse_args(argv)
    if a.data_root != ROOT and not a.no_feed:
        ap.error("--data-root 는 --no-feed 와 함께 쓴다")

    today = dt.datetime.now(KST).date()
    store = Store(a.data_root, keep_raw=not a.no_raw)

    if not a.feed_only:
        dart = Dart(load_api_key(a.data_root))
        if a.stock:
            collect_corp(dart, store, a.stock, a.start or "20200101", a.end or f"{today:%Y%m%d}", workers=a.workers,
                         price_db=Path(a.price_db) if a.price_db else None)
            print(f"API 호출 {dart.calls}회")
            return
        if a.date:
            dates, force = [dt.datetime.strptime(a.date, "%Y%m%d").date()], True
        elif a.start:
            s = dt.datetime.strptime(a.start, "%Y%m%d").date()
            e = dt.datetime.strptime(a.end, "%Y%m%d").date() if a.end else today
            dates, force = list(daterange(s, e))[::-1], a.force   # 최신 날짜부터
        else:
            dates, force = [today - dt.timedelta(days=i) for i in range(a.recent - 1, -1, -1)], True
        for d in dates:
            ds = f"{d:%Y%m%d}"
            if not force:
                old = store.read_day(ds)
                if old and not any(e.get("retry") for e in old["errors"]):
                    continue
            if a.max_calls and dart.calls >= a.max_calls:
                print(f"호출 {a.max_calls}회를 채워 {ds} 앞에서 멈춥니다. 다음 실행 때 이어서 받습니다.")
                break
            if shutil.disk_usage(a.data_root).free < MIN_FREE:
                sys.exit(f"디스크 여유가 {MIN_FREE / 1e9}GB 아래라 {ds} 앞에서 멈춥니다.")
            try:
                collect_day(dart, store, ds, workers=a.workers)
            except LimitExceeded:
                print("OpenDART 일일 호출 한도에 걸렸습니다. 여기까지 저장하고 멈춥니다. "
                      "다음 실행 때 이어서 받습니다.", file=sys.stderr)
                break
        print(f"API 호출 {dart.calls}회")

    if not a.no_feed:
        from insider.prices import default_db_path
        price_db = None if a.no_estimate else (Path(a.price_db) if a.price_db else default_db_path(ROOT))
        build_feed(ROOT, days=a.feed_days, end=today, price_db=price_db)


if __name__ == "__main__":
    main()
