"""
미국 상장 테마 ETF 리스트 수집기 v2
=====================================
필터: 미국 거래소 상장 + 이름이 THEMES 키워드에 해당 + EXCLUDE_NAME에 해당하지 않음
테마: THEMES에서 처음 일치한 항목
출력: etf_analysis/thematic_etfs_v2.csv          ← 전체 ETF (AUM 포함)
      etf_analysis/thematic_etfs_top1_v2.csv     ← 테마별 AUM 최대 1개
      etf_analysis/thematic_etfs_above_3b_v2.csv ← AUM 30억 달러 이상 ETF (AUM 내림차순 정렬)
"""

import re

import financedatabase as fd
import pandas as pd
import warnings

from market_data import get_info, refresh_due

warnings.filterwarnings('ignore')

pd.set_option('display.max_rows', None)
pd.set_option('display.max_columns', None)
pd.set_option('display.width', 120)
pd.set_option('display.max_colwidth', 50)

# ─────────────────────────────────────────────
# 필터 설정
# ─────────────────────────────────────────────
US_EXCHANGES = ['PCX', 'BTS', 'NGM', 'NMS', 'NYQ', 'NCM']
EXCLUDE_GROUPS = ['Alternatives', 'Cash', 'Commodities', 'Currencies', 'Derivatives', 'Fixed Income']

# (테마, 이름 정규식) — 위에서부터 처음 일치한 테마로 분류. 테마 추가/삭제는 여기서.
# 섹터 전체를 담는 ETF(XLK, VGT 등)는 Sector 차트와 겹치므로 의도적으로 뺐다.
THEMES = [
    ('Semiconductors',        r'semicond|chipmak|\bmemory\b|photonic'),
    ('Cybersecurity',         r'cyber ?security'),
    ('Nuclear & Uranium',     r'uranium|nuclear'),
    ('Clean Energy',          r'clean energy|clean edge green|clean power|cleantech|solar|wind energy|renewable|hydrogen|low carbon energy'),
    ('Battery & EV',          r'lithium|battery|electric vehicle|self-driving'),
    ('Aerospace & Defense',   r'aerospace|defen[sc]e|warfare|\bspace\b|drone|final frontiers'),
    ('AI & Robotics',         r'\bA\.?I\.?(?=\W|$)|artificial intelligence|robot|humanoid|autonomous'),
    ('Quantum',               r'quantum'),
    ('Software & Cloud',      r'software|cloud'),
    ('Internet & E-commerce', r'internet|e-?commerce|online retail|social media'),
    ('Gaming',                r'gaming|video game|esports|betting'),
    ('Fintech & Blockchain',  r'fintech|blockchain|crypto|digital payments'),
    ('Biotech & Genomics',    r'biotech|genom|immunology'),
    ('Pharma & Devices',      r'pharma|medical devices|healthcare providers|health care equipment'),
    ('Banks & Insurance',     r'\bbanks?\b|banking|insurance|broker-dealers|capital markets'),
    ('Gold & Silver Miners',  r'(gold|silver|precious metals).*miners|gold explorers'),
    ('Metals & Mining',       r'copper|metals|mining|\bsteel\b|rare earth|critical materials|nickel'),
    ('Oil, Gas & Pipelines',  r'\boil\b|natural gas|\bMLP\b|midstream|pipeline|energy infrastructure'),
    ('Infrastructure',        r'infrastructure|smart grid'),
    ('Water',                 r'\bwater\b'),
    ('Agriculture',           r'agribusiness|agriculture|agtech'),
    ('Natural Resources',     r'natural resources|timber'),
    ('Homebuilders',          r'homebuild|home construction'),
    ('Retail',                r'\bretail\b'),
    ('Transportation',        r'transportation|\bjets\b|shipping|airline'),
    ('Innovation',            r'innovation|disrupt'),
]

# 레버리지/인버스, 옵션 인컴, ETN, AI로 '운용'되는 일반 주식형, 비트코인 선물 혼합형, 리츠
EXCLUDE_NAME = (r'\b[23]x|3XShrs|\bbull\b|\bbear\b|inverse|income|yieldboost|floor|ETN\b|adrhedged|'
                r'AI[- ](?:powered|managed|enhanced)|bitcoin strategy|75/25|S&P 500|'
                r'\bDB\b|gold plus|bonds & gold|real estate|\bREIT|carbon (?:target|transition|allowance)')

MIN_AUM  = 3_000_000_000
MIN_ETFS = 20   # AUM 조건을 통과한 ETF가 이보다 적으면 조회 실패로 보고 기존 CSV 유지


