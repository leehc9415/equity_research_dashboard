"""차트 셋업 탭 데이터 → site/data/setup.js

장마감 일봉(수정주가)으로 7가지 셋업을 최근 20거래일 동안 매일 판정하고, 마지막 날 걸린 종목을 보낸다.
같은 셋업에 며칠째 연속으로 걸려 있는지(신규 / N일째)도 함께 계산한다.
대상: 코스피·코스닥 보통주(스팩·우선주 제외). 시총·거래대금 하한은 화면에서.

셋업 정의
  gap    거래량 동반 갭상승   시가 > 전일 고가 & 종가 ≥ 전일 종가 +3% & 거래량 ≥ 직전 50일 평균 × 2
  lead   RS 선두              MTT 충족 & RS ≥ 78 & RS 1M ≥ 78 & 종가 ≥ 전일까지 52주 고가 × 0.80 & 시총 ≥ 2,000억 & 당일 거래대금 ≥ 40억
                              (20일 평균 거래대금은 조건 아님. 우리 RS 는 스탁이지 화면보다 약 1 낮아 화면 80 ≈ 우리 78)
                              (스탁이지 '강세 선두' 24일 267건: 스탁이지 최저 20일 대금 16.4억·당일 31.5억, 2026-12-11)
  trend  추세 시작 v2         MTT 가격 8조건(상장 250일 이상) & 52주 저점 대비 +30~+150% & 전일까지 52주 고가 대비 −20% 이내
                              & 종가 ≤ 50일선 × 1.35 & RS 3M ≥ 80 & 시총 ≥ 500억 & 당일 거래대금 ≥ 4억 & 리츠·외국주 제외 (RS 12M·1M 조건 없음)
                              (스탁이지 '추세 시작' 11-20~12-24 271건 원점 재분석, 12-16~12-24 재현 99%·정밀 56→88%, 2026-12-27)
  vcp    VCP(돌파 대기)       스윙 고점·저점 = 앞뒤 3일 중 최고 고가·최저 저가(뒤 3일 지나야 확정). 피봇 = 마지막 확정 스윙 고점의 고가.
                              수축 파동 = 최근 120거래일 최고가 날부터 센 스윙 고점 수(2026-12-15: 65→120, 네오팜 7회·방림 3회 재현). 마지막 수축 = 1 − 피봇 이후 최저 저가 ÷ 피봇.
                              조건: 이평 정배열(종가>50·150·200일선, 50>150>200일선, 200일선 상승) & 종가 ≥ 전일까지 52주 고가 × 0.8
                              & 파동 3회 이상 & 마지막 수축 ≤ 10% & 피봇 대비 −6~+3% & 거래량 수축(10일/직전 50일) ≤ 1.0
                              & 고저폭 수축(최근 10일 평균 (고가−저가)/종가 ÷ 최근 50일 평균) ≤ 0.95
                              & 시총 ≥ 1,500억 & 당일 거래대금 ≥ 3억, RS 조건 없음
                              (v2 2026-12-27: 스탁이지 42행·11종목 원점 재분석, 12-16~12-24 재현 21/21·정밀 42→58%)
  cup    컵위드핸들 v3        (스탁이지 '컵위드핸들' 113행 재현, 자세한 정의는 _cup_eval)
                              피봇 = 5거래일 이상 지난 가장 최근 '앞뒤 5일 최고 고가'. 왼쪽 고점 = 주봉 고가가 앞뒤 4주 최고인 주를
                              가까운 것부터 보며 오늘까지 34거래일 이상·조정폭 10~35%·회복률(종가/왼쪽 고점) 85~125%·바닥이 피봇 5일 전
                              을 처음 만족하는 것. 핸들 ≤ 15%·피봇 5~30일 전·피봇 대비 −10~+5%·돌파 ≤ 10%·핸들 저점이 컵의 20% 위
                              · 왼쪽 고점 ≤ 피봇 × 1.08 · RS ≥ 65 · 시총 ≥ 200억
  htf    HTF 급등 깃발        최근 42거래일 고점이 그 전 저점 대비 +50% 이상 · 고점 이후 하락 ≤25% · 종가>50일선 (고점 경과일 제한 없음, 42일 창 안)
                              · 최근 10일 평균 거래량 / 그 전 50일 평균 ≤1.10 · 최근 10일 평균 고저폭(고가−저가)/종가 / 그 전 60일 평균 ≤1.4
                              · RS ≥ 80 · 시총 ≥ 300억 (스탁이지 최저 318억, 300억 아래 후보 → 스탁이지 0; 고저폭 수축 최대 1.39, 2026-12-11)
                              · 종가 ≥ 전일까지 52주 고가 × 0.8 · 최근 250거래일 안에 거래정지(거래량 0)일 없음
                                (스탁이지 픽 88건 전부 충족, 추가 169→38건, 2026-12-11)
  ipo    IPO 셋업             상장 후 250거래일 이내 & 오늘 종가가 첫날 시가의 85% 이상 100% 미만
                              & 오늘 거래량 ≤ 직전 20거래일(상장일 포함) 평균 × 0.6 & |등락률| ≤ 4%
                              (첫날 시가 바로 밑에서 거래량이 마르며 조용히 쉬는 날. v2 2027-01-01: 스탁이지 38일·신규상장 90종목
                               3,127건 중 표시 4건 전부 재현, 추가 1건. v1 '−10% 이탈 후 −7~0%' 는 2/4·추가 6)
  weekv  주봉 거래량 급증 상승 최근 5거래일 거래량 ≥ 직전 50일의 5일 평균 × 2 & 최근 5거래일 수익률 ≥ +5%
  pocket 포켓피봇             모랄레스·캐처. 자세한 정의는 _pocket (원전에 없는 수치는 2026-12-18 초안)
                              RS ≥ 70, 신호일부터 3거래일 동안 종가가 10일선 위면 유지

MTT(미너비니 트렌드 템플릿) = 종가>150·200일선, 150일선>200일선, 200일선 1개월 상승, 50일선>150·200일선,
                             종가>50일선, 종가 ≥ 52주 저가×1.3, 종가 ≥ 전일까지 52주 고가×0.75, RS ≥ 70
"""
from __future__ import annotations

