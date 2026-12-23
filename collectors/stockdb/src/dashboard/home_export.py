"""홈 화면 데이터 → site/data/home.js (window.DASH_HOME). PC 한국 갱신(export kr=True) 때 만든다.

markets  코스피·코스닥
  지수      KS11·KQ11 일봉(FinanceDataReader). 20일선 대비, 추세(20일선 위·아래 × 20일선 5일 전 대비 방향),
            52주 고·저와 현재 위치, 1년 주간 종가
  등락      그날 정규장 종가 기준 상승·보합·하락·상한가·하한가 종목 수 (키움 종목목록: 거래소 / 코스닥 시장)
  수급      market_flows 최근일 (투자자별·프로그램, 억원)
  신호      오닐식 시장 판단 (market_signal): 분산일, 반등 시도 n일째, 상승 확인일
            폭: 20·200일선 위 종목 비율, 52주 신고가−신저가, 등락비율(20일 상승 종목 수 합 ÷ 하락 합 ×100)
  bars      최근 3개월 일봉 + 거래대금 + 차트 표시점(분산일·확인일·기준 저점·반등 1일째)
global   해외 8종 (yfinance 일봉, 실패한 종목은 빈칸)
"""
from __future__ import annotations

import numpy as np
import pandas as pd

MARKETS = [("KOSPI", "KS11", "코스피", "거래소"), ("KOSDAQ", "KQ11", "코스닥", "코스닥")]
GLOBAL = [  # id, 이름, yfinance 티커, 표시(국기 코드), 단위
    ("IXIC", "나스닥 종합", "^IXIC", "us", None), ("N225", "니케이 225", "^N225", "jp", None),
    ("TWII", "대만 가권", "^TWII", "tw", None), ("NQ", "나스닥100 선물", "NQ=F", "us", None),
    ("WTI", "WTI 유가", "CL=F", "oil", None), ("UST10Y", "미 10년물", "^TNX", "us", "yield"),
    ("USDKRW", "달러/원", "KRW=X", "us", None), ("GOLD", "금", "GC=F", "gold", None),
]
BARS = 63          # 3개월
DIST_WINDOW = 25   # 분산일 유효 기간(거래일)
DIST_EXPIRE = 0.05  # 분산일 뒤 지수가 5% 넘게 오르면 소멸
FTD_GAIN = 0.0125   # 상승 확인일: 반등 4일째 이후 +1.25% 이상 & 거래 증가
PRESSURE = 6        # 상승 추세 중 분산일 6개 → 조정으로 본다


def market_signal(t, h, l, c, v) -> dict:
    """오닐식 시장 판단. 입력은 오래된 순 일봉 배열. 출력: 매일 상태와 표시점.

    분산일   종가 −0.2% 이하 & 거래량(거래대금) 전일보다 많음. 25거래일 안, 그 뒤 종가가 5% 넘게 오르면 소멸
    조정     저가가 직전 기준 저점을 깨면 그날이 새 기준 저점, 반등 시도 초기화
    반등 1일 기준 저점 뒤 처음 종가가 오른 날 (그날부터 n일째)
    확인일   반등 4일째 이후 +1.25% 이상 & 거래 증가 → 상승 추세
    상승 추세 → 조정: 종가가 기준 저점 아래로 가거나 유효 분산일이 6개 이상
    """
    n = len(c)
    state, low_i, day1, ftd, rally_low = "correction", 0, None, None, None
    dist = [False] * n
    marks = {"dist": [], "ftd": [], "low": [], "day1": []}
    status = [None] * n

    def active(i):
        out = []
        for d in range(max(1, i - DIST_WINDOW + 1), i + 1):
            if dist[d] and max(c[d:i + 1]) <= c[d] * (1 + DIST_EXPIRE):
                out.append(d)
        return out

    for i in range(1, n):
        chg = c[i] / c[i - 1] - 1
        dist[i] = chg <= -0.002 and v[i] > v[i - 1]
        if state == "correction":
            if l[i] < l[low_i]:
                low_i, day1 = i, None
            elif day1 is None and c[i] > c[i - 1]:
                day1 = i
            elif day1 is not None and i - day1 + 1 >= 4 and chg >= FTD_GAIN and v[i] > v[i - 1]:
                state, ftd, rally_low = "uptrend", i, low_i
        elif c[i] < l[rally_low] or len(active(i)) >= PRESSURE:
            state, low_i, day1 = "correction", i, None
        status[i] = (state, day1, low_i)
    # 표시점: 최근 BARS 일
    lo = max(0, n - BARS)
    marks["dist"] = [t[i] for i in range(lo, n) if dist[i]]
    seen_ftd, seen_low, seen_d1 = set(), set(), set()
    for i in range(lo, n):
        st, d1, li = status[i] or ("correction", None, 0)
        if st == "correction":
            if li >= lo:
                seen_low.add(li)
            if d1 is not None and d1 >= lo:
                seen_d1.add(d1)
    for i in range(1, n):
        if status[i] and status[i][0] == "uptrend" and (status[i - 1] is None or status[i - 1][0] != "uptrend") and i >= lo:
            seen_ftd.add(i)
    marks["ftd"] = [t[i] for i in sorted(seen_ftd)]
    marks["low"] = [t[i] for i in sorted(seen_low)][-1:]   # 지금 기준 저점 하나
    marks["day1"] = [t[i] for i in sorted(seen_d1)]
    act = active(n - 1)
    out = {"state": state, "dist_count": len(act), "dist_dates": [t[i] for i in act], "marks": marks}
    if state == "correction":
        out["low_date"] = t[low_i]
        out["attempt_day"] = n - day1 if day1 is not None else None
    else:
        out["ftd_date"] = t[ftd]
        out["low_date"] = t[rally_low]
    return out


