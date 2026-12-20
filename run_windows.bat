@echo off
chcp 65001 >nul
setlocal
set PYTHONUTF8=1
cd /d "%~dp0"

echo ============================================================
echo  코인 급상승 스캔 + 텔레그램 자동 알림 봇 (Windows)
echo ============================================================
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo [오류] Python 이 설치되어 있지 않습니다.
    echo        https://www.python.org/downloads/ 에서 Python 3.9 이상을 설치하세요.
    echo        설치 시 "Add python.exe to PATH" 를 꼭 체크하세요.
    pause
    exit /b 1
)

if not exist ".env" (
    if exist ".env.example" (
        copy ".env.example" ".env" >nul
        echo [안내] .env 파일이 없어 .env.example 을 복사해 만들었습니다.
        echo        메모장으로 .env 를 열어 TELEGRAM_BOT_TOKEN 값을 채운 뒤 저장하고,
        echo        run_windows.bat 을 다시 실행하세요.
        echo.
        notepad ".env"
        pause
        exit /b 0
    ) else (
        echo [오류] .env / .env.example 파일이 없습니다. 패키지 파일을 같은 폴더에 두세요.
        pause
        exit /b 1
    )
)

if not exist ".venv\Scripts\python.exe" (
    echo [1/3] 가상환경(.venv) 생성 중...
    python -m venv .venv
    if errorlevel 1 (
        echo [오류] 가상환경 생성 실패
        pause
        exit /b 1
    )
)

echo [2/3] 패키지 설치 중 (requests, python-dotenv)...
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul 2>nul
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo [오류] 패키지 설치 실패. 인터넷 연결을 확인하세요.
    pause
    exit /b 1
)

echo [3/3] 봇 실행 (종료: Ctrl+C)
echo      - 1회 테스트만 하려면: run_windows.bat --once --dry-run
echo.
".venv\Scripts\python.exe" bot.py %*
echo.
echo 실행이 끝났습니다. 이 창은 닫아도 됩니다. (이 창을 닫으면 봇도 멈춥니다)
pause
endlocal