import numpy as np
import pandas as pd

DAYS = 20          # 판정하는 최근 거래일 수 (연속 일수 계산용)
HIST = 420         # 지표 계산에 쓰는 과거 거래일 수
SPARK = 60

# 셋업별 유동성 기준 (시총 억, 직전 20일 평균 거래대금 억, 당일 거래대금 억). 스탁이지 교차검증에서
# '선 아래 종목을 스탁이지가 하나도 안 고른' 증거가 충분히 쌓인 셋업만 넣는다.
LIQ = {"lead": (2000, 0, 40), "trend": (500, 0, 4), "cup": (200, 0, 0), "vcp": (1500, 0, 3), "htf": (300, 0, 0), "pocket": (1000, 0, 20)}

SETUPS = [
    ("gap", "거래량 동반 갭상승", "전일 고가 위로 갭을 띄우고 3% 이상 오르며 거래량이 50일 평균의 2배 이상"),
    ("lead", "RS 선두", "추세 템플릿을 충족하며 RS·1개월 RS 모두 78 이상, 52주 고점 근처의 시장 주도주 (시총 2,000억·당일 거래대금 40억 이상)"),
    ("trend", "추세 시작", "이평 정배열 상승 추세에서 52주 저점 대비 +30~150%, 52주 고점 −20% 이내, 50일선에서 35% 넘게 벌어지지 않고 3개월 RS 80 이상인 종목 (시총 500억·당일 거래대금 4억 이상)"),
    ("vcp", "VCP", "최근 고점 이후 3번 이상 수축하고 마지막 수축 10% 이하, 거래량과 하루 변동폭이 줄어든 채 피봇 −6~+3% 자리 (시총 1,500억·당일 거래대금 3억 이상)"),
    ("cup", "컵위드핸들", "상승 추세(이평 정배열·200일선 상승) 속 7주 이상·10~35% 조정 컵을 85~125% 회복한 뒤 5~30일 핸들(깊이 15% 이내)에서 피봇 −10~+5% 자리 (RS 65·시총 200억 이상)"),
    ("htf", "HTF 급등 깃발", "8주 안에 50% 넘게 급등한 뒤 고점 대비 25% 이내에서 거래량·변동폭이 줄며 숨 고르는 종목 (RS 80·시총 300억 이상, 52주 고점 −20% 이내, 1년 내 거래정지 이력 없음)"),
    ("ipo", "IPO 셋업", "상장 1년 이내, 첫날 시가 바로 밑(−15% 이내)에서 거래량이 20일 평균의 0.6배 이하로 줄고 등락 ±4% 안에서 쉬는 종목"),
    ("weekv", "주봉 거래량 급증 상승", "최근 1주(5거래일) 거래량이 평소 2배 이상 터지며 5% 이상 상승"),
    ("pocket", "포켓피봇", "상승 추세(200일선 상승·50일선 위) 속 10일선 근처에서(또는 50일선을 뚫고) 오르며, 거래량이 직전 10일 하락일 최대 거래량 이상이면서 50일 평균의 2배 이상 (V자·쐐기 뒤 제외, RS 70·시총 1,000억·당일 거래대금 20억 이상, 신호 후 3거래일·10일선 위일 때까지 표시)"),
]


def _ma(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(x), np.nan)
    if len(x) >= n:
        c = np.cumsum(np.insert(x, 0, 0.0))
        out[n - 1:] = (c[n:] - c[:-n]) / n
    return out


def _roll(x: np.ndarray, n: int, fn) -> np.ndarray:
    s = pd.Series(x)
    return getattr(s.rolling(n, min_periods=1), fn)().to_numpy()


def _zigzag(hi: np.ndarray, lo: np.ndarray, th: float = 0.04):
    """첫 봉(고점)에서 시작하는 지그재그: [(종류, 인덱스, 가격)], 마지막 진행 중 구간 포함."""
    piv = [("H", 0, hi[0])]
    trend, ext_i, ext = -1, 0, lo[0]
    for i in range(1, len(hi)):
        if trend < 0:
            if lo[i] < ext:
                ext, ext_i = lo[i], i
            if hi[i] >= ext * (1 + th):
                piv.append(("L", ext_i, ext)); trend, ext, ext_i = 1, hi[i], i
        else:
            if hi[i] > ext:
                ext, ext_i = hi[i], i
            if lo[i] <= ext * (1 - th):
                piv.append(("H", ext_i, ext)); trend, ext, ext_i = -1, lo[i], i
    piv.append(("L" if trend < 0 else "H", ext_i, ext))
    return piv


