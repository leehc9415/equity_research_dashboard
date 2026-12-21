from datetime import date
from pathlib import Path
import json
import zipfile
import sys

import duckdb
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cloud_state import pack, restore, load_kiwoom, TABLES, V1_TABLES, KIWOOM_TABLES
from src.prices.kiwoom_kr import DDL as KIWOOM_DDL
from cloud_update import apply_global, inventory, validate_source, delayed_fred_release
from src.prices.db import connect, upsert_prices


def prices(con, dates=('2026-10-29', '2026-10-30'), sid='SPY', factor=1., source='yf'):
    upsert_prices(con, pd.DataFrame({'symbol_id': sid, 'date': [date.fromisoformat(x) for x in dates],
        'close': 100., 'open': 100., 'high': 100., 'low': 100.,
        'adj_factor': factor, 'source': source}))


def test_snapshot_roundtrip_excludes_derived_and_unrelated_tables(tmp_path):
    db = tmp_path / 'source.duckdb'
    with connect(db) as c:
        prices(c)
        prices(c, sid='KRSEC:example', source='sector_idx')
        for table in V1_TABLES[1:]:
            c.execute(f'CREATE TABLE {table} AS SELECT 7 AS marker')
        c.execute(KIWOOM_DDL)
        c.execute("INSERT INTO prices_kiwoom (symbol_id, venue, date, close, upd_rt) VALUES ('005930', 'KRX', '2026-10-30', 100, 0)")
        c.execute('CREATE TABLE private_notes AS SELECT 42 AS not_market_data')
    archive = tmp_path / 'state.zip'
    pack(db, archive)
    target = tmp_path / 'restored.duckdb'
    restore(archive, target)
    with duckdb.connect(str(target), read_only=True) as c:
        assert c.execute('SELECT count(*) FROM prices_daily').fetchone()[0] == 2
        assert c.execute('SELECT marker FROM symbols').fetchone()[0] == 7
        assert not c.execute("SELECT 1 FROM duckdb_tables() WHERE table_name='private_notes'").fetchall()
        assert c.execute('SELECT close, upd_rt FROM prices_kiwoom').fetchone() == (100, 0)
    with pytest.raises(ValueError, match='overwrite'):
        restore(archive, target)


def test_v1_snapshot_restores_with_empty_kiwoom_tables(tmp_path):
    db = tmp_path / 'source.duckdb'
    with connect(db) as c:
        prices(c)
        for table in V1_TABLES[1:]:
            c.execute(f'CREATE TABLE {table} AS SELECT 7 AS marker')
        c.execute(KIWOOM_DDL)
    archive = tmp_path / 'state.zip'
    pack(db, archive)
    v1 = tmp_path / 'v1.zip'
    with zipfile.ZipFile(archive) as src, zipfile.ZipFile(v1, 'w') as dst:
        manifest = json.loads(src.read('manifest.json'))
        manifest['schemaVersion'] = 1
        manifest['tables'] = {t: manifest['tables'][t] for t in V1_TABLES}
        dst.writestr('manifest.json', json.dumps(manifest))
        for t in V1_TABLES:
            dst.writestr(f'{t}.parquet', src.read(f'{t}.parquet'))
    target = tmp_path / 'restored.duckdb'
    restore(v1, target)
    with duckdb.connect(str(target)) as c:
        assert c.execute('SELECT count(*) FROM prices_kiwoom').fetchone()[0] == 0
        c.execute("INSERT OR REPLACE INTO prices_kiwoom (symbol_id, venue, date, close) VALUES ('005930', 'KRX', '2026-10-30', 1)")
        c.execute("INSERT OR REPLACE INTO prices_kiwoom (symbol_id, venue, date, close) VALUES ('005930', 'KRX', '2026-10-30', 2)")
        assert c.execute('SELECT count(*), max(close) FROM prices_kiwoom').fetchone() == (1, 2)


def test_snapshot_tampering_fails_before_creating_database(tmp_path):
    archive = tmp_path / 'bad.zip'
    manifest = {'schemaVersion': 3, 'tables': {t: {'rows': 1, 'sha256': 'wrong'} for t in TABLES}}
    with zipfile.ZipFile(archive, 'w') as z:
        z.writestr('manifest.json', json.dumps(manifest))
        for table in TABLES:
            z.writestr(f'{table}.parquet', b'not valid')
    target = tmp_path / 'restored.duckdb'
    with pytest.raises(ValueError, match='checksum'):
        restore(archive, target)
    assert not target.exists()


def test_incomplete_global_collection_cannot_partially_replace_quotes(tmp_path):
    with connect(tmp_path / 'market.duckdb') as c:
        prices(c)
        before = inventory(c)
        frames = {'SPY': pd.DataFrame({'symbol_id': ['SPY'], 'date': [date(2026, 11, 2)],
            'close': [110.], 'adj_factor': [1.], 'source': ['yf']}), 'QQQ': pd.DataFrame()}
        with pytest.raises(ValueError, match='No valid'):
            apply_global(c, frames, before)
        assert inventory(c) == before


