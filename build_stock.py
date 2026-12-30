"""
build_stock.py
==============
미국 시가총액 상위 종목 + S&P 500 다운로드 → 트레이더 지표 계산 → JSON 저장

출력:
  etf_analysis/stocks/manifest.json  ← 티커/이름/섹터 목록
  etf_analysis/stocks/{TICKER}.json  ← 종목별 OHLCV + 필수 지표 데이터
"""

import yfinance as yf
import pandas as pd
import numpy as np
import json
import math
import time
import datetime
import warnings
import os

from market_data import REFRESH_DAYS, clean_daily, get_daily, get_info, calc_returns, refresh_due
from universe import load_universe

warnings.filterwarnings('ignore')

# ─────────────────────────────────────────────
# 트레이더 중심 설정 (중복 지표 삭제 및 MA 다이어트)
# ─────────────────────────────────────────────
HISTORY_DAYS = 365 * 3   # 지표 계산용 (EMA200이 시작 가격의 영향을 벗어나려면 1년으로는 부족)
DISPLAY_DAYS = 365       # 저장/차트 표시용
OUT_DIR = 'etf_analysis/stocks'
BATCH_SIZE = 50

RSI_PERIOD = 14
STOCH_N = 5
MACD_FAST = 12
MACD_SLOW = 26
MACD_SIGNAL = 9
MA_WINDOWS = [5, 9, 20, 50, 200]  # EMA 5/9/20/50/200 (SMA -> EMA 전환, 9일선 추가)
OBV_EMA_COM = 20
BB_PERIOD = 20     # Bollinger Band: SMA 기준 기간
BB_STD = 2         # Bollinger Band: 표준편차 배수

os.makedirs(OUT_DIR, exist_ok=True)

from_date = datetime.datetime.today() - datetime.timedelta(days=HISTORY_DAYS)
to_date = datetime.datetime.today()
display_from = pd.Timestamp(to_date).normalize() - pd.Timedelta(days=DISPLAY_DAYS)

MIN_COVERAGE = 0.9       # 정상 종목 비율이 이보다 낮으면 실패로 처리
problems = []            # 데이터는 저장하되 워크플로에 실패로 알릴 문제


# ─────────────────────────────────────────────
# 1. 종목 목록
# ─────────────────────────────────────────────
print("종목 목록 다운로드 중...")
universe = load_universe(os.path.join(OUT_DIR, 'manifest.json'), problems)
names = {u['ticker']: u['name'] for u in universe}
sp500 = {u['ticker'] for u in universe if u['sp500']}
tickers = list(names)
print(f"  총 {len(tickers)}개 종목 로드 (S&P 500 {len(sp500)}개 포함)")


# ─────────────────────────────────────────────
# 2. SPY(Index) 다운로드
# ─────────────────────────────────────────────
print("SPY(벤치마크) 다운로드 중...")
spy_close = get_daily('SPY', start=from_date)['Close']
spy_close.name = 'SPY'

# ─────────────────────────────────────────────
# 3. 지표 계산 함수 (트레이더 버전 최적화)
# ─────────────────────────────────────────────
def safe(val):
    if val is None:
        return None
    try:
        f = float(val)
        if math.isnan(f) or math.isinf(f):
            return None
        return round(f, 4)
    except Exception:
        return None

