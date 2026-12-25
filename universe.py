"""
universe.py
===========
대시보드에서 다룰 종목 목록: 미국 기업 시가총액 상위 TOP_N개 + S&P 500 전체

- S&P 500: SSGA의 SPY 구성종목 파일
- 시가총액 순위: 야후 스크리너 (우선주·채권·해외 기업·중복 주식 종류는 제외)
한쪽 조회가 실패하면 직전 manifest.json의 목록을 대신 쓰고 problems에 기록한다.
"""
import io
import json
import re
import time

import financedatabase as fd
import pandas as pd
import requests
import yfinance as yf
from yfinance import EquityQuery

from market_data import get_info

TOP_N = 1000          # 시가총액 상위 몇 개까지 볼지
PAGE = 250            # 야후 스크리너가 한 번에 주는 최대 개수
EXCHANGES = ['NMS', 'NGM', 'NCM', 'NYQ', 'ASE', 'BTS']   # NASDAQ, NYSE, NYSE American, Cboe
SPY_URL = ('https://www.ssga.com/us/en/intermediary/library-content/products/'
           'fund-data/etfs/us/holdings-daily-us-en-spy.xlsx')
# 보통주가 아닌 증권: 우선주(JPM-PC)와 거래소에 상장된 채권
NOT_COMMON = re.compile(r'%|\b(?:notes?|sr nt|debentures?|preferred|pfd)\b', re.I)


def _retry(label, fn, attempts):
    for attempt in range(1, attempts + 1):
        try:
            return fn()
        except Exception as e:
            print(f"  {label} 오류 ({attempt}/{attempts}): {type(e).__name__}: {str(e)[:150]}")
            if attempt < attempts:
                time.sleep(5 * attempt)
    return None


def _fetch_sp500() -> dict:
    """{티커: 이름}"""
    r = requests.get(SPY_URL, headers={'User-Agent': 'Mozilla/5.0'}, timeout=30)
    if r.status_code != 200:
        raise Exception(f"HTTP {r.status_code}")
    df = pd.read_excel(io.BytesIO(r.content), skiprows=4, engine='openpyxl')
    if 'Local Currency' in df.columns:
        df = df[df['Local Currency'] == 'USD']
    if 'SEDOL' in df.columns:
        df = df[df['SEDOL'] != '-']
    df = df.dropna(subset=['Ticker'])
    out = {str(t).strip().replace('.', '-'): str(n) for t, n in zip(df['Ticker'], df['Name']) if str(t).strip()}
    if len(out) < 450:
        raise Exception(f"구성종목이 {len(out)}개뿐")
    return out


def _fetch_ranked(count: int) -> list:
    """시가총액 내림차순 [{'symbol', 'longName', ...}]"""
    query = EquityQuery('and', [EquityQuery('eq', ['region', 'us']),
                                EquityQuery('is-in', ['exchange', *EXCHANGES])])
    rows = {}
    for offset in range(0, count, PAGE):
        page = yf.screen(query, offset=offset, size=PAGE, sortField='intradaymarketcap', sortAsc=False)['quotes']
        rows.update({r['symbol']: r for r in page if r['symbol'] not in rows})
        if len(page) < PAGE:
            break
    if len(rows) < count * 0.9:
        raise Exception(f"{count}개 중 {len(rows)}개만 받음")
    return list(rows.values())


def _name(row: dict) -> str:
    return row.get('longName') or row.get('shortName') or row['symbol']


def _pick_us_companies(rows: list, sp500: dict, n: int) -> list:
    """상위 n개 미국 기업의 티커. 같은 회사의 주식 종류는 하나만 (S&P 500에 있으면 모두 유지)"""
    countries = fd.Equities().select()['country'].dropna().to_dict()
    # 같은 회사의 주식 종류 중 거래량이 가장 많은 것을 대표로
    main = {}
    for r in rows:
        volume = r.get('averageDailyVolume3Month') or 0
        if '-P' not in r['symbol'] and volume > main.get(_name(r), (-1, ''))[0]:
            main[_name(r)] = (volume, r['symbol'])
    sp500_names = {_name(r) for r in rows if r['symbol'] in sp500}

    picked = []
    for r in rows:
        if len(picked) >= n:
            break
        symbol, name = r['symbol'], _name(r)
        if symbol in sp500:
            picked.append(symbol)
            continue
        if '-P' in symbol or NOT_COMMON.search(name) or NOT_COMMON.search(r.get('shortName') or ''):
            continue
        if name in sp500_names or main[name][1] != symbol:
            continue
        # 데이터베이스에 없는 최근 상장 종목은 야후에서 확인
        country = countries.get(symbol) or get_info(symbol).get('country')
        if country == 'United States':
            picked.append(symbol)
    return picked


def load_universe(manifest_path: str, problems: list) -> list:
    """[{'ticker', 'name', 'sp500'}] — 시가총액 순, S&P 500 중 순위 밖 종목은 뒤에 추가"""
    try:
        with open(manifest_path, 'r', encoding='utf-8') as f:
            prev = json.load(f)['stocks']
    except Exception:
        prev = []

    sp500 = _retry('SSGA 구성종목', _fetch_sp500, 5)
    if sp500 is None:
        problems.append('SSGA 구성종목 다운로드 실패 — 직전 목록 사용')
        # sp500 표시가 없는 이전 형식은 전체가 S&P 500
        sp500 = {p['ticker']: p['name'] for p in prev if p.get('sp500', True)}

    # 제외될 종목(우선주, 해외 기업)을 감안해 넉넉히 받는다
    ranked = _retry('야후 시가총액 순위', lambda: _fetch_ranked(TOP_N * 2), 3)
    if ranked is None:
        problems.append('야후 시가총액 순위 조회 실패 — 직전 목록 사용')
        names = {p['ticker']: p['name'] for p in prev}
        picked = list(names)
    else:
        names = {r['symbol']: _name(r) for r in ranked}
        picked = _pick_us_companies(ranked, sp500, TOP_N)

    order = list(dict.fromkeys(picked + list(sp500)))
    if not order:
        raise SystemExit('✗ 종목 목록을 구하지 못했고 직전 목록도 없음')
    return [{'ticker': t, 'name': names.get(t) or sp500.get(t) or t, 'sp500': t in sp500} for t in order]