def _atrp(hi, lo, c, t, n=50):
    """최근 n일 평균 ATR% (True Range / 종가)."""
    i0 = max(1, t - n + 1)
    pc = c[i0 - 1:t]
    tr = np.maximum(hi[i0:t + 1] - lo[i0:t + 1], np.maximum(abs(hi[i0:t + 1] - pc), abs(lo[i0:t + 1] - pc)))
    return float(np.mean(tr / c[i0:t + 1]))


def _czz(c, th):
    """종가 지그재그: 종가가 직전 극점 대비 th 이상 되돌리면 그 극점을 확정. [(종류, 인덱스)]"""
    piv, trend, hi_i, lo_i = [], 0, 0, 0
    for i in range(1, len(c)):
        if c[i] > c[hi_i]:
            hi_i = i
        if c[i] < c[lo_i]:
            lo_i = i
        if trend >= 0 and c[i] <= c[hi_i] * (1 - th) and hi_i < i:
            piv.append(("H", hi_i)); trend, lo_i = -1, i
        elif trend <= 0 and c[i] >= c[lo_i] * (1 + th) and lo_i < i:
            piv.append(("L", lo_i)); trend, hi_i = 1, i
    return piv


def _swing_flags(hi, lo, n=3):
    """앞뒤 n일 안에서 최고 고가(같은 값 허용)인 날 = 스윙 고점, 최저 저가인 날 = 스윙 저점. 뒤 n일이 지나야 확정."""
    N = len(hi)
    isP, isT = np.zeros(N, bool), np.zeros(N, bool)
    for i in range(n, N - n):
        isP[i] = hi[i] >= hi[i - n:i].max() and hi[i] >= hi[i + 1:i + n + 1].max()
        isT[i] = lo[i] <= lo[i - n:i].min() and lo[i] <= lo[i + 1:i + n + 1].min()
    return isP, isT


def _rng_contract(hi, lo, c, t):
    """고저폭 수축 = 최근 10일 평균 (고가−저가)/종가 ÷ 최근 50일 평균 (오늘 포함). 50일 미만이면 nan.
    VCP v2 조건 ≤ 0.95 (2026-12-27: 스탁이지 돌파 대기 최대 0.918, 0.95 초과 후보 18행은 스탁이지 0)."""
    if t < 50:
        return np.nan
    r = (hi[t - 49:t + 1] - lo[t - 49:t + 1]) / c[t - 49:t + 1]
    b = r.mean()
    return r[-10:].mean() / b if b > 0 else np.nan


def _vcp(hi, lo, c, v, t, flags=None):
    """VCP(돌파 대기) — 스탁이지 화면 13행의 피봇·마지막 수축·피봇 대비·거래량 수축(13/13·10/10)과 파동 수(12/13)를 재현 (2026-12-11).

    스윙 고점·저점: 앞뒤 3일 중 최고 고가·최저 저가, 오늘 기준 3일 전까지만 확정. 연속된 같은 종류는 더 극단인 쪽만 남김.
    피봇 = 마지막 확정 스윙 고점의 고가(새 고점도 뒤 3일이 지나기 전에는 피봇이 아님).
    수축 파동 = 최근 120거래일 최고가 날부터 센 스윙 고점 수(2026-12-15: 65→120 — 스탁이지 18건 중 17건 일치, 창 84~146일 사이), 각 수축 깊이 = 스윙 고점 → 다음 스윙 저점.
    마지막 수축 = 1 − 피봇 다음 날~오늘 최저 저가 ÷ 피봇. 거래량 수축 = 최근 10일 평균 ÷ 그 앞 50일 평균.
    조건: 파동 3회 이상 · 마지막 수축 ≤ 10% · 피봇 대비 −6~+3% · 거래량 수축 ≤ 1.0.
    추세(이평 정배열·52주 고가 × 0.8)·고저폭 수축(_rng_contract ≤ 0.95)·시총·거래대금은 build() 에서 건다.
    """
    if t < 60:
        return None
    isP, isT = flags if flags is not None else _swing_flags(hi, lo)
    lo_i = max(0, t - 130)
    ev = [(i, "P") for i in range(lo_i, t - 2) if isP[i]] + [(i, "T") for i in range(lo_i, t - 2) if isT[i]]
    if not any(k == "P" for _, k in ev):
        return None
    ev.sort(key=lambda x: (x[0], x[1] == "T"))
    sq = []
    for i, k in ev:
        if sq and sq[-1][1] == k:
            j = sq[-1][0]
            if (k == "P" and hi[i] > hi[j]) or (k == "T" and lo[i] < lo[j]):
                sq[-1] = (i, k)
        else:
            sq.append((i, k))
    st = max(0, t - 119)
    s0 = st + int(np.argmax(hi[st:t + 1]))
    sub = [(i, k) for i, k in sq if i >= s0]
    waves = sum(k == "P" for _, k in sub)
    p = max(i for i, k in ev if k == "P")
    pivot = hi[p]
    last = 1 - lo[p + 1:t + 1].min() / pivot if p < t else 0.0
    gap = c[t] / pivot - 1
    base = v[t - 59:t - 9].mean()
    vr = v[t - 9:t + 1].mean() / base if base > 0 else np.nan
    if not (waves >= 3 and last <= 0.10 and -0.06 <= gap <= 0.03 and vr <= 1.0):
        return None
    deps = [1 - lo[b[0]] / hi[a[0]] for a, b in zip(sub, sub[1:]) if a[1] == "P" and b[1] == "T" and b[0] < p] + [last]
    return {"n": int(waves), "depths": [round(float(d) * 100, 1) for d in deps[-4:]], "pivot": float(pivot),
            "pgap": float(gap) * 100, "last": float(last) * 100, "vr": float(vr)}


