# ETF Dashboard

미국 주식 시장을 매일 살펴보기 위한 대시보드입니다. GitHub Actions가 매일 데이터를 받아 페이지를 새로 만들고, GitHub Pages로 배포합니다.

**대시보드 열기:** https://etf-trader.github.io/etf-dashboard/etf_analysis/

## 볼 수 있는 것

**ETF 탭**
- 11개 섹터의 상대 강도(RRG)
- 섹터별 상승·하락 상위 10개 종목 (1D, 1W)
- 운용자산 30억 달러 이상 테마 ETF의 수익률 상위·하위 10개

**Stock 탭**
- 미국 기업 시가총액 상위 1,000개와 S&P 500 전체의 차트와 지표 (이동평균, 볼린저 밴드, RSI, 상대 강도, OBV 등)
- 연간 재무제표와 추정 적정가치

수익률은 거래일 기준이며, 1W는 5거래일입니다.

> 적정가치는 단순한 가정으로 계산한 참고용 추정치입니다. 실제 수익률로 검증하지 않았으며, 매매 신호가 아닙니다.

## 자동 업데이트

`.github/workflows/weekly_update.yml`의 **Daily Dashboard Update**가 매일 뉴욕 시간 오후 5시 17분에 예약되어 있습니다. GitHub 사정에 따라 몇 시간 늦게 시작될 수 있습니다. 시세는 매일 전부 받습니다. 재무 정보와 ETF 운용자산은 야후 조회를 줄이기 위해 종목을 나눠 3일에 한 번씩 조회하고, 연간 재무제표는 뉴욕 시간 토요일에 실행될 때만 갱신합니다.

- **직접 실행:** Actions 탭 → Daily Dashboard Update → Run workflow. 재무제표도 갱신하려면 `Also update financial statements`를 체크
- **빨간색(실패)으로 표시될 때:** 일부 데이터를 받지 못했다는 뜻입니다. 성공한 데이터는 저장되며, 원인은 실행 로그의 `✗`와 `⚠` 줄에서 볼 수 있습니다.

### 데이터 저장 위치

코드는 `main`에, 매일 바뀌는 데이터는 `gh-pages` 브랜치에 있습니다. `gh-pages`는 최신본 하나만 두고 매번 덮어쓰므로 저장소가 계속 커지지 않습니다. 직접 수정하지 마세요. 다음 실행 때 사라집니다.

## 내 컴퓨터에서 실행

Python 3.11 이상이 필요합니다.

```bash
pip install -r requirements.txt
```

배포된 최신 데이터를 가져옵니다.

```bash
./data_branch.sh restore
```

데이터를 새로 만들 때만 실행합니다. 10분 안팎 걸립니다.

```bash
python build_all.py
```

결과는 페이지를 로컬 서버로 열어 확인합니다. 파일을 직접 열면 Stock 탭의 데이터를 불러오지 못합니다.

```bash
python -m http.server 8000 --directory etf_analysis
```

그다음 브라우저에서 http://localhost:8000 을 엽니다.

## 파일 구성

| 파일 | 하는 일 |
|---|---|
| `build_all.py` | 아래 네 스크립트를 순서대로 실행 |
| `thematic_etf_scraper.py` | 테마 ETF 목록 수집. 테마는 `THEMES`에서 수정 |
| `build_etf.py` | ETF 탭 데이터를 계산해 `index.html` 생성 |
| `universe.py` | 다룰 종목 선정. 종목 수는 `TOP_N`에서 수정 |
| `build_stock.py` | 종목별 시세, 지표, 재무 정보 저장 |
| `fair_value.py` | 적정가치 계산. 가정은 파일 위쪽 상수에서 수정 |
| `build_financials.py` | 연간 재무제표 저장 (주 1회, `build_all.py`에 포함되지 않음) |
| `market_data.py` | 야후 시세 조회와 수익률 계산에 쓰는 공용 함수 |
| `data_branch.sh` | `gh-pages` 브랜치에서 데이터를 가져오거나 배포 |
| `etf_analysis/index.template.html` | 화면 디자인. `index.html`은 매번 새로 만들어지므로 이 파일을 수정 |

## 데이터 출처

- 시세와 재무 정보: Yahoo Finance ([yfinance](https://github.com/ranaroussi/yfinance))
- 시가총액 순위: Yahoo Finance
- S&P 500 및 섹터 구성종목: State Street (SSGA)
- ETF 목록과 기업 국적: [FinanceDatabase](https://github.com/JerBouma/FinanceDatabase)
