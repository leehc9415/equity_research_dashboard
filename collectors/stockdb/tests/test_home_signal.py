import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.dashboard.home_export import market_signal


def run(closes, vols):
    t = [f"d{i:03d}" for i in range(len(closes))]
    return market_signal(t, closes, closes, closes, vols)


def test_follow_through_after_rally_attempt():
    # 하락 → 저점(d004) → 반등 1일(d005) … 4일째(d008) +2% 거래 증가 = 상승 확인일
    c = [100, 98, 96, 94, 92, 93, 93.5, 94, 95.9, 96]
    v = [10] * 8 + [20, 21]
    s = run(c, v)
    assert s["state"] == "uptrend" and s["ftd_date"] == "d008" and s["low_date"] == "d004"


def test_attempt_day_and_undercut_resets():
    c = [100, 98, 96, 97, 98, 95, 96, 96.5]   # d005 가 저점을 깸 → 새 저점, d006 이 반등 1일
    s = run(c, [10] * len(c))
    assert s["state"] == "correction" and s["low_date"] == "d005" and s["attempt_day"] == 2


def test_distribution_day_needs_drop_and_higher_volume():
    c = [100, 101, 100.5, 100.4]
    s = run(c, [10, 10, 12, 11])   # d002: −0.5% & 거래 증가 → 분산일, d003: 거래 감소 → 아님
    assert s["marks"]["dist"] == ["d002"]
