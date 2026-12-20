#!/usr/bin/env bash
# ============================================================
#  코인 급상승 스캔 + 텔레그램 자동 알림 봇 (macOS / Linux)
#  사용법:  chmod +x run_mac_linux.sh && ./run_mac_linux.sh
#         1회 테스트: ./run_mac_linux.sh --once --dry-run
# ============================================================
set -e
cd "$(dirname "$0")"

echo "============================================================"
echo " 코인 급상승 스캔 + 텔레그램 자동 알림 봇 (macOS / Linux)"
echo "============================================================"

PY=""
for cand in python3 python; do
  if command -v "$cand" >/dev/null 2>&1; then
    PY="$cand"
    break
  fi
done
if [ -z "$PY" ]; then
  echo "[오류] Python 3 이 필요합니다. https://www.python.org/downloads/ 에서 설치하세요."
  exit 1
fi
echo "[안내] Python: $($PY --version 2>&1)"

if [ ! -f ".env" ]; then
  if [ -f ".env.example" ]; then
    cp ".env.example" ".env"
    echo "[안내] .env 파일이 없어 .env.example 을 복사해 만들었습니다."
    echo "       아래 명령으로 .env 를 열어 TELEGRAM_BOT_TOKEN 값을 채운 뒤 다시 실행하세요:"
    echo "       nano .env   (또는 텍스트 편집기로 열기)"
    exit 0
  else
    echo "[오류] .env / .env.example 파일이 없습니다."
    exit 1
  fi
fi

if [ ! -x ".venv/bin/python" ]; then
  echo "[1/3] 가상환경(.venv) 생성 중..."
  "$PY" -m venv .venv
fi

echo "[2/3] 패키지 설치 중 (requests, python-dotenv)..."
.venv/bin/python -m pip install --upgrade pip >/dev/null 2>&1 || true
.venv/bin/python -m pip install -r requirements.txt

echo "[3/3] 봇 실행 (종료: Ctrl+C)"
echo "     - 1회 테스트만 하려면: ./run_mac_linux.sh --once --dry-run"
echo ""
exec .venv/bin/python bot.py "$@"
