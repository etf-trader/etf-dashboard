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

for cmd in scripts:
    script = ' '.join(cmd)
    print(f"\n{'='*50}")
    print(f"  실행: {script}")
    print('='*50)
    result = subprocess.run([sys.executable, *cmd], check=False)
    if result.returncode != 0:
        print(f"⚠ {script} 실패 (returncode={result.returncode}), 계속 진행...")

print("\n✓ build_all.py 완료")