def _swings(hi, lo, th=0.04):
    """지그재그 스윙: [(종류, 인덱스, 가격)]. 마지막 진행 중 극점은 확정되지 않았으므로 제외."""
    piv, trend = [], 0
    hi_i, lo_i = 0, 0
    for i in range(1, len(hi)):
        if hi[i] > hi[hi_i]:
            hi_i = i
        if lo[i] < lo[lo_i]:
            lo_i = i
        if trend >= 0 and lo[i] <= hi[hi_i] * (1 - th) and hi_i < i:
            if trend == 0 or not piv or piv[-1][0] != "H":
                piv.append(("H", hi_i, hi[hi_i]))
            trend, lo_i = -1, i
        elif trend <= 0 and hi[i] >= lo[lo_i] * (1 + th) and lo_i < i:
            if trend == 0 or not piv or piv[-1][0] != "L":
                piv.append(("L", lo_i, lo[lo_i]))
            trend, hi_i = 1, i
    return piv


def _cup_eval(hi, lo, c, t, dates=None):
    """컵위드핸들 v3 (스탁이지 '컵위드핸들' 화면 113행 역산, 2026-12-11) → (결과 dict | None, 탈락 이유 | None).

    정의(화면 값과 대조):
      피봇 = 5거래일 이상 지난 날 중 가장 최근의 '앞뒤 5일 최고 고가'(106/113). 새 고점도 5일이 지나야 피봇.
      왼쪽 고점 = 주봉 고가가 앞뒤 4주 안에서 최고인 주(그 주의 고가일)를 가까운 것부터 거슬러 보며, 아래를 처음 모두
        만족하는 것(108/113): 오늘까지 34거래일 이상 · 조정폭 10~35% · 회복률 85~125% · 바닥이 피봇보다 5거래일 이상 앞.
        (2026-12-21: 회복률 상한 110→125% — 케이씨 12-11~12-21 화면 회복률 112~122% 재현, 누적 31일 스탁이지 183/183)
      컵 조정폭 = 1 − (왼쪽 고점~피봇 최저 저가 ÷ 왼쪽 고점 고가), 회복률 = 종가 ÷ 왼쪽 고점 고가,
      핸들 깊이 = 1 − (피봇 이후 최저 저가 ÷ 피봇).
    조건: 추세(200일선 상승·50>150>200일선·종가>150·200일선·종가 ≥ 50일선×0.97·전일까지 52주 고가×0.8) · 피봇 5~30일 전 ·
      핸들 ≤ 15% · 피봇 이후 고가 ≤ 피봇×1.10 · 종가가 피봇 −10~+5% · 핸들 저점이 컵(바닥~왼쪽 고점)의 20% 위 ·
      왼쪽 고점 ≤ 피봇×1.08. 스탁이지 115행 전부 통과, 하루 추가 약 11개(이전 v2 약 22개).
    RS ≥ 65 · 시총 ≥ 200억은 build() 에서 건다. dates(일자 배열)가 없으면 5거래일 묶음을 주봉으로 쓴다.
    """
    if t < 250:
        return None, "상장 250일 미만"
    ma = lambda n, k=t: c[k - n + 1:k + 1].mean()
    m50, m150, m200, m200b = ma(50), ma(150), ma(200), ma(200, t - 21)
    h52 = hi[t - 250:t].max()  # 전일까지 52주 고가 (2026-12-21)
    for msg, ok in (("200일선 하락", m200 >= m200b), ("50일선<150·200일선", m50 > m150 and m50 > m200),
                    ("종가<150일선", c[t] > m150), ("150일선<200일선", m150 > m200), ("종가<200일선", c[t] >= m200),
                    ("종가<50일선×0.97", c[t] >= 0.97 * m50), ("종가<52주 고가×0.8", c[t] >= 0.8 * h52)):
        if not ok:
            return None, msg
    ip = next((j for j in range(t - 5, max(0, t - 120), -1) if hi[j] >= hi[max(0, j - 5):j + 6].max()), None)
    if ip is None or t - ip > 30:
        return None, "피봇(5~30일 전 앞뒤 5일 최고 고가) 없음"
    pv = hi[ip]
    hl = lo[ip + 1:t + 1].min()
    hd, gap, brk = 1 - hl / pv, c[t] / pv - 1, hi[ip + 1:t + 1].max() / pv - 1
    if hd > 0.15:
        return None, f"핸들 깊이 {hd * 100:.1f}% (>15%)"
    if brk > 0.10:  # 2026-12-27: 8→10% (코스맥스비티아이 12-24 스탁이지 피봇 29,600 이후 +9.6%, 추가 하루 약 0.1개)
        return None, f"피봇 {pv:,.0f} 이후 +10% 넘게 돌파"
    if not (-0.10 <= gap <= 0.05):
        return None, f"피봇 {pv:,.0f} 대비 {gap * 100:+.1f}% (허용 −10~+5%)"
    # 주봉: 일자가 있으면 금요일 마감 주, 없으면 오늘부터 거꾸로 5거래일 묶음
    if dates is not None:
        wk = pd.to_datetime(pd.Series(dates[:t + 1])).dt.to_period("W-FRI").astype(str).to_numpy()
    else:
        wk = (np.arange(t + 1) - (t + 1) % 5) // 5
    bounds = np.flatnonzero(np.r_[True, wk[1:] != wk[:-1]])
    wi = [(a, b - 1) for a, b in zip(bounds, list(bounds[1:]) + [t + 1])]
    wh = np.array([hi[a:b + 1].max() for a, b in wi])
    for w in range(len(wi) - 1, -1, -1):
        a, b = wi[w]
        j = a + int(np.argmax(hi[a:b + 1]))
        if j >= ip - 2:
            continue
        if j < ip - 500:
            break
        if wh[w] < wh[max(0, w - 4):w + 5].max():
            continue
        lp = hi[j]
        ib = j + int(np.argmin(lo[j:ip + 1]))
        b0 = lo[ib]
        dep, rec = 1 - b0 / lp, c[t] / lp
        if t - j >= 34 and 0.10 <= dep <= 0.35 and 0.85 <= rec <= 1.25 and ip - ib >= 5:
            hpos = (hl - b0) / (lp - b0) if lp > b0 else np.nan
            if not (hpos >= 0.2):
                return None, f"핸들 저점이 컵 아래쪽 ({hpos * 100:.0f}% < 20%)"
            if lp > pv * 1.08:
                return None, "왼쪽 고점 > 피봇×1.08"
            return {"depth": dep * 100, "rec": rec * 100, "pivot": pv, "pgap": gap * 100, "hdepth": hd * 100,
                    "rpk": (hi[ib:ip + 1].max() / pv - 1) * 100, "weeks": (ip - j) / 5, "hdays": t - ip}, None
    return None, "왼쪽 고점(7주 이상·조정폭 10~35%·회복률 85~125%) 없음"


