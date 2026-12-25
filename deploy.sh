#!/bin/bash
set -e

echo "▶ 직전 데이터 가져오기..."
./data_branch.sh restore

echo "▶ build_all.py 실행..."
python build_all.py

echo "▶ 배포..."
./data_branch.sh publish