def _index(con, sym):
    return con.execute("""SELECT date, open, high, low, close, volume, value FROM prices_daily
        WHERE symbol_id = ? AND close > 0 ORDER BY date""", [sym]).df()


def _breadth(con, mkt_name, asof):
    """그날 등락 종목 수 + 최근 20일 등락비율 + 20·200일선 위 비율 + 52주 신고가·신저가."""
    q = """
    WITH u AS (SELECT code FROM kiwoom_listing WHERE date = (SELECT max(date) FROM kiwoom_listing) AND market = ?),
    p AS (SELECT p.symbol_id, p.date, p.close, p.ref_price, p.high, p.low FROM prices_daily p JOIN u ON u.code = p.symbol_id
          WHERE p.source = 'kiwoom' AND p.date > CAST(? AS DATE) - INTERVAL 40 DAY AND p.date <= CAST(? AS DATE) AND p.close > 0 AND p.volume > 0)
    SELECT date, count(*) FILTER (WHERE close > ref_price) AS up, count(*) FILTER (WHERE close = ref_price) AS flat,
           count(*) FILTER (WHERE close < ref_price) AS down,
           count(*) FILTER (WHERE close >= ref_price * 1.295) AS lim_up, count(*) FILTER (WHERE close <= ref_price * 0.705) AS lim_dn
    FROM p WHERE ref_price > 0 GROUP BY 1 ORDER BY 1"""
    d = con.execute(q, [mkt_name, asof, asof]).df()
    d = d[d["date"] <= pd.Timestamp(asof)].tail(20)
    last = d.iloc[-1]
    x = con.execute("""
    WITH u AS (SELECT code FROM kiwoom_listing WHERE date = (SELECT max(date) FROM kiwoom_listing) AND market = ?)
    SELECT count(*) FILTER (WHERE p.close > i.ma20) / count(i.ma20) AS above20,
           count(*) FILTER (WHERE p.close > i.ma200) / count(i.ma200) AS above200,
           count(*) FILTER (WHERE p.high >= i.high_52w) AS nh, count(*) FILTER (WHERE p.low <= i.low_52w) AS nl
    FROM prices_daily p JOIN u ON u.code = p.symbol_id
    JOIN ind_daily i ON i.symbol_id = p.symbol_id AND i.date = p.date
    WHERE p.date = CAST(? AS DATE) AND p.source = 'kiwoom' AND p.volume > 0""", [mkt_name, asof]).fetchone()
    return ({"date": str(last["date"].date()) if hasattr(last["date"], "date") else str(last["date"]),
             "up": int(last["up"]), "flat": int(last["flat"]), "down": int(last["down"]),
             "lim_up": int(last["lim_up"]), "lim_dn": int(last["lim_dn"])},
            {"above20": _r(x[0], 3), "above200": _r(x[1], 3), "nh": int(x[2] or 0), "nl": int(x[3] or 0),
             "adr": _r(d["up"].sum() / d["down"].sum() * 100, 0) if d["down"].sum() else None})