def _cup(hi, lo, c, t, dates=None):
    return _cup_eval(hi, lo, c, t, dates)[0]


def _ipo(o0, c, lo, t, v=None):
    """IPO 셋업 v2 (2027-01-01) — 첫날 시가 바로 밑에서 거래량이 마르며 조용히 쉬는 날.

    · 오늘 종가가 첫날 시가의 85% 이상 100% 미만
    · 오늘 거래량 ≤ 직전 20거래일(상장일 포함) 평균 × 0.6
    · |등락률| ≤ 4%
    스탁이지 화면 38일(2026-11-02~12-30) × 신규상장 90종목 3,127건에서 표시 4건(엘리스 11-11, 에이엘로봇 12-07,
    래블업 12-22·12-23) 전부 재현, 추가 1건(스카이랩스 11-09). 표본 4건이라 문턱은 바뀔 수 있음.
    v1(−10% 이탈 경험·전일<시가·오늘 −7~0%)은 2/4·추가 6 — 티앤이코리아 12-30(+9.8%·거래량 0.73배) 등.
    상장 250거래일 이내는 build() 에서 건다. v 가 없으면(옛 호출) 판정하지 않는다.
    """
    if t < 2 or v is None:
        return None
    r = c[t] / o0
    vb = v[max(0, t - 20):t].mean()
    if not (0.85 <= r < 1.0 and vb > 0 and v[t] <= 0.6 * vb and abs(c[t] / c[t - 1] - 1) <= 0.04):
        return None
    return {"days": t + 1, "vsopen": (r - 1) * 100, "open0": o0, "low": (lo[1:t + 1].min() / o0 - 1) * 100,
            "vr": v[t] / vb, "chg": (c[t] / c[t - 1] - 1) * 100}

def _htf(h, l, c, v, t, ma50):
    """HTF 급등 깃발 (High Tight Flag) — 스탁이지 '8주 상승률·고점 대비·거래량 수축·고저폭 수축'과 같은 정의로 계산.

    깃대: 최근 42거래일 최고가(고점) / 그 구간 시작~고점 사이 최저가 − 1 ≥ 50%
    깃발: 고점 이후 최저가 기준 고점 대비 하락 ≤ 25%, 종가 > 50일선. 고점 경과일 제한 없음(42일 창 안이면 됨 —
          스탁이지가 고점 20~22일 전 종목도 고름, 2026-11-26·27)
    수축: 최근 10일 평균 거래량 / 그 전 50일 평균 ≤ 1.10,
          최근 10일 평균 (고가−저가)/종가 / 그 전 60일 평균 ≤ 1.40 (스탁이지 최대 1.39 — 2026-12-11)
    (스탁이지 화면 수치와 대조: 상승률·고점 대비·거래량 수축은 일치, 고저폭 수축만 평균 0.03·최대 0.09 차이 —
     고가·저가 데이터 차이로 보임(거래량은 같음). 기준선 근처 종목은 판정이 갈릴 수 있음 — 2026-11-28)
    RS ≥ 80 은 build() 에서, 시총 300억은 LIQ 로 건다.
    """
    W = 42
    if t < 70:
        return None
    ip = t - W + 1 + int(np.argmax(h[t - W + 1:t + 1]))
    pk, age = h[ip], t - ip
    up = pk / l[t - W + 1:ip + 1].min() - 1
    pull = 1 - l[ip:t + 1].min() / pk
    vb = v[t - 59:t - 9].mean()
    rr = (h - l) / c
    rb = rr[t - 69:t - 9].mean()
    volc = v[t - 9:t + 1].mean() / vb if vb > 0 else np.nan
    rngc = rr[t - 9:t + 1].mean() / rb if rb > 0 else np.nan
    if not (up >= 0.50 and pull <= 0.25 and c[t] > ma50 and volc <= 1.10 and rngc <= 1.40):
        return None
    return {"up": up * 100, "pull": pull * 100, "age": int(age), "volc": volc, "rngc": rngc, "peak": pk}


