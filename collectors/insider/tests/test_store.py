"""다시 쓰기 방지와 백필 이어받기 규칙."""
import datetime as dt
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import collect  # noqa: E402
from insider.dart import Dart, DartError  # noqa: E402
from insider.feed import load_corps  # noqa: E402
from insider.pipeline import Store, collect_corp  # noqa: E402
import site_export  # noqa: E402
from site_export import put  # noqa: E402

ROW = dict(rcept_no="20200102000001", rcept_dt="20200102", corp_cls="Y", corp_name="가", corp_code="1",
           report_nm="임원ㆍ주요주주특정증권등소유상황보고서")


class FakeDart:
    def __init__(self, err):
        self.err, self.calls = err, 0

    def list_filings(self, date, ty):
        return [ROW] if ty == "D" else []

    def document(self, no):
        self.calls += 1
        raise self.err


class StoreTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)

    def test_day_kept_when_only_collected_at_differs(self):
        s = Store(self.root)
        s.write_day("20200102", dict(collected_at="a", txs=[1]))
        s.write_day("20200102", dict(collected_at="b", txs=[1]))
        self.assertEqual(s.read_day("20200102")["collected_at"], "a")
        s.write_day("20200102", dict(collected_at="c", txs=[2]))
        self.assertEqual(s.read_day("20200102")["collected_at"], "c")

    def test_raw_roundtrip_and_old_uncompressed(self):
        s = Store(self.root)
        s.put_raw("20200102000001", b"<a/>")
        self.assertEqual(s.get_raw("20200102000001"), b"<a/>")
        s.raw_path("20200102000002").write_bytes(b"<b/>")
        self.assertEqual(s.get_raw("20200102000002"), b"<b/>")

    def test_put_ignores_stamp_only(self):
        f = self.root / "x.js"
        a = 'window.C={"meta":{"generated_at":"1","range":["1","2"],"price_last":"p"},"v":1};'
        put(f, a)
        put(f, a.replace('"generated_at":"1","range":["1","2"]', '"generated_at":"2","range":["2","3"]'))
        self.assertEqual(f.read_text(encoding="utf-8"), a)
        put(f, a.replace('"p"', '"q"'))
        self.assertIn('"q"', f.read_text(encoding="utf-8"))

    def run_backfill(self, dart, *extra):
        with mock.patch.object(collect, "Dart", lambda key: dart), mock.patch.object(collect, "load_api_key"), \
                mock.patch.object(collect, "MIN_FREE", 0):
            collect.main(["--from", "20200102", "--to", "20200103", "--data-root", str(self.root), "--no-feed", *extra])

    def test_export_lists_history_stock_and_drops_old_files(self):
        view, out = self.root / "viewer", self.root / "out"
        for d in (view / "data", view / "cdata", out / "cdata"):
            d.mkdir(parents=True)
        for f in [*site_export.PAGES, "data/main.js", "data/bulk.js"]:
            (view / f).write_text('<script src="common.js"></script>', encoding="utf-8")
        meta = '"meta":{"range":["2020-01-01","2026-12-28"]}'
        (view / "cdata/000001.js").write_text('window.C={"code":"000001","corp":["가"],"old":{},%s};' % meta, encoding="utf-8")
        (view / "cdata/000002.js").write_text('window.C={"code":"000002","corp":["나"],%s};' % meta, encoding="utf-8")
        (out / "cdata/000003.js").write_text("old", encoding="utf-8")
        with mock.patch.object(site_export, "VIEWER", view):
            site_export.export(out)
        self.assertEqual(sorted(p.name for p in (out / "cdata").iterdir()), ["000001.js", "000002.js", "index.js"])
        self.assertRegex((out / "trades.html").read_text(encoding="utf-8"), r'src="common\.js\?v=[0-9a-f]{8}"')
        self.assertIn('["000001","가","2020-01-01"],["000002","나"]', (out / "cdata/index.js").read_text(encoding="utf-8"))

    def test_backfill_retries_connection_errors_only(self):
        for err, again in ((OSError("끊김"), 2), (DartError("014", "없음"), 0)):
            with self.subTest(err=err):
                self.run_backfill(FakeDart(err), "--force")
                d = FakeDart(err)
                self.run_backfill(d)
                self.assertEqual(d.calls, again)

    def test_collect_corp_uses_cached_raw_and_period(self):
        d = FakeDart(DartError("014", "없음"))
        d.find_corp = lambda q: ("00000001", "000001", "가")
        seen = []
        d.list_filings = lambda s, ty, e, corp: seen.append((s, e, corp)) or ([ROW] if ty == "D" else [])
        s = Store(self.root)
        s.put_raw(ROW["rcept_no"], b"<a/>")
        collect_corp(d, s, "가", "20200101", "20261228", log=lambda *_: None)
        self.assertEqual((d.calls, seen[0]), (0, ("20200101", "20261228", "00000001")))
        self.assertEqual(s._read(s.corp_path("000001"))["range"], ["2020-01-01", "2026-12-28"])

    def test_corp_history_adds_later_days_once(self):
        def rec(no, day, code="000001"):
            return dict(rcept_no=no, rcept_dt=day, stock_code=code, form="EXEC", person="홍", date=day, view="insider",
                        event="GIFT_OUT", direction="gift", qty_change=-10, corp_name="가")
        s = Store(self.root)
        a, b, c = rec("1", "2020-01-03"), rec("2", "2020-01-10"), rec("3", "2020-01-10", "000002")
        s._write(s.corp_path("000001"), dict(stock_code="000001", corp_name="가", range=["2020-01-01", "2020-01-05"],
                                             closes={"d": ["2020-01-03"], "c": [100]}, filings=[a], txs=[a], plans=[]))
        s.write_day("20200103", dict(filings=[a], txs=[a], plans=[]))
        s.write_day("20200110", dict(filings=[b, c], txs=[b, c], plans=[]))
        h, = load_corps(self.root, dt.date(2020, 1, 31), {"000001": {"d": ["2020-01-10"], "c": [200]}})
        self.assertEqual([(t["rcept_no"], t["amount"]) for t in h["txs"]], [("1", 1000), ("2", 2000)])

    def test_rate_limit_is_shared_by_threads(self):
        d = Dart("k", pause=0.02)
        t = time.monotonic()
        with ThreadPoolExecutor(6) as ex:
            list(ex.map(lambda _: d._wait(), range(13)))
        self.assertGreaterEqual(time.monotonic() - t, 0.23)

    def test_max_calls_stops_between_days(self):
        self.run_backfill(FakeDart(DartError("014", "없음")), "--max-calls", "1")
        self.assertTrue(Store(self.root).day_path("20200103").exists())   # 최신 날짜부터
        self.assertFalse(Store(self.root).day_path("20200102").exists())


if __name__ == "__main__":
    unittest.main()
