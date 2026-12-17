import numpy as np


def _pp_series():
    """상승 추세(200일선 상승) 속 10일선 근처에서, 직전 10일 하락일 최대 거래량보다 큰 거래량으로 오른 날."""
    c = np.r_[np.linspace(100, 160, 240), [160, 159, 160.5, 159.5, 160, 159, 160.2, 159.4, 160.1, 159.6], [161.5]]
    o = np.r_[c[0], c[:-1]]
    h, l = np.maximum(o, c) * 1.003, np.minimum(o, c) * 0.997
    v = np.full(len(c), 1000.0)
    v[-11:-1] = [900, 1500, 800, 1400, 900, 1300, 800, 1200, 900, 1100]  # 하락일 최대 1500
    v[-1] = 2200  # 50일 평균(약 1000)의 2배 이상
    return o, h, l, c, v


def test_pocket_pivot_day():
    from src.dashboard.setup_export import _pocket
    o, h, l, c, v = _pp_series()
    sig, m = _pocket(o, h, l, c, v)
    assert sig[-1] and m["kind"][-1] == 10 and m["vmult"][-1] > 1


def test_pocket_needs_volume_over_down_days():
    from src.dashboard.setup_export import _pocket
    o, h, l, c, v = _pp_series()
    v[-1] = 1400  # 하락일 최대(1500)보다 작음
    assert not _pocket(o, h, l, c, v)[0][-1]
    assert _pocket(o, h, l, c, v, need_vol=False)[0][-1]  # 비교 기준은 거래량 조건이 없음


def test_pocket_needs_2x_50day_volume():
    from src.dashboard.setup_export import _pocket
    o, h, l, c, v = _pp_series()
    v[-1] = 1600  # 하락일 최대(1500)는 넘지만 50일 평균의 2배 미만
    assert not _pocket(o, h, l, c, v)[0][-1]