def _trend(c, h52p, l52, ma50, mtt_px, rs3m):
    """추세 시작 v2 (2026-12-27 원점 재분석, 스탁이지 11-20~12-24 271건).

    c·h52p·l52·ma50 은 그날 값(종가, 전일까지 52주 고가, 52주 저가, 50일선), mtt_px 는 MTT 가격 8조건(상장 250일 이상),
    rs3m 은 그날 3개월 RS.
    52주 저점 대비 +30~+150% · 전일까지 52주 고가 대비 −20% 이내 · 종가 ≤ 50일선×1.35 · RS 3M ≥ 80.
    - RS 3M: 11-20 이후 스탁이지 종목 최솟값이 정확히 80 (같은 종목이 80 경계로 들락날락).
    - 52주 고가 ×0.80(v1 0.79): 스탁이지 최저 0.805. (0.82 는 근거가 롯데손해보험 한 종목이라 되돌림, 2026-12-27)
    - RS 12M·RS 1M 은 조건 아님(스탁이지 76~95, 6~98).
    시총 500억·당일 거래대금 4억(v1 3억, 3~4억 구간 스탁이지 10%·4~5억 55%)은 LIQ, 리츠·외국주 제외는 build() 에서.
    """
    if not (mtt_px and np.isfinite(h52p) and rs3m >= 80 and 1.3 <= c / l52 <= 2.5 and c >= 0.80 * h52p and c <= 1.35 * ma50):
        return None
    return {"gap52": (c / h52p - 1) * 100, "upl": (c / l52 - 1) * 100}


def trend_excluded(con) -> set:
    """추세 시작에서 빼는 종목 코드: 리츠(이름 끝 '리츠' 또는 스탁이지 중분류 '리츠/부동산'), 외국기업(코드 9로 시작)."""
    rows = con.execute("""SELECT s.id FROM symbols s LEFT JOIN se_sector_map m ON m.code = s.id
        WHERE s.name LIKE '%리츠' OR m.se_m = '리츠/부동산' OR s.id LIKE '9%'""").fetchall()
    return {r[0] for r in rows}


def _pocket(o, h, l, c, v, need_vol: bool = True):
    """포켓피봇(모랄레스·캐처) 전 기간 판정 → (신호 bool 배열, 지표 dict of 배열). 2026-12-18 초안.

    원전: 오른 날 거래량 ≥ 직전 10거래일 하락일 거래량의 최대, 10일선 근처(또는 50일선을 뚫고 올라옴),
          50일선 위, 장기 하락 추세 아님, V자·쐐기 뒤는 피함, 종가가 하루 범위 아래쪽 절반이면 경고.
    수치(원전에 없어 우리가 정함): 10일선형 = 저가 ≤ 10일선×1.02 & 10일선 ≤ 종가 ≤ 10일선×1.05,
          50일선형 = 전일 종가 < 전일 50일선 & 종가 ≥ 50일선. 추세 = 종가 > 200일선 & 200일선 > 21일 전.
          V자 배제 = 오늘 종가 ≤ 직전 10일 최저가 × 1.15 (10일선형은 직전 10일 종가가 모두 50일선×0.97 이상도).
          쐐기 배제 = 직전 5일 중 4일 이상 상승인데 그 5일 평균 거래량 < 직전 50일 평균.
          거래량은 직전 50일 평균의 2배 이상도 (2026-12-18 눈 검증·10년 검증으로 추가).
          캔들 = 종가가 하루 범위 위쪽 절반. 하락일이 10일 동안 없으면 제외. RS 는 부르는 쪽에서 건다.
    need_vol=False 는 검증용 비교 기준(거래량 조건만 뺀 같은 자리).
    """
    s = lambda x: pd.Series(x)
    pc = np.r_[np.nan, c[:-1]]
    ma10, ma50, ma200 = _ma(c, 10), _ma(c, 50), _ma(c, 200)
    dvol = np.where(c < pc, v, 0.0)
    maxd = s(dvol).shift(1).rolling(10).max().to_numpy()
    nd = s((c < pc).astype(float)).shift(1).rolling(10).sum().to_numpy()
    v50 = s(v).shift(1).rolling(50).mean().to_numpy()
    lo10 = s(l).shift(1).rolling(10).min().to_numpy()
    r50min = s(c / ma50).shift(1).rolling(10).min().to_numpy()
    up5 = s((c > pc).astype(float)).shift(1).rolling(5).sum().to_numpy()
    v5 = s(v).shift(1).rolling(5).mean().to_numpy()
    with np.errstate(invalid="ignore", divide="ignore"):
        rng = np.where(h > l, (c - l) / (h - l), 0.0)
        t10 = (l <= ma10 * 1.02) & (c >= ma10) & (c <= ma10 * 1.05) & (r50min >= 0.97)
        t50 = (pc < np.r_[np.nan, ma50[:-1]]) & (c >= ma50)
        sig = ((c > pc) & (nd >= 1) & (v > 0) & (((v >= maxd) & (v >= 2 * v50)) | (not need_vol)) & (t10 | t50) & (c >= ma50)
               & (c > ma200) & (ma200 > np.r_[np.full(21, np.nan), ma200][:len(ma200)])   # 21거래일 전 200일선 (상장 21일 미만도 길이 유지)
               & (c <= lo10 * 1.15) & ~((up5 >= 4) & (v5 < v50)) & (rng >= 0.5))
        m = {"kind": np.where(t10, 10, 50), "vmult": v / maxd, "d10": (c / ma10 - 1) * 100,
             "d50": (c / ma50 - 1) * 100, "vx": v / v50}
    return np.nan_to_num(sig, nan=0).astype(bool), m