def classify(name) -> str | None:
    """ETF 이름 → 테마. 해당 없으면 None"""
    if not isinstance(name, str) or re.search(EXCLUDE_NAME, name, re.I):
        return None
    return next((theme for theme, pattern in THEMES if re.search(pattern, name, re.I)), None)

# ─────────────────────────────────────────────
# 1. 데이터 로드 & 필터링
# ─────────────────────────────────────────────
print("Loading financedatabase ETFs...")
all_etfs = fd.ETFs().select().reset_index()
print(f"  Total in DB : {len(all_etfs):,}")

df = all_etfs[
    (all_etfs['currency'] == 'USD') &
    all_etfs['exchange'].isin(US_EXCHANGES) &
    all_etfs['isin'].notna() &
    ~all_etfs['category_group'].isin(EXCLUDE_GROUPS)
].copy()
df['theme'] = df['name'].map(classify)
df = df[df['theme'].notna()]
print(f"  필터 후      : {len(df):,}개")

# ─────────────────────────────────────────────
# 2. AUM 조회 (yfinance)
# ─────────────────────────────────────────────
print("\nAUM 조회 중 (yfinance)...")
tickers = df['symbol'].tolist()
try:
    prev = pd.read_csv('etf_analysis/thematic_etfs_v2.csv').set_index('symbol')['aum'].dropna().to_dict()
except Exception as e:
    print(f"  직전 AUM 재사용 불가: {e}")
    prev = {}

# AUM은 천천히 바뀌므로 오늘 차례인 ETF와 저장된 값이 없는 ETF만 조회
due = [t for t in tickers if t not in prev or refresh_due(t)]
print(f"  조회 {len(due)}개, 저장분 사용 {len(tickers) - len(due)}개")
aum_map = dict(prev)
BATCH = 50

for i in range(0, len(due), BATCH):
    batch = due[i:i+BATCH]
    for sym in batch:
        # 조회에 실패하면 직전 값을 유지
        aum_map[sym] = get_info(sym).get('totalAssets') or prev.get(sym)
    print(f"  {min(i+BATCH, len(due))}/{len(due)} 완료", end='\r')

print()
df['aum'] = pd.to_numeric(df['symbol'].map(aum_map), errors='coerce')

n_large = int((df['aum'] >= MIN_AUM).sum())
if n_large < MIN_ETFS:
    raise SystemExit(f"✗ AUM 조건을 통과한 ETF가 {n_large}개뿐 — AUM 조회 실패로 보고 기존 CSV 유지")

# ─────────────────────────────────────────────
# 3. 전체 저장
# ─────────────────────────────────────────────
out_cols = ['symbol', 'name', 'theme', 'category', 'family', 'exchange', 'aum']
out_cols = [c for c in out_cols if c in df.columns]

df[out_cols].to_csv('etf_analysis/thematic_etfs_v2.csv', index=False, encoding='utf-8-sig')
print(f"✓ etf_analysis/thematic_etfs_v2.csv 저장 ({len(df)}개)")

# ─────────────────────────────────────────────
# 4. 테마별 AUM 최대 1개
# ─────────────────────────────────────────────
top1 = (
    df[out_cols]
    .sort_values('aum', ascending=False, na_position='last')
    .groupby('theme', sort=False)
    .first()
    .reset_index()
    .sort_values('theme')
    .reset_index(drop=True)
)

print(f"\n테마별 대표 ETF ({len(top1)}개):")
print(top1[['theme', 'symbol', 'name', 'aum', 'category']].to_string(index=False))

top1.to_csv('etf_analysis/thematic_etfs_top1_v2.csv', index=False, encoding='utf-8-sig')
print("\n✓ etf_analysis/thematic_etfs_top1_v2.csv 저장 완료")

# ─────────────────────────────────────────────
# 5. AUM 30억 달러 이상 테마 ETF 추출 및 정렬 (Added Code)
# ─────────────────────────────────────────────
print("\n[추가 기능] AUM 30억 달러 이상 ETF 정렬 및 저장 중...")

# AUM 3,000,000,000 이상 조건 필터 및 내림차순 정렬
df_above_3b = (
    df[df['aum'] >= MIN_AUM][out_cols]
    .sort_values('aum', ascending=False)
    .reset_index(drop=True)
)

print(f"\nAUM 3B 이상 테마 ETF ({len(df_above_3b)}개):")
print(df_above_3b[['theme', 'symbol', 'name', 'aum']].to_string(index=False))

df_above_3b.to_csv('etf_analysis/thematic_etfs_above_3b_v2.csv', index=False, encoding='utf-8-sig')
print("\n✓ etf_analysis/thematic_etfs_above_3b_v2.csv 저장 완료")