def _flows(con, mkt):
    if not con.execute("SELECT 1 FROM duckdb_tables() WHERE table_name = 'market_flows'").fetchone():
        return None
    r = con.execute("SELECT date, frgn, inst, indiv, corp, prog_arb, prog_nonarb, prog_total FROM market_flows "
                    "WHERE market = ? AND venue = 'KRX' ORDER BY date DESC LIMIT 1",
                    [mkt]).df()
    if r.empty:
        return None
    o = r.iloc[0].to_dict()
    o["date"] = str(pd.Timestamp(o["date"]).date())
    return {k: (_r(v, 0) if k != "date" else v) for k, v in o.items()}


def _r(v, nd):
    return None if v is None or (isinstance(v, float) and not np.isfinite(v)) or pd.isna(v) else round(float(v), nd)


def _market(con, mkt, sym, name, listing_name):
    ix = _index(con, sym)
    ix["date"] = pd.to_datetime(ix["date"])
    t = ix["date"].dt.strftime("%Y-%m-%d").tolist()
    c, h, l = ix["close"].to_numpy(), ix["high"].to_numpy(), ix["low"].to_numpy()
    v = ix["value"].fillna(ix["volume"]).to_numpy()
    ma20 = pd.Series(c).rolling(20).mean().to_numpy()
    last = len(c) - 1
    above, rising = c[last] > ma20[last], ma20[last] > ma20[last - 5]
    trend = "상승추세" if above and rising else "하락추세" if not above and not rising else "횡보"
    y = ix[ix["date"] > ix["date"].iloc[-1] - pd.Timedelta(days=365)]
    wk = y.set_index("date")["close"].resample("W-FRI").last().dropna()
    breadth, wide = _breadth(con, listing_name, t[-1])
    sig = market_signal(t, h, l, c, v)
    sig.update(wide)
    b = ix.tail(BARS)
    return {
        "id": mkt, "sym": sym, "name": name, "date": t[-1], "close": _r(c[last], 2),
        "chg": _r(c[last] - c[last - 1], 2), "chg_pct": _r(c[last] / c[last - 1] - 1, 5),
        "ma20": _r(ma20[last], 2), "gap20": _r(c[last] / ma20[last] - 1, 5), "trend": trend,
        "hi52": _r(y["high"].max(), 2), "lo52": _r(y["low"].min(), 2),
        "ret_1y": _r(c[last] / y["close"].iloc[0] - 1, 4),
        "spark": [_r(x, 2) for x in wk.tolist()],
        "breadth": breadth, "flows": _flows(con, mkt), "signal": sig,
        "bars": {"t": t[-BARS:], "m": [_r(x, 2) for x in ma20[-BARS:]], "o": [_r(x, 2) for x in b["open"]], "h": [_r(x, 2) for x in b["high"]],
                 "l": [_r(x, 2) for x in b["low"]], "c": [_r(x, 2) for x in b["close"]],
                 "v": [_r(x / 1e12, 3) for x in b["value"].fillna(0)]},   # 거래대금(조 원)
    }


def _global():
    """yfinance 일봉 1년. 이 PC 는 연결이 간헐적으로 거절돼 종목별 한 번 더 시도, 그래도 실패하면 빈칸."""
    import time
    import yfinance as yf
    out = []
    for gid, name, ticker, flag, unit in GLOBAL:
        d = pd.DataFrame()
        for attempt in range(2):
            try:
                d = yf.Ticker(ticker).history(period="1y", auto_adjust=False, timeout=20)
                if not d.empty:
                    break
            except Exception:  # noqa: BLE001 - 해외 칸 하나가 비어도 홈 화면은 게시
                pass
            time.sleep(3)
        row = {"id": gid, "name": name, "flag": flag, "unit": unit}
        d = d["Close"].dropna() if not d.empty else d
        if len(d) >= 2:
            row.update({"date": str(d.index[-1].date()), "value": _r(d.iloc[-1], 4),
                        "chg": _r(d.iloc[-1] - d.iloc[-2], 4), "chg_pct": _r(d.iloc[-1] / d.iloc[-2] - 1, 5),
                        "spark": [_r(x, 4) for x in d.tail(60).tolist()]})
        out.append(row)
    return out


def build(con) -> dict:
    markets = [_market(con, *m) for m in MARKETS]
    return {"generated": pd.Timestamp.now(tz="Asia/Seoul").strftime("%Y-%m-%d %H:%M"),
            "asof": max(m["date"] for m in markets), "markets": markets, "global": _global()}