def _r(v, nd=1):
    return None if v is None or not np.isfinite(v) else round(float(v), nd)


def build(con) -> dict:
    cal = con.execute(f"SELECT date FROM prices_daily WHERE symbol_id='KS11' ORDER BY date DESC LIMIT {HIST}").df()["date"]
    d0 = cal.min()
    px = con.execute("""
        SELECT p.symbol_id code, p.date, p.open, p.high, p.low, p.close,
               CASE WHEN p.volume > 0 THEN p.volume / p.adj_factor ELSE 0 END AS vol, p.value, p.mcap
        FROM v_prices_adj p JOIN v_rs_universe u USING (symbol_id)
        WHERE p.date >= ? AND p.close > 0 AND p.source IN ('marcap', 'naver', 'naver_fix', 'krx_cache', 'krx_daum', 'kiwoom')
        ORDER BY 1, 2""", [d0]).df()
    px["date"] = pd.to_datetime(px["date"]).dt.date
    first = con.execute("""SELECT p.symbol_id code, min(p.date) d FROM prices_daily p JOIN v_rs_universe u USING (symbol_id)
        WHERE p.source IN ('marcap', 'naver', 'naver_fix', 'krx_cache', 'krx_daum', 'kiwoom') GROUP BY 1""").df()
    first = first.assign(d=pd.to_datetime(first["d"]).dt.date).set_index("code")["d"]
    db_start = first.min()
    days = sorted(pd.to_datetime(cal).dt.date)[-DAYS:]
    rs = con.execute("SELECT symbol_id code, date, rs, rs_1m, rs_3m FROM rs_daily WHERE date >= ?", [days[0]]).df()
    rs["date"] = pd.to_datetime(rs["date"]).dt.date
    rs = {(r.code, r.date): (r.rs, r.rs_1m, r.rs_3m) for r in rs.itertuples(index=False)}
    last = days[-1]
    # 추세 시작에서 빼는 종목: 리츠(이름 끝 '리츠' 또는 스탁이지 중분류 '리츠/부동산'), 외국기업(코드 9로 시작)
    noreit = trend_excluded(con)

    hits = {k: [] for k, _, _ in SETUPS}
    spark = {}
    for code, g in px.groupby("code", sort=False):
        d = g["date"].to_numpy()
        o, h, l, c = (g[k].to_numpy(dtype=float) for k in ("open", "high", "low", "close"))
        v, val, mc = g["vol"].to_numpy(dtype=float), g["value"].to_numpy(dtype=float), g["mcap"].to_numpy(dtype=float)
        n = len(c)
        if n < 6 or d[-1] != last:
            continue
        ma50, ma150, ma200 = _ma(c, 50), _ma(c, 150), _ma(c, 200)
        h52, l52 = _roll(h, 250, "max"), _roll(l, 250, "min")
        h52p = np.r_[np.nan, h52[:-1]]  # 전일까지 52주 고가 — 모든 셋업의 '52주 고가' 기준 (스탁이지 '52주 최고가 대비' = 종가÷전일까지 250일 최고 고가, 12월 화면 295건 중 98.3% 일치, 2026-12-21)
        swing = _swing_flags(h, l)
        # 상장일이 DB 시작(2021-01) 이후이고 계산 창 안에 있어야 상장 후 경과일을 셀 수 있음
        listed_new = first.get(code) is not None and first[code] > db_start and first[code] == d[0]
        idx = {dd: i for i, dd in enumerate(d)}
        flags = {k: [] for k in hits}
        info = {}
        pp, ppm = _pocket(o, h, l, c, v)
        ma10 = _ma(c, 10)
        for day in days:
            t = idx.get(day)
            # 거래량 0(거래정지)인 날도 판정한다 — 스탁이지도 마지막 가격으로 화면에 넣는다(2026-12-14 아시아나항공).
            if t is None or t < 1:
                for k in flags:
                    flags[k].append(False)
                continue
            r_rs, r_1m, r_3m = rs.get((code, day), (np.nan, np.nan, np.nan))
            mtt_px = (t >= 220 and c[t] > ma150[t] and c[t] > ma200[t] and ma150[t] > ma200[t]
                      and ma200[t] > ma200[t - 21] and ma50[t] > ma150[t] and ma50[t] > ma200[t] and c[t] > ma50[t]
                      and c[t] >= 1.3 * l52[t] and c[t] >= 0.75 * h52p[t])
            mtt = mtt_px and r_rs >= 70
            v50 = v[max(0, t - 50):t].mean() if t >= 20 else np.nan
            mc_t = mc[t] / 1e8 if np.isfinite(mc[t]) else np.nan
            v20_t = val[max(0, t - 20):t].mean() / 1e8 if t >= 1 else np.nan
            res = {}
            res["gap"] = (o[t] > h[t - 1] and c[t] >= c[t - 1] * 1.03 and v50 > 0 and v[t] >= 2 * v50) and \
                {"gap": (o[t] / h[t - 1] - 1) * 100, "vx": v[t] / v50}
            res["lead"] = (mtt and r_rs >= 78 and r_1m >= 78 and c[t] >= 0.80 * h52p[t]) and {"gap52": (c[t] / h52p[t] - 1) * 100}
            res["trend"] = (_trend(c[t], h52p[t], l52[t], ma50[t], mtt_px and t >= 249, r_3m) or False) if code not in noreit else False
            ma_ok = (t >= 220 and c[t] > ma50[t] and c[t] > ma150[t] and c[t] > ma200[t] and ma50[t] > ma150[t]
                     and ma150[t] > ma200[t] and ma200[t] > ma200[t - 21] and c[t] >= 0.8 * h52p[t])
            res["vcp"] = (_vcp(h, l, c, v, t, swing) if ma_ok and _rng_contract(h, l, c, t) <= 0.95 else None) or False
            cup = _cup(h, l, c, t, d) if r_rs >= 65 else None
            res["cup"] = cup or False
            htf_ok = r_rs >= 80 and c[t] >= 0.8 * h52p[t] and not (v[max(0, t - 249):t + 1] <= 0).any()
            res["htf"] = (_htf(h, l, c, v, t, ma50[t]) if htf_ok else None) or False
            res["ipo"] = (_ipo(o[0], c, l, t, v) if listed_new and t < 250 else None) or False
            if t >= 55:
                v5, base5 = v[t - 4:t + 1].sum(), v[t - 54:t - 4].sum() / 10
                r5 = c[t] / c[t - 5] - 1
                res["weekv"] = (base5 > 0 and v5 >= 2 * base5 and r5 >= 0.05) and {"vx": v5 / base5, "r5": r5 * 100}
            else:
                res["weekv"] = False
            # 포켓피봇: 신호일(e)부터 3거래일 동안, 종가가 계속 10일선 위면 유지 → 연속 = 신호 후 경과일+1
            res["pocket"] = False
            if r_rs >= 70:
                for e in (t, t - 1, t - 2):
                    if e >= 220 and pp[e] and (c[e:t + 1] >= ma10[e:t + 1]).all():
                        res["pocket"] = {k: round(float(ppm[k][e]), 2) for k in ppm}
                        break
            for k, (cap, vmin, dmin) in LIQ.items():  # 셋업 정의에 포함된 유동성 기준 (값이 없으면 통과)
                if res[k] and ((np.isfinite(mc_t) and mc_t < cap) or (np.isfinite(v20_t) and v20_t < vmin)
                              or (np.isfinite(val[t]) and val[t] / 1e8 < dmin)):
                    res[k] = False
            for k in flags:
                flags[k].append(bool(res[k]))
            if day == last:
                info = {k: res[k] for k in res if res[k]}
                base = dict(close=c[t], chg=(c[t] / c[t - 1] - 1) * 100, value=val[t] / 1e8,
                            vratio=val[t] / val[max(0, t - 20):t].mean() if t >= 5 and val[max(0, t - 20):t].mean() > 0 else np.nan,
                            v20=v20_t, mcap=mc_t, rs=r_rs, rs1m=r_1m, mtt=bool(mtt))
        if not info:
            continue
        for k, m in info.items():
            fl = flags[k]
            streak = 0
            for x in fl[::-1]:
                if x:
                    streak += 1
                else:
                    break
            hits[k].append({"code": code, "streak": streak, **{kk: _r(vv, 2) if isinstance(vv, float) else vv for kk, vv in base.items()},
                            "m": {kk: (_r(vv, 2) if isinstance(vv, (float, np.floating)) else vv) for kk, vv in m.items()}})
        lo_i = max(0, n - SPARK)
        spark[code] = [float(f"{x:.5g}") for x in c[lo_i:]]

    codes = sorted(spark)
    meta = con.execute("""SELECT s.id, s.name, s.subclass, m.se_l, m.se_m FROM symbols s
        LEFT JOIN se_sector_map m ON m.code = s.id WHERE s.id IN (SELECT unnest(?))""", [codes]).df()
    stocks = {r.id: [r["name"], r.subclass, r.se_l if pd.notna(r.se_l) else None, r.se_m if pd.notna(r.se_m) else None]
              for _, r in meta.iterrows()}
    return {"asof": str(last), "days": [str(x) for x in days],
            "setups": [{"id": k, "name": nm, "desc": ds, "n": len(hits[k])} for k, nm, ds in SETUPS],
            "hits": hits, "stocks": stocks, "spark": spark}
