"""
build_etf.py  (구 thematic_etf_weekly.py)
==========================================
전제: thematic_etf_scraper.py 실행 후 etf_analysis/thematic_etfs_above_3b_v2.csv 존재
출력: etf_analysis/index.html  (ETF + Stock 탭 통합)
"""

import yfinance as yf
import pandas as pd
import json
import math
import time
import warnings

from market_data import get_daily, get_info, calc_returns

warnings.filterwarnings('ignore')

# ─────────────────────────────────────────────
# 설정
# ─────────────────────────────────────────────
TOP_N       = 10
DAILY_DAYS  = '3mo'
WEEKLY_DAYS = '1y'

SECTOR_TICKERS = ['SPY', 'XLB', 'XLC', 'XLE', 'XLF', 'XLI', 'XLK', 'XLP', 'XLU', 'XLV', 'XLY', 'XLRE']
RRG_TICKERS    = ['XLB', 'XLC', 'XLE', 'XLF', 'XLI', 'XLK', 'XLP', 'XLU', 'XLV', 'XLY', 'XLRE']
RRG_BENCHMARK  = '^SPX'
RRG_DAYS       = 360
RRG_PERIOD     = 5
RRG_WINDOW     = 14
RRG_TAIL       = 7
SECTOR_NAMES = {
    'SPY':  'S&P 500', 'XLB': 'Materials',       'XLC': 'Comm. Services',
    'XLE':  'Energy',  'XLF': 'Financials',       'XLI': 'Industrials',
    'XLK':  'Technology','XLP':'Consumer Staples', 'XLU': 'Utilities',
    'XLV':  'Health Care','XLY':'Consumer Discr.', 'XLRE':'Real Estate',
}

# ─────────────────────────────────────────────
# 1. 티커 리스트 로드
# ─────────────────────────────────────────────
df = pd.read_csv('etf_analysis/thematic_etfs_above_3b_v2.csv')
tickers  = df['symbol'].tolist()
name_map = df.set_index('symbol')['name'].to_dict()
theme_map= df.set_index('symbol')['theme'].to_dict()
print(f"총 {len(tickers)}개 티커 로드")

# ─────────────────────────────────────────────
# 2. 수익률 계산
# ─────────────────────────────────────────────
print("수익률 다운로드 중...")

def fetch_returns(sym):
    """1D/1W 수익률. 3회 재시도 후에도 실패하면 None"""
    for attempt in range(3):
        try:
            return calc_returns(get_daily(sym, period='1mo')['Close'])
        except ValueError as e:
            print(f"\n  ⚠ {e} ({sym})")
            return None
        except Exception as e:
            err = e
            time.sleep(1)
    print(f"\n  ⚠ {sym} 실패: {err}")
    return None

def only_current(results, as_of):
    """기준일(as_of)보다 오래된 시세는 제외 — 서로 다른 날의 수익률을 한 순위에 섞지 않기 위함"""
    stale = [s for s, r in results.items() if r['date'] != as_of]
    if stale:
        print(f"  ⚠ 기준일 {as_of} 시세가 없어 제외: {stale}")
    return {s: r for s, r in results.items() if r['date'] == as_of}

returns = {}
for i, sym in enumerate(dict.fromkeys(tickers + SECTOR_TICKERS)):
    print(f"  [{i+1}] {sym}", end='\r')
    r = fetch_returns(sym)
    if r: returns[sym] = r
if not returns:
    raise SystemExit("✗ 수익률을 하나도 받지 못함 — 기존 index.html 유지")

as_of   = max(r['date'] for r in returns.values())
returns = only_current(returns, as_of)
ref     = next(iter(returns.values()))
date_1d_from, date_1d_to = ref['prev_date'], as_of
date_1w_from, date_1w_to = ref['week_date'], as_of

ret_1d = {s: r['ret_1d'] for s, r in returns.items()}
ret_1w = {s: r['ret_1w'] for s, r in returns.items()}
sector_1d = {s: ret_1d[s] for s in SECTOR_TICKERS if s in ret_1d}
sector_1w = {s: ret_1w[s] for s in SECTOR_TICKERS if s in ret_1w}
ret_1d_series = pd.Series({s: ret_1d[s] for s in tickers if s in ret_1d}, dtype=float).sort_values()
ret_1w_series = pd.Series({s: ret_1w[s] for s in tickers if s in ret_1w}, dtype=float).sort_values()
print(f"\n  기준일 {as_of} / 테마 ETF {len(ret_1d_series)}개 / 섹터 {len(sector_1d)}개 완료")