def test_global_provider_cannot_move_latest_date_backwards(tmp_path):
    with connect(tmp_path / 'market.duckdb') as c:
        prices(c)
        stale = pd.DataFrame({'symbol_id': ['SPY'], 'date': [date(2026, 10, 28)],
            'close': [90.], 'adj_factor': [1.], 'source': ['yf']})
        with pytest.raises(ValueError, match='backwards'):
            apply_global(c, {'SPY': stale}, inventory(c))


def test_distribution_adjustment_reaches_older_history_and_is_idempotent(tmp_path):
    with connect(tmp_path / 'market.duckdb') as c:
        prices(c)
        latest = pd.DataFrame({'symbol_id': ['SPY', 'SPY'],
            'date': [date(2026, 10, 30), date(2026, 11, 2)],
            'close': [100., 101.], 'adj_factor': [.9, 1.], 'source': ['yf', 'yf']})
        for _ in range(2):
            apply_global(c, {'SPY': latest}, inventory(c))
            values = c.execute('SELECT adj_factor FROM prices_daily ORDER BY date').fetchall()
            assert [x[0] for x in values] == pytest.approx([.9, .9, 1.])


def test_shrinking_history_is_rejected(tmp_path):
    with connect(tmp_path / 'market.duckdb') as c:
        prices(c)
        before = inventory(c)
        c.execute("DELETE FROM prices_daily WHERE date='2026-10-29'")
        with pytest.raises(ValueError, match='shrank'):
            validate_source(c, before)


def test_only_recent_treasury_fred_release_lag_can_retain_newer_history():
    frame = pd.DataFrame({'date': [date(2026, 10, 30)], 'source': ['fred']})
    baseline = {'UST2Y': (100, date(2026, 11, 2)), 'SPY': (100, date(2026, 11, 2))}
    assert delayed_fred_release('UST2Y', frame, baseline, date(2026, 11, 2))
    assert not delayed_fred_release('SPY', frame, baseline, date(2026, 11, 2))
    assert not delayed_fred_release('UST2Y', frame, baseline, date(2026, 11, 10))
    frame['source'] = 'yf'
    assert not delayed_fred_release('UST2Y', frame, baseline, date(2026, 11, 2))


def test_pc_kiwoom_upload_replaces_only_kiwoom_tables(tmp_path):
    pc = tmp_path / 'pc.duckdb'
    with connect(pc) as c:
        c.execute(KIWOOM_DDL)
        c.execute("INSERT INTO prices_kiwoom (symbol_id, venue, date, close) VALUES ('005930', 'REG', '2026-11-17', 190300), ('005930', 'KRX', '2026-11-17', 189800)")
        c.execute("INSERT INTO se_sector_live VALUES ('471800', '에이엘로봇', '기계', '로봇/자동화', '2026-12-21')")
    archive = tmp_path / 'kiwoom-state.zip'
    pack(pc, archive, KIWOOM_TABLES)
    with zipfile.ZipFile(archive) as z:
        assert set(z.namelist()) == {'manifest.json', 'prices_kiwoom.parquet', 'kiwoom_listing.parquet',
                                     'se_sector_live.parquet'}
    cloud = duckdb.connect()
    cloud.execute(KIWOOM_DDL)
    cloud.execute("INSERT INTO prices_kiwoom (symbol_id, venue, date, close) VALUES ('000660', 'KRX', '2026-11-16', 1)")
    cloud.execute("CREATE TABLE keep AS SELECT 1 AS x")
    load_kiwoom(archive, cloud)
    assert cloud.execute("SELECT venue, close FROM prices_kiwoom ORDER BY venue").fetchall() == [('KRX', 189800), ('REG', 190300)]
    assert cloud.execute("SELECT x FROM keep").fetchone() == (1,)
    # 클라우드도 PC 와 같은 최신 스탁이지 섹터를 받는다
    assert cloud.execute("SELECT code, se_m FROM se_sector_live").fetchall() == [('471800', '로봇/자동화')]
    with pytest.raises(ValueError, match='schema'):
        load_kiwoom(_full_state(tmp_path), cloud)   # a full state is not a Kiwoom upload


def _full_state(tmp_path):
    db = tmp_path / 'full.duckdb'
    with connect(db) as c:
        prices(c)
        for table in V1_TABLES[1:]:
            c.execute(f'CREATE TABLE {table} AS SELECT 7 AS marker')
        c.execute(KIWOOM_DDL)
    archive = tmp_path / 'full.zip'
    pack(db, archive)
    return archive