def calc_indicators(ohlcv: pd.DataFrame, spy: pd.Series) -> dict:
    close = ohlcv['Close'].squeeze()
    high = ohlcv['High'].squeeze()
    low = ohlcv['Low'].squeeze()
    volume = ohlcv['Volume'].squeeze()

    # ── Stochastic ──
    low_min = low.rolling(STOCH_N).min()
    high_max = high.rolling(STOCH_N).max()
    fast_k = (close - low_min) / (high_max - low_min) * 100
    slow_k = fast_k.rolling(STOCH_N).mean()
    slow_d = slow_k.rolling(STOCH_N).mean()

    # ── RSI ──
    change = close.diff()
    change_up = change.clip(lower=0)
    change_down = (-change).clip(lower=0)
    avg_up = change_up.rolling(RSI_PERIOD).mean()
    avg_down = change_down.rolling(RSI_PERIOD).mean()
    rsi = 100 * avg_up / (avg_up + avg_down)

    # ── Relative Strength vs SPY ──
    spy_aligned = spy.reindex(close.index).ffill()
    rs_index = (close / spy_aligned)
    rs_index = rs_index / rs_index.iloc[0]
    rs_ma50 = rs_index.rolling(50).mean()

    # ── MACD ──
    ema_fast = close.ewm(span=MACD_FAST, adjust=False).mean()
    ema_slow = close.ewm(span=MACD_SLOW, adjust=False).mean()
    macd_spread = ema_fast - ema_slow
    macd_signal = macd_spread.ewm(span=MACD_SIGNAL, adjust=False).mean()
    macd_oscill = macd_spread - macd_signal

    # ── Moving Averages (EMA 5, 9, 20, 50, 200 — SMA -> EMA 전환) ──
    mas = {w: close.ewm(span=w, adjust=False).mean() for w in MA_WINDOWS}

    # ── MA50 Deviation (EMA50 기준) ──
    ma50_dev = (close - mas[50]) / mas[50] * 100

    # ── Bollinger Bands (SMA 20 + 2 std, 상단 차트 캔들 오버레이용) ──
    bb_mid = close.rolling(BB_PERIOD).mean()
    bb_std = close.rolling(BB_PERIOD).std()
    bb_upper = bb_mid + BB_STD * bb_std
    bb_lower = bb_mid - BB_STD * bb_std

    # ── OBV ──
    direction = change.apply(lambda x: 1 if x > 0 else (-1 if x < 0 else 0))
    obv = (volume * direction).cumsum()
    obv_ema = obv.ewm(com=OBV_EMA_COM).mean()

    # ── 20D Trailing Realized Volatility (annualized, close-to-close) ──
    log_ret = np.log(close / close.shift(1))
    vol20 = log_ret.rolling(20).std() * np.sqrt(252) * 100
    vol20_ma = vol20.rolling(20).mean()

    # ── Parkinson 20D Volatility (annualized, uses High/Low range) ──
    park_factor = 1.0 / (4.0 * np.log(2))
    log_hl2 = (np.log(high / low)) ** 2
    park_var = log_hl2.rolling(20).mean() * park_factor
    park_vol20 = np.sqrt(park_var) * np.sqrt(252) * 100

    # ── 표시 구간만 저장 (지표는 전체 기간으로 계산) ──
    keep = close.index >= display_from
    first = int(keep.argmax())
    # RS와 OBV는 시작점 기준 값이므로 표시 구간 시작에 맞춰 다시 맞춤
    rs_ma50 = rs_ma50 / rs_index.iloc[first]
    rs_index = rs_index / rs_index.iloc[first]
    obv_base = obv.iloc[first]
    obv, obv_ema = obv - obv_base, obv_ema - obv_base

    def series_to_list(s):
        return [safe(v) for v in s[keep].tolist()]


    return {
        'dates': close.index[keep].strftime('%Y-%m-%d').tolist(),
        'close': series_to_list(close),
        'open': series_to_list(ohlcv['Open'].squeeze()),
        'high': series_to_list(high),
        'low': series_to_list(low),
        'volume': [int(v) if not math.isnan(float(v)) else 0 for v in volume[keep].tolist()],
        'vol20': series_to_list(vol20),
        'vol20_ma': series_to_list(vol20_ma),
        'park_vol20': series_to_list(park_vol20),
        'slow_k': series_to_list(slow_k),
        'slow_d': series_to_list(slow_d),
        'rsi': series_to_list(rsi),
        'rs_index': series_to_list(rs_index),
        'rs_ma50': series_to_list(rs_ma50),
        'macd_spread': series_to_list(macd_spread),
        'macd_signal': series_to_list(macd_signal),
        'macd_oscill': series_to_list(macd_oscill),
        'ma50_dev': series_to_list(ma50_dev),
        'ma5': series_to_list(mas[5]),
        'ma9': series_to_list(mas[9]),   # 신규: 9일 EMA
        'ma20': series_to_list(mas[20]),
        'ma50': series_to_list(mas[50]),
        'ma200': series_to_list(mas[200]),
        'bb_upper': series_to_list(bb_upper),  # 신규: Bollinger 상단
        'bb_mid': series_to_list(bb_mid),      # 신규: Bollinger 중심선 (SMA20)
        'bb_lower': series_to_list(bb_lower),  # 신규: Bollinger 하단
        'obv': series_to_list(obv),
        'obv_ema': series_to_list(obv_ema),
    }

