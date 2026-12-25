#!/bin/bash
# 대시보드 데이터(etf_analysis/)를 gh-pages 브랜치에서 가져오거나 올린다.
#   ./data_branch.sh restore   직전 데이터를 가져옴 (재무 정보 재사용, 주 1회 갱신하는 재무제표에 필요)
#   ./data_branch.sh publish   현재 데이터를 배포
# gh-pages에는 항상 커밋 하나만 두고 덮어써서, 매일 바뀌는 데이터가 Git 기록에 쌓이지 않게 한다.
set -euo pipefail
cd "$(dirname "$0")"
BRANCH=gh-pages
TEMPLATE=etf_analysis/index.template.html   # 화면 디자인은 main의 것을 사용

case "${1:-}" in
restore)
  # 종료 코드: 0 = 브랜치 있음, 2 = 아직 없음, 그 외 = 조회 실패
  rc=0
  git ls-remote --exit-code --heads origin "refs/heads/$BRANCH" > /dev/null || rc=$?
  if [ "$rc" -eq 2 ]; then
    echo "$BRANCH 브랜치가 아직 없음 — 현재 폴더의 데이터를 사용"
    exit 0
  elif [ "$rc" -ne 0 ]; then
    echo "✗ $BRANCH 브랜치 조회 실패"
    exit "$rc"
  fi
  git fetch -q --depth=1 origin "$BRANCH"
  TMP=$(mktemp -d)
  git archive FETCH_HEAD etf_analysis | tar -x -C "$TMP"
  cp "$TEMPLATE" "$TMP/$TEMPLATE"
  find etf_analysis -mindepth 1 -delete
  cp -R "$TMP/etf_analysis/." etf_analysis/
  echo "✓ $BRANCH 데이터를 가져옴"
  ;;
publish)
  for f in etf_analysis/index.html etf_analysis/stocks/manifest.json; do
    [ -s "$f" ] || { echo "✗ $f 없음 — 배포 중단"; exit 1; }
  done
  REPO=$(pwd)
  SITE=$(mktemp -d)
  cp -R etf_analysis "$SITE/"
  touch "$SITE/.nojekyll"
  # 짧은 주소로 들어와도 대시보드로 이동
  echo '<!DOCTYPE html><meta charset="utf-8"><title>ETF Dashboard</title><meta http-equiv="refresh" content="0; url=etf_analysis/">' > "$SITE/index.html"
  # 작업 중인 브랜치와 스테이징 영역을 건드리지 않고 부모 없는 커밋을 만든다
  export GIT_INDEX_FILE="$SITE.index"
  (cd "$SITE" && git --git-dir="$REPO/.git" --work-tree=. add -A -f .)
  COMMIT=$(git commit-tree "$(git write-tree)" -m "auto: update dashboard $(TZ='Asia/Seoul' date '+%Y-%m-%d %H:%M KST')")
  git push -q --force origin "$COMMIT:refs/heads/$BRANCH"
  echo "✓ $BRANCH 배포 완료"
  ;;
*)
  echo "사용법: $0 restore|publish"
  exit 1
  ;;
esac
