"""
build_all.py
============
thematic_etf_scraper.py → build_etf.py → build_stock.py → fair_value.py 순서대로 실행
"""
import subprocess
import sys

scripts = [
    ['thematic_etf_scraper.py'],
    ['build_etf.py'],
    ['build_stock.py'],
    ['fair_value.py', '--all'],
]

failed = []
for cmd in scripts:
    script = ' '.join(cmd)
    print(f"\n{'='*50}")
    print(f"  실행: {script}")
    print('='*50)
    sys.stdout.flush()   # 하위 스크립트 로그와 순서가 섞이지 않도록
    result = subprocess.run([sys.executable, *cmd], check=False)
    if result.returncode != 0:
        print(f"⚠ {script} 실패 (returncode={result.returncode}), 계속 진행...")
        failed.append(script)

if failed:
    # 성공한 결과는 커밋되고, 워크플로는 실패로 표시되어 GitHub이 알림을 보냄
    print(f"\n::error::실패한 스크립트: {', '.join(failed)}")
    sys.exit(1)
print("\n✓ build_all.py 완료")