def test_each_side_keeps_the_other_sides_published_groups(tmp_path):
    """PC(한국)·클라우드(해외) 갱신은 overview.js 에서 자기 그룹만 바꾸고 상대 그룹은 게시본을 유지한다."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'scripts'))
    from cloud_update import keep_published_groups, GLOBAL_GROUPS, KR_GROUPS
    from validate_market_data import read_assignment
    prefix = 'window.DASH_OVERVIEW='
    def write(d, kr, us):
        d.mkdir()
        body = {'generated': 'x', 'groups': [{'id': 'KR_SECTOR', 'asof': kr}, {'id': 'US_SECTOR_ETF', 'asof': us},
                                             {'id': 'MACRO', 'asof': us}]}
        (d / 'overview.js').write_text(prefix + json.dumps(body) + ';\n', encoding='utf-8')
    write(tmp_path / 'published', '2026-11-26', '2026-11-26')
    write(tmp_path / 'pc', '2026-11-27', '2026-11-18')          # PC DB 의 해외 시세는 오래됨
    keep_published_groups(tmp_path / 'pc', tmp_path / 'published', GLOBAL_GROUPS)
    g = {x['id']: x['asof'] for x in read_assignment(tmp_path / 'pc' / 'overview.js', prefix)['groups']}
    assert g == {'KR_SECTOR': '2026-11-27', 'US_SECTOR_ETF': '2026-11-26', 'MACRO': '2026-11-26'}
    write(tmp_path / 'cloud', '2026-11-25', '2026-11-27')       # 클라우드 DB 의 한국 시세가 하루 늦음
    keep_published_groups(tmp_path / 'cloud', tmp_path / 'published', KR_GROUPS)
    g = {x['id']: x['asof'] for x in read_assignment(tmp_path / 'cloud' / 'overview.js', prefix)['groups']}
    assert g == {'KR_SECTOR': '2026-11-26', 'US_SECTOR_ETF': '2026-11-27', 'MACRO': '2026-11-27'}


def test_request_retries_connection_errors_and_rewinds_upload(monkeypatch):
    import io
    import requests
    import cloud_state
    calls = []
    def fake(method, url, data=None, **kw):
        calls.append(data.read())
        if len(calls) < 3:
            raise requests.ConnectionError('[WinError 10014]')
        return 'ok'
    monkeypatch.setattr(cloud_state.requests, 'request', fake)
    monkeypatch.setattr(cloud_state.time, 'sleep', lambda s: None)
    assert cloud_state.request('POST', 'https://x', file=io.BytesIO(b'zip')) == 'ok'
    assert calls == [b'zip'] * 3


def test_sector_members_may_leave_but_not_en_masse(tmp_path):
    """업종 구성 종목은 시총 300억 아래로 내려가거나 재분류되면 빠질 수 있다. 남은 종목 날짜가 뒤로 가거나 한꺼번에 많이 빠지면 막는다."""
    import shutil
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'scripts'))
    from validate_market_data import read_assignment, validate_directory
    published = Path(__file__).resolve().parents[3] / 'dashboard' / 'markets' / 'data'
    old, new = tmp_path / 'old', tmp_path / 'new'
    shutil.copytree(published, old)
    shutil.copytree(published, new)
    sector = next(c['sector'] for g in read_assignment(old / 'overview.js', 'window.DASH_OVERVIEW=')['groups']
                  for c in g['cards'] if c.get('sector'))
    prefix = f'window.DASH_SECTOR=window.DASH_SECTOR||{{}};window.DASH_SECTOR[{json.dumps(sector)}]='

    def rewrite(cards):   # 업종 파일과 overview 의 종목 수를 함께 바꾼다
        detail = read_assignment(old / f'kr_{sector}.js', prefix)
        detail['cards'] = cards
        (new / f'kr_{sector}.js').write_text(prefix + json.dumps(detail, ensure_ascii=False) + ';', encoding='utf-8')
        ov = read_assignment(old / 'overview.js', 'window.DASH_OVERVIEW=')
        for g in ov['groups']:
            for c in g['cards']:
                if c.get('sector') == sector:
                    c['count'] = len(cards)
        (new / 'overview.js').write_text('window.DASH_OVERVIEW=' + json.dumps(ov, ensure_ascii=False) + ';', encoding='utf-8')

    cards = read_assignment(old / f'kr_{sector}.js', prefix)['cards']
    assert len(cards) > 30
    rewrite(cards[1:])                                    # 1종목 빠짐 → 통과
    validate_directory(new, baseline=old)
    rewrite(cards[len(cards) // 4:])                      # 25% 빠짐 → 실패
    with pytest.raises(ValueError, match='disappeared'):
        validate_directory(new, baseline=old)
    back = [dict(c) for c in cards]
    back[0]['date'] = '2000-01-03'                        # 남은 종목 날짜가 뒤로 → 실패
    rewrite(back)
    with pytest.raises(ValueError, match='disappeared'):
        validate_directory(new, baseline=old)