def fetch_fundamentals(info: dict) -> dict:
    result = {
        'industry': '',
        'sector': '',
        'marketCap': None,
        'forwardPE': None,
        'returnOnEquity': None,
        'totalRevenue': None,
        'revenueGrowth': None,
        'grossMargins': None,
        'profitMargins': None,
        'dividendYield': None,
        'payoutRatio': None,
    }
    if not info:
        return result

    def fmt(key, divisor=1, multiplier=1, decimals=1):
        val = info.get(key)
        if val is None:
            return None
        try:
            return round(float(val) / divisor * multiplier, decimals)
        except Exception:
            return None

    result['industry'] = info.get('industry', '') or ''
    result['sector'] = info.get('sector', '') or ''
    result['forwardPE'] = fmt('forwardPE')
    result['marketCap'] = fmt('marketCap', 1e9)
    result['dividendYield'] = fmt('dividendYield')
    result['payoutRatio'] = fmt('payoutRatio', 1, 100)
    result['totalRevenue'] = fmt('totalRevenue', 1e9)
    result['revenueGrowth'] = fmt('revenueGrowth', 1, 100)
    result['grossMargins'] = fmt('grossMargins', 1, 100)
    result['profitMargins'] = fmt('profitMargins', 1, 100)
    result['returnOnEquity'] = fmt('returnOnEquity', 1, 100)
    return result

# fair_value.py가 쓰는 입력값 — 같은 .info에서 함께 저장해 야후 재조회를 없앰
VALUATION_KEYS = ['trailingEps', 'forwardEps', 'bookValue', 'freeCashflow', 'sharesOutstanding', 'trailingPE']
MAX_FUNDAMENTALS_AGE = 7   # 조회 실패 시 재사용할 직전 재무 정보의 최대 경과일

MAX_REUSE_DAYS = REFRESH_DAYS + 2   # 차례를 놓친 종목을 다시 조회하는 기준 (한두 번 실행을 건너뛰어도 조회가 몰리지 않게 여유를 둠)
PRICE_JUMP = 0.15          # 직전 실행 이후 주가가 이만큼 움직였으면 차례가 아니어도 새로 조회 (실적 발표, 주식 분할 등)
info_stats = {'fetched': 0, 'failed': 0, 'reused': 0}


def saved_fundamentals(ticker: str, last_close: float) -> tuple:
    """(저장된 재무 정보, 경과일, 주가 변동률). 쓸 수 있는 저장분이 없으면 (None, None, None)"""
    try:
        with open(os.path.join(OUT_DIR, f'{ticker}.json'), 'r', encoding='utf-8') as f:
            old = json.load(f)
        age = (datetime.date.today() - datetime.date.fromisoformat(old['fundamentals_date'])).days
        ratio = last_close / old['last_close']
        saved = {k: old[k] for k in ('sector', 'industry', 'fundamentals', 'valuation', 'fundamentals_date')}
    except Exception:
        return None, None, None   # 새 종목이거나 날짜가 없는 이전 형식
    # 주가에 비례하는 값은 저장 당시 주가 → 현재 주가로 환산
    scale = lambda d, key, r, digits: d.update({key: round(d[key] * r, digits)}) if d.get(key) is not None else None
    scale(saved['fundamentals'], 'marketCap', ratio, 1)
    scale(saved['fundamentals'], 'forwardPE', ratio, 1)
    scale(saved['fundamentals'], 'dividendYield', 1 / ratio, 1)
    scale(saved['valuation'], 'trailingPE', ratio, 4)
    return saved, age, abs(ratio - 1)


def load_fundamentals(ticker: str, last_close: float) -> dict:
    """재무 정보. 조회 차례가 아니면 저장분을 쓰고, 조회에 실패해도 최근 저장분을 쓴다."""
    saved, age, move = saved_fundamentals(ticker, last_close)
    if saved and move < PRICE_JUMP and (age == 0 or (age <= MAX_REUSE_DAYS and not refresh_due(ticker))):
        info_stats['reused'] += 1
        return saved

    info = get_info(ticker)
    time.sleep(0.1)
    info_stats['fetched' if info else 'failed'] += 1
    if not info and saved and age <= MAX_FUNDAMENTALS_AGE:
        return saved
    fundamentals = fetch_fundamentals(info)
    industry = fundamentals.pop('industry')
    sector = fundamentals.pop('sector')   # fair_value.py의 섹터 PE에 필요
    return {
        'sector': sector, 'industry': industry, 'fundamentals': fundamentals,
        'valuation': {k: safe(info.get(k)) for k in VALUATION_KEYS},
        'fundamentals_date': datetime.date.today().isoformat() if info else None,
    }

# ─────────────────────────────────────────────
# 4. 배치 다운로드 + 지표 계산 + JSON 저장
# ─────────────────────────────────────────────
RETRY_ATTEMPTS = 3   # 개별 재시도 최대 횟수
RETRY_BACKOFF = 5    # 초 단위, attempt 배수로 증가