# 같은 ETF가 Top과 Bottom에 동시에 나오지 않도록 절반까지만 사용
TOP_ETF = min(TOP_N, len(ret_1d_series) // 2)
winners_1d = ret_1d_series.nlargest(TOP_ETF).sort_values()
losers_1d  = ret_1d_series.nsmallest(TOP_ETF).sort_values(ascending=False)
winners_1w = ret_1w_series.nlargest(TOP_ETF).sort_values()
losers_1w  = ret_1w_series.nsmallest(TOP_ETF).sort_values(ascending=False)

# ─────────────────────────────────────────────
# 2-2. RRG 데이터
# ─────────────────────────────────────────────
import datetime
print("RRG 데이터 계산 중...")
from_date = datetime.datetime.today() - datetime.timedelta(days=RRG_DAYS)

def rrg_close(sym):
    for attempt in range(3):
        try:
            return get_daily(sym, start=from_date)['Close']
        except Exception as e:
            print(f"  ⚠ RRG {sym}: {e}")
            time.sleep(1)
    return None

rrg_benchmark = rrg_close(RRG_BENCHMARK)
rrg_closes    = {t: c for t in RRG_TICKERS if (c := rrg_close(t)) is not None}
if rrg_benchmark is None or not rrg_closes:
    raise SystemExit("✗ RRG 데이터를 받지 못함 — 기존 index.html 유지")
# 모든 섹터와 벤치마크에 값이 있는 날짜만 사용 (섹터마다 끝 날짜가 달라지는 것 방지)
rrg_price     = pd.DataFrame({**rrg_closes, '_bench': rrg_benchmark}).dropna()
rrg_benchmark = rrg_price.pop('_bench')

def resample_by_period(df, p):
    rev = df.iloc[::-1]
    return rev.iloc[::p].iloc[::-1]

rp = resample_by_period(rrg_price, RRG_PERIOD)
rb = resample_by_period(rrg_benchmark, RRG_PERIOD)
if isinstance(rp, pd.Series): rp = rp.to_frame()

rrg_traces = []
for ticker in RRG_TICKERS:
    if ticker not in rp.columns: continue
    rs  = 100 * (rp[ticker] / rb)
    rsr = (100 + (rs - rs.rolling(window=RRG_WINDOW).mean()) /
           rs.rolling(window=RRG_WINDOW).std(ddof=0)).dropna()
    if len(rsr) < 2: continue
    rsr_roc = 100 * ((rsr / rsr.iloc[0]) - 1)
    # RSR과 같이 100을 중심으로 계산 (사분면 경계도 100)
    rsm = (100 + ((rsr_roc - rsr_roc.rolling(window=RRG_WINDOW).mean()) /
                  rsr_roc.rolling(window=RRG_WINDOW).std(ddof=0))).dropna()
    if len(rsm) < 2: continue
    rsr = rsr[rsr.index.isin(rsm.index)].iloc[-RRG_TAIL:]
    rsm = rsm[rsm.index.isin(rsr.index)].iloc[-RRG_TAIL:]
    if len(rsr) == 0: continue
    def get_quadrant(x, y):
        if x>=100 and y>=100: return 'leading'
        if x<100  and y>=100: return 'improving'
        if x>=100 and y<100:  return 'weakening'
        return 'lagging'
    color_map = {'leading':'#00c48c','improving':'#3a6fff','weakening':'#f5a623','lagging':'#ff4d6d'}
    quad  = get_quadrant(float(rsr.iloc[-1]), float(rsm.iloc[-1]))
    rrg_traces.append({
        'ticker': ticker, 'name': SECTOR_NAMES.get(ticker, ticker),
        'x': [round(v,4) for v in rsr.tolist()],
        'y': [round(v,4) for v in rsm.tolist()],
        'dates': rsr.index.strftime('%Y-%m-%d').tolist(),
        'color': color_map[quad], 'quad': quad,
    })
print(f"  RRG 완료: {len(rrg_traces)}개")

# ─────────────────────────────────────────────
# 2-3. 섹터 내 종목 Winner/Loser (SSGA holdings 기반, 1D + 1W)
# ─────────────────────────────────────────────
import requests
from io import BytesIO

print("섹터 내 종목 Winner/Loser 계산 중...")
sector_stocks = {}

for etf in RRG_TICKERS:  # XLB~XLRE (SPY 제외)
    try:
        holdings_url = f"https://www.ssga.com/us/en/intermediary/library-content/products/fund-data/etfs/us/holdings-daily-us-en-{etf.lower()}.xlsx"
        resp = requests.get(holdings_url, headers={'User-Agent': 'Mozilla/5.0'}, timeout=10)

        if resp.status_code != 200:
            print(f"  [{etf}] holdings 다운로드 실패: HTTP {resp.status_code}")
            continue

        h = pd.read_excel(BytesIO(resp.content), skiprows=4)

        if 'Local Currency' in h.columns:
            h = h[h['Local Currency'] == 'USD']
        if 'SEDOL' in h.columns:
            h = h[h['SEDOL'] != '-']

        ticker_col = next((c for c in h.columns if 'ticker' in str(c).lower() or 'symbol' in str(c).lower()), None)
        name_col   = next((c for c in h.columns if 'name' in str(c).lower()), None)

        if not ticker_col or not name_col:
            print(f"  [{etf}] 컬럼 찾기 실패: {h.columns.tolist()}")
            continue

        h = h[[ticker_col, name_col]].dropna()
        h.columns = ['Ticker', 'Name']
        h['Ticker'] = h['Ticker'].astype(str).str.strip().str.replace('.', '-', regex=False)
        h = h[h['Ticker'] != '']

        stock_returns = []
        stale = []
        for _, row in h.iterrows():
            ticker = row['Ticker']
            name   = row['Name']
            r = fetch_returns(ticker)
            if r is None:
                continue
            if r['date'] != as_of:
                stale.append(ticker)
                continue
            stock_returns.append({'ticker': ticker, 'name': name,
                                  'ret_1d': r['ret_1d'], 'ret_1w': r['ret_1w']})
        if stale:
            print(f"  [{etf}] 기준일 {as_of} 시세가 없어 제외: {stale}")

        if not stock_returns:
            print(f"  [{etf}] 종목 수익률 없음")
            continue

        stock_df = pd.DataFrame(stock_returns)

        top10_1d    = stock_df.sort_values('ret_1d', ascending=False).head(TOP_N)[['ticker','name','ret_1d']].rename(columns={'ret_1d':'ret'}).to_dict('records')
        bottom10_1d = stock_df.sort_values('ret_1d', ascending=True).head(TOP_N)[['ticker','name','ret_1d']].rename(columns={'ret_1d':'ret'}).to_dict('records')
        top10_1w    = stock_df.sort_values('ret_1w', ascending=False).head(TOP_N)[['ticker','name','ret_1w']].rename(columns={'ret_1w':'ret'}).to_dict('records')
        bottom10_1w = stock_df.sort_values('ret_1w', ascending=True).head(TOP_N)[['ticker','name','ret_1w']].rename(columns={'ret_1w':'ret'}).to_dict('records')

        sector_stocks[etf] = {
            'top_1d':    top10_1d,
            'bottom_1d': bottom10_1d,
            'top_1w':    top10_1w,
            'bottom_1w': bottom10_1w,
        }
        print(f"  [{etf}] {len(stock_returns)}개 종목 처리 완료")

    except Exception as e:
        print(f"  [{etf}] 처리 중 에러: {e}")
        continue

print(f"  섹터 종목 Winner/Loser 완료: {len(sector_stocks)}개 섹터")


# ─────────────────────────────────────────────
# 3. 팝업 상세 데이터
# ─────────────────────────────────────────────
all_syms = list(dict.fromkeys(
    winners_1d.index.tolist() + losers_1d.index.tolist() +
    winners_1w.index.tolist() + losers_1w.index.tolist() + SECTOR_TICKERS
))
detail = {}
print(f"상세 데이터 수집 중 ({len(all_syms)}개)...")
for i, sym in enumerate(all_syms):
    print(f"  [{i+1}/{len(all_syms)}] {sym}", end='\r')
    try:
        t = yf.Ticker(sym)
        daily  = get_daily(sym, period=DAILY_DAYS)
        weekly = t.history(period=WEEKLY_DAYS, interval='1wk', auto_adjust=True)
        holdings = []
        try:
            h = t.funds_data.top_holdings
            if h is not None and not h.empty:
                for _, row in h.head(10).iterrows():
                    holdings.append({'symbol':row.get('Symbol',''),
                                     'name':row.get('Name', str(row.name)),
                                     'weight':round(float(row.get('Holding Percent',0))*100,2)})
        except Exception:
            pass
        info = get_info(sym)
        
        # 이제 전역 ret_1d와 ret_1w가 완벽하게 딕셔너리로 유지되므로 안심하고 원래 코드 그대로 사용 가능합니다.
        detail[sym] = {
            'name':    name_map.get(sym, sym),
            'theme':   theme_map.get(sym, ''),
            'aum':     info.get('totalAssets'),
            'expense': info.get('annualReportExpenseRatio'),
            'ret_1d':  ret_1d.get(sym, 0),
            'ret_1w':  ret_1w.get(sym, 0),
            'daily':   {'dates': daily.index.strftime('%Y-%m-%d').tolist(),
                        'close': [round(v,2) for v in daily['Close'].tolist()],
                        'volume':[int(v) for v in daily['Volume'].tolist()]},
            'weekly':  {'dates': weekly.index.strftime('%Y-%m-%d').tolist(),
                        'close': [round(v,2) for v in weekly['Close'].tolist()],
                        'volume':[int(v) for v in weekly['Volume'].tolist()]},
            'holdings': holdings,
        }
    except Exception as e:
        print(f"\n  ⚠ {sym} 실패: {e}")
        detail[sym] = {'name':name_map.get(sym,sym),'theme':theme_map.get(sym,''),
                       'ret_1d':ret_1d.get(sym,0),'ret_1w':ret_1w.get(sym,0),
                       'daily':{},'weekly':{},'holdings':[]}
print(f"\n상세 수집 완료")

# ─────────────────────────────────────────────
# 4. 직렬화
# ─────────────────────────────────────────────
def make_bar_data(series):
    return {'symbols': series.index.tolist(),
            'names':   [name_map.get(s,s) for s in series.index],
            'returns': [round(float(v),2) for v in series.values]}
def make_sector_data(ret_map):
    syms = list(ret_map.keys())
    return {'symbols': syms,
            'names':   [SECTOR_NAMES.get(s,s) for s in syms],
            'returns': [ret_map[s] for s in syms]}

payload = {
    'date_1d':    f'{date_1d_from} ~ {date_1d_to}',
    'date_1w':    f'{date_1w_from} ~ {date_1w_to}',
    'winners_1d': make_bar_data(winners_1d),
    'losers_1d':  make_bar_data(losers_1d),
    'winners_1w': make_bar_data(winners_1w),
    'losers_1w':  make_bar_data(losers_1w),
    'sector_1d':  make_sector_data(sector_1d),
    'sector_1w':  make_sector_data(sector_1w),
    'detail':     detail,
    'rrg':        rrg_traces,
    'sector_stocks': sector_stocks,
}

def sanitize(obj):
    if isinstance(obj, dict):   return {k: sanitize(v) for k, v in obj.items()}
    if isinstance(obj, list):   return [sanitize(v) for v in obj]
    if isinstance(obj, float) and (math.isnan(obj) or math.isinf(obj)): return 0
    return obj

payload    = sanitize(payload)
data_json  = json.dumps(payload, ensure_ascii=False)

# ─────────────────────────────────────────────
# 5. index.html 생성 (템플릿에 데이터 embed)
# ─────────────────────────────────────────────
with open('etf_analysis/index.template.html', 'r', encoding='utf-8') as f:
    html = f.read()

html = html.replace('__ETF_DATA_PLACEHOLDER__', data_json)

with open('etf_analysis/index.html', 'w', encoding='utf-8') as f:
    f.write(html)

print("✓ etf_analysis/index.html 저장 완료")

missing = [t for t in RRG_TICKERS if t not in sector_stocks]
if missing:
    raise SystemExit(f"✗ 섹터 종목 Winner/Loser 누락: {missing} (나머지는 저장됨)")
