"""
market_data.py
==============
build_etf.py / build_stock.py 공용 시세 보정 + 수익률 계산

야후 일봉은 두 가지 이유로 마지막 행을 그대로 믿을 수 없음:
  1) 장 마감 직후 몇 시간 동안 마지막 거래일 종가가 비어 있는 경우가 있음 → 시세(quote)로 채움
  2) 장중에 실행되면 현재가가 '종가'처럼 들어옴 → 마감 전 행은 버림
"""
import datetime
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