manifest = []
failed_details = {}  # {ticker: reason} — 어떤 이유로 실패했는지 추적

def process_ticker(ticker: str, ohlcv: pd.DataFrame) -> dict:
    """단일 티커의 OHLCV로 지표 계산 + JSON 저장. 실패 시 예외를 그대로 던짐(호출부에서 사유 기록)."""
    if isinstance(ohlcv.columns, pd.MultiIndex):
        ohlcv.columns = ohlcv.columns.get_level_values(0)
    ohlcv = clean_daily(ohlcv)
    if ohlcv.empty or ohlcv.index[-1] < spy_close.index[-1]:
        # 마지막 거래일이 비어 있으면 인증이 필요 없는 차트 API의 시세로 보정
        try:
            ohlcv = get_daily(ticker, start=from_date)[['Open', 'High', 'Low', 'Close', 'Volume']]
        except Exception as e:
            print(f"\n  ⚠ {ticker} 시세 보정 실패: {e}")
    if len(ohlcv) < 60:
        raise ValueError(f'insufficient_history ({len(ohlcv)}행 < 60일)')

    data = calc_indicators(ohlcv, spy_close)
    returns = calc_returns(ohlcv['Close'])
    ret_1d, ret_1w = returns['ret_1d'], returns['ret_1w']
    last_close = ohlcv['Close'].iloc[-1]

    fnd = load_fundamentals(ticker, round(float(last_close), 2))
    name, sector = names[ticker], fnd['sector']

    payload = {
        'ticker': ticker,
        'name': name,
        'sector': sector,
        'industry': fnd['industry'],
        'ret_1d': ret_1d,
        'ret_1w': ret_1w,
        'last_close': round(float(last_close), 2),
        'last_date': returns['date'],
        'fundamentals': fnd['fundamentals'],
        'valuation': fnd['valuation'],
        'fundamentals_date': fnd['fundamentals_date'],
        'data': data,
    }

    out_path = os.path.join(OUT_DIR, f'{ticker}.json')
    with open(out_path, 'w', encoding='utf-8') as f:
        json.dump(payload, f, ensure_ascii=False)

    return {
        'ticker': ticker,
        'name': name,
        'sector': sector,
        'sp500': ticker in sp500,
        'ret_1d': ret_1d,
        'ret_1w': ret_1w,
        'last_close': round(float(last_close), 2),
        'last_date': returns['date'],
        'fundamentals_date': fnd['fundamentals_date'],
    }

total_batches = math.ceil(len(tickers) / BATCH_SIZE)

for batch_idx in range(total_batches):
    batch = tickers[batch_idx * BATCH_SIZE : (batch_idx + 1) * BATCH_SIZE]
    print(f"\n배치 [{batch_idx+1}/{total_batches}] {len(batch)}개 다운로드...")

    for attempt in range(3):
        try:
            raw = yf.download(batch, start=from_date, end=to_date, progress=False, auto_adjust=True)
            break
        except Exception as e:
            print(f"  다운로드 오류: {e}. 5초 후 재시도...")
            time.sleep(5)
    else:
        print(f"  배치 {batch_idx+1} 실패, 스킵")
        for t in batch:
            failed_details[t] = 'batch_download_failed (3회 재시도 후에도 배치 전체 다운로드 실패)'
        continue

    single = (len(batch) == 1)

    for ticker in batch:
        try:
            if single:
                ohlcv = raw[['Open', 'High', 'Low', 'Close', 'Volume']].copy()
            else:
                ohlcv = raw.xs(ticker, axis=1, level=1)[['Open', 'High', 'Low', 'Close', 'Volume']].copy()
            entry = process_ticker(ticker, ohlcv)
            manifest.append(entry)
            print(f"  ✓ {ticker}", end='\r')

        except KeyError:
            reason = 'no_data_in_batch (배치 응답에 해당 티커 없음 — 상장폐지/티커 변경 가능성)'
            print(f"\n  ✗ {ticker}: {reason}")
            failed_details[ticker] = reason
        except Exception as e:
            reason = f'{type(e).__name__}: {e}'
            print(f"\n  ✗ {ticker}: {reason}")
            failed_details[ticker] = reason

