"""
market_data.py
==============
build_etf.py / build_stock.py 공용 시세 보정 + 수익률 계산

야후 일봉은 두 가지 이유로 마지막 행을 그대로 믿을 수 없음:
  1) 장 마감 직후 몇 시간 동안 마지막 거래일 종가가 비어 있는 경우가 있음 → 시세(quote)로 채움
  2) 장중에 실행되면 현재가가 '종가'처럼 들어옴 → 마감 전 행은 버림
"""
import datetime
import time
import zlib
from zoneinfo import ZoneInfo

import pandas as pd
import yfinance as yf

NY = ZoneInfo('America/New_York')
CLOSE_TIME = datetime.time(16, 15)   # 정규장 마감 16:00 + 여유 15분
WEEK_SESSIONS = 5                    # 1W = 5거래일 전 종가 대비


def _is_final(day: datetime.date, now: datetime.datetime) -> bool:
    """해당 거래일의 정규장이 끝났는지"""
    return day < now.date() or (day == now.date() and now.time() >= CLOSE_TIME)


def _quote_time(value):
    """regularMarketTime(epoch 초 또는 Timestamp) → 뉴욕 시각. 없으면 None"""
    if value is None:
        return None
    ts = pd.Timestamp(value, unit='s', tz='UTC') if isinstance(value, (int, float)) else pd.Timestamp(value)
    if ts is pd.NaT:
        return None
    if ts.tzinfo is None:
        ts = ts.tz_localize('UTC')
    return ts.tz_convert(NY)


def clean_daily(df: pd.DataFrame, quote: dict = None, now: datetime.datetime = None) -> pd.DataFrame:
    """
    일봉에서 빈 종가와 마감 전 행을 제거하고, 마지막 거래일이 빠져 있으면 quote로 채운다.
    인덱스는 시간대 없는 날짜로 통일한다.
    """
    now = now or datetime.datetime.now(NY)
    df = df.dropna(subset=['Close']).copy()
    idx = pd.DatetimeIndex(df.index)
    df.index = (idx.tz_localize(None) if idx.tz is not None else idx).normalize()
    df = df[[_is_final(ts.date(), now) for ts in df.index]]

    quote = quote or {}
    price, qt = quote.get('regularMarketPrice'), _quote_time(quote.get('regularMarketTime'))
    if df.empty or not price or qt is None:
        return df
    day = pd.Timestamp(qt.date())
    if day <= df.index[-1] or not _is_final(qt.date(), now):
        return df

    price = float(price)
    high = float(quote.get('regularMarketDayHigh') or price)
    low = float(quote.get('regularMarketDayLow') or price)
    row = {
        'Open': float(quote.get('regularMarketOpen') or price),
        'High': max(high, price), 'Low': min(low, price), 'Close': price,
        'Volume': float(quote.get('regularMarketVolume') or 0),
    }
    df.loc[day, list(row)] = list(row.values())
    return df


def get_daily(symbol: str, **kwargs) -> pd.DataFrame:
    """보정된 일봉. kwargs는 yfinance history()의 period / start 등"""
    t = yf.Ticker(symbol)
    df = t.history(interval='1d', auto_adjust=True, **kwargs)
    if df is None or df.empty:
        raise ValueError(f'데이터 없음: {symbol}')
    return clean_daily(df, t.get_history_metadata())


def calc_returns(close: pd.Series) -> dict:
    """1D(직전 거래일 대비) / 1W(5거래일 전 대비) 수익률(%)과 기준 날짜"""
    if len(close) < WEEK_SESSIONS + 1:
        raise ValueError(f'수익률 계산에 필요한 거래일 부족 ({len(close)}일)')
    last, prev, week = float(close.iloc[-1]), float(close.iloc[-2]), float(close.iloc[-1 - WEEK_SESSIONS])
    day = lambda i: close.index[i].strftime('%Y-%m-%d')
    return {
        'ret_1d': round((last / prev - 1) * 100, 2),
        'ret_1w': round((last / week - 1) * 100, 2),
        'date': day(-1), 'prev_date': day(-2), 'week_date': day(-1 - WEEK_SESSIONS),
    }


# ─────────────────────────────────────────────
# 종목 정보(.info) — 인증(crumb)이 필요한 조회
# ─────────────────────────────────────────────
PROBE_SYMBOL = 'SPY'            # 항상 존재하는 종목: 이것도 실패하면 종목이 아니라 인증 문제
RETRY_WAITS = [5, 20, 60]       # 인증 갱신 후 대기(초)
MAX_TOTAL_WAIT = 300            # 실행 전체에서 대기에 쓰는 최대 시간(초)
_waited = 0


def _info_once(symbol: str) -> dict:
    try:
        info = yf.Ticker(symbol).info or {}
    except Exception:
        return {}
    # .info는 두 API를 합친 결과라 한쪽만 거부돼도 일부 값이 온다.
    # maxAge는 재무 API, regularMarketTime은 시세 API에만 있으므로 둘 다 있어야 완전한 응답
    return info if info.get('maxAge') and info.get('regularMarketTime') else {}


def _reset_auth():
    """거부된 쿠키/crumb을 버려 다음 요청에서 새로 받게 한다 (yfinance 공개 API가 없어 내부 속성 사용)"""
    try:
        from yfinance import cache
        from yfinance.data import YfData
        cache.get_cookie_cache().store('curlCffi', None)
        d = YfData()
        d._session.cookies.clear()
        d._cookie = d._crumb = None
    except Exception as e:
        print(f"  ⚠ 야후 인증 초기화 실패: {type(e).__name__}: {e}")


def get_info(symbol: str) -> dict:
    """
    yfinance .info. 실패하면 {}.
    yfinance는 401을 예외 없이 빈 결과로 돌려주고 거부된 crumb을 계속 재사용하므로,
    인증 문제로 확인되면 인증을 새로 받아 간격을 두고 재시도한다.
    """
    global _waited
    info = _info_once(symbol)
    if info:
        return info
    for wait in RETRY_WAITS:
        if _waited + wait > MAX_TOTAL_WAIT:
            return {}
        if _info_once(PROBE_SYMBOL):
            return _info_once(symbol)    # 인증은 정상 → 종목 자체에 정보가 없거나 일시 오류
        print(f"\n  ⚠ 야후 인증 거부 ({symbol}) — 인증을 새로 받고 {wait}초 후 재시도")
        _reset_auth()
        time.sleep(wait)
        _waited += wait
        info = _info_once(symbol)
        if info:
            return info
    return {}


# 천천히 바뀌는 정보(재무, ETF 운용자산)는 종목을 나눠 며칠에 한 번씩만 조회해 야후 조회 수를 줄인다
REFRESH_DAYS = 3


def refresh_due(symbol: str, today: datetime.date = None) -> bool:
    """오늘이 이 종목의 조회 차례인지. 날마다 전체의 약 1/REFRESH_DAYS씩 돌아간다."""
    today = today or datetime.date.today()
    return zlib.crc32(symbol.encode()) % REFRESH_DAYS == today.toordinal() % REFRESH_DAYS