# ─────────────────────────────────────────────
# 4b. 실패 티커 재시도 (개별 다운로드, 백오프 적용)
# ─────────────────────────────────────────────
if failed_details:
    print(f"\n\n──── 재시도 단계: {len(failed_details)}개 티커 개별 재다운로드 ────")
    still_failed = {}

    for ticker in list(failed_details.keys()):
        reason = failed_details[ticker]
        recovered = False

        for attempt in range(1, RETRY_ATTEMPTS + 1):
            try:
                raw1 = yf.download(ticker, start=from_date, end=to_date, progress=False, auto_adjust=True)
                if raw1 is None or raw1.empty:
                    reason = 'empty_response (상장폐지/티커 변경 또는 야후파이낸스 미제공 가능성 — 재시도 무의미)'
                    break  # 빈 응답은 재시도해도 소용없으므로 즉시 중단
                ohlcv = raw1[['Open', 'High', 'Low', 'Close', 'Volume']].copy()
                entry = process_ticker(ticker, ohlcv)
                manifest.append(entry)
                print(f"  ✓ (재시도 {attempt}회차 성공) {ticker}")
                recovered = True
                break
            except ValueError as e:
                reason = str(e)  # 데이터 부족(insufficient_history) — 재시도해도 소용없음
                break
            except Exception as e:
                reason = f'{type(e).__name__}: {e}'
                print(f"  … {ticker} 재시도 {attempt}/{RETRY_ATTEMPTS} 실패: {reason}")
                if attempt < RETRY_ATTEMPTS:
                    time.sleep(RETRY_BACKOFF * attempt)

        if not recovered:
            still_failed[ticker] = reason

    failed_details = still_failed

# ─────────────────────────────────────────────
# 5. manifest.json + 실패 진단 로그 저장
# ─────────────────────────────────────────────
if len(manifest) < len(tickers) * MIN_COVERAGE:
    raise SystemExit(f"✗ {len(tickers)}개 중 {len(manifest)}개만 성공 — 기존 manifest.json 유지")

manifest_path = os.path.join(OUT_DIR, 'manifest.json')
as_of = max((s['last_date'] for s in manifest), default=None)
stale = [s['ticker'] for s in manifest if s['last_date'] != as_of]
if stale:
    print(f"\n⚠ 기준일 {as_of}보다 오래된 시세 {len(stale)}개: {stale}")
no_fnd = [s['ticker'] for s in manifest if not s['fundamentals_date']]
if no_fnd:
    print(f"\n⚠ 재무 정보가 없는 종목 {len(no_fnd)}개: {no_fnd}")
with open(manifest_path, 'w', encoding='utf-8') as f:
    json.dump({
        'generated': datetime.datetime.now().strftime('%Y-%m-%d %H:%M'),
        'as_of': as_of,
        'count': len(manifest),
        'stocks': manifest,
    }, f, ensure_ascii=False)

# 목록에서 빠진 종목의 파일 정리
keep_files = {f'{t}.json' for t in tickers} | {'manifest.json', 'failed_tickers.json'}
for fname in os.listdir(OUT_DIR):
    if fname.endswith('.json') and fname not in keep_files:
        os.remove(os.path.join(OUT_DIR, fname))

failed_path = os.path.join(OUT_DIR, 'failed_tickers.json')
with open(failed_path, 'w', encoding='utf-8') as f:
    json.dump({
        'generated': datetime.datetime.now().strftime('%Y-%m-%d %H:%M'),
        'count': len(failed_details),
        'failures': failed_details,  # {ticker: reason}
    }, f, ensure_ascii=False, indent=2)

print(f"\n\n✓ 완료: {len(manifest)}개 저장, {len(failed_details)}개 최종 실패")
print(f"  재무 정보: 새로 조회 {info_stats['fetched']}개, 저장분 사용 {info_stats['reused']}개, 조회 실패 {info_stats['failed']}개")
if failed_details:
    print(f"  실패 상세: {failed_path}")
    for t, r in failed_details.items():
        print(f"    - {t}: {r}")

limit = len(manifest) * (1 - MIN_COVERAGE)
if len(stale) > limit:
    problems.append(f'기준일보다 오래된 시세 {len(stale)}개')
if len(no_fnd) > limit:
    problems.append(f'재무 정보 없는 종목 {len(no_fnd)}개')
# 저장분으로 며칠은 버티므로, 조회가 대부분 거부되면 바닥나기 전에 알림
if info_stats['failed'] > max(info_stats['fetched'], 20):
    problems.append(f"재무 정보 조회 실패 {info_stats['failed']}개 (저장분 사용)")
if problems:
    raise SystemExit('✗ 데이터는 저장했지만 확인 필요: ' + ' / '.join(problems))
