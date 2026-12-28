# 🚀 코인 급상승 스캔 + 텔레그램 자동 알림 봇

PC(윈도우·맥) 또는 **아이폰(GitHub Actions)** 에서 30분마다 코인을 자동 스캔하고,
지금 진입하기 적절한 타점이 온 종목을 **텔레그램으로 자동 알림**해 주는 패키지입니다.

- **데이터**: Hyperliquid 공개 API (`metaAndAssetCtxs`, `candleSnapshot` 15m·1H·4H·1D) + `fomo.family` 공개 API (`prices`, `market-stats`)
- **확정 마감봉만 판정**: 아직 마감되지 않은 진행 중인 마지막 봉은 반드시 제외하고 **직전 확정 마감봉**만 사용
- **지표**: EMA20·EMA50, 직전 20봉 고점(20Hx), 거래량 배수(volR), RSI(14), 볼린저밴드, ADX, MACD, 펀딩비 과열(일간 환산) 필터, OI 변화 추적
- **fomo 교차 필터**: 실제 매매 가능 종목만 `[Perps 선물]` / `[Tokens 현물 · 체인명]` 으로 표기, 유동성 3단계 적용
- **트랙 분리**: `[트랙 A: 메이저]` / `[트랙 B: 알트·밈]` 기준을 섞지 않고 각각 판정
- **뉴스·트렌딩**: 블록미디어 RSS · 블록체인투데이 RSS · Cointelegraph RSS · CoinGecko 트렌딩 → 후보 코인 관련 기사 매칭 (수집 실패해도 스캔은 계속)
- **AI 브리핑은 선택**: 키가 없으면 **추가 비용 0원** 기본 모드(정량 지표 + 뉴스 링크)
- **중복 방지**: `state.json` 에 최근 알림을 기록해 같은 코인은 2시간(기본) 이내 재알림 안 함
- **HTF EMA200 동조 필터**: 1H 확정 종가가 1H EMA200 아래면 롱을, 위면 숏을 역추세로 차단(추가 API 호출 없음·기존 1H 캔들 재사용). 알림·AI 프롬프트에 `HTF 동조 (1H EMA200 위/아래)` 한 줄 표시
- **상관노출 지표**: 1H 확정 수익률 기준 BTC·ETH 상관계수(r), BTC 실현 베타(β)와 BTC ±5% 시 예상 변동을 알림·AI 프롬프트에 한 줄로 표시. 같은 방향 시그널이 최근 24시간 3종목을 넘으면 노출 경고 1줄을 붙임(경고만 · 알림 차단 없음)
- **레버리지 배수는 절대 추천하지 않습니다.** (투자 권유 아님)

---

## 0. 준비물

1. **텔레그램 계정**
2. **텔레그램 봇 만들기**: 텔레그램에서 **@BotFather** 에게 `/newbot` → 이름 정하면
   `123456789:AA...` 형태의 **봇 토큰**을 줍니다. 이걸 복사해 둡니다.
3. PC에서 돌릴 경우 **Python 3.9 이상** (아이폰 GitHub Actions 방식은 파이썬 설치 불필요)

---

## 1. `.env` 설정

1. 폴더 안의 **`.env.example`** 파일을 복사해 이름을 **`.env`** 로 바꿉니다.
2. 메모장(윈도우) / 텍스트 편집기(맥)로 `.env` 를 열고 채웁니다.

```ini
TELEGRAM_BOT_TOKEN=여기에_봇파더가_준_토큰
TELEGRAM_CHAT_ID=
GEMINI_API_KEY=
OPENAI_API_KEY=
```

- `TELEGRAM_BOT_TOKEN` : **필수**. BotFather가 준 토큰.
- `TELEGRAM_CHAT_ID` : **비워두세요.** 비워두면 봇이 `/start` 를 보낸 최신 채팅방을 자동으로 찾아 `state.json` 에 저장합니다. (직접 숫자로 넣어도 됩니다)
- `GEMINI_API_KEY` / `OPENAI_API_KEY` : **완전 선택**. 비워두면 0원 기본 모드.
- `SCAN_INTERVAL_MINUTES` : 스캔 주기(분), 기본 `30`
- `NOTIFY_COOLDOWN_MINUTES` : 중복 알림 방지(분), 기본 `120`

> ⚠️ `.env` 에는 개인 토큰이 들어 있으니 남에게 보내거나 인터넷에 올리지 마세요.

---

## 2. 텔레그램 봇에 `/start` 보내기

1. 텔레그램에서 방금 만든 봇을 검색해 대화를 엽니다.
2. **`/start`** 를 보냅니다. (1:1 채팅·그룹 채팅 모두 가능)
3. `TELEGRAM_CHAT_ID` 를 비워두었다면, 첫 알림을 보낼 때 봇이 **가장 최근 `/start` 를 보낸 채팅방 ID를 자동으로 찾아** `state.json` 에 저장하고 사용합니다.

> 채팅방을 자동으로 못 찾으면: PC 브라우저에서
> `https://api.telegram.org/bot<봇토큰>/getUpdates` 를 열어 `"chat":{"id": 숫자}` 를 확인해 `.env` 의 `TELEGRAM_CHAT_ID` 에 직접 넣으세요.

---

## 3. 실행하기

### 윈도우 🪟

1. `.env` 파일을 준비합니다 (1번 단계).
2. **`run_windows.bat`** 을 더블클릭합니다.
   - 처음 실행 시 `.venv` 가상환경 자동 생성 → `requests`, `python-dotenv` 자동 설치 → `bot.py` 실행
3. 1회 테스트만 해보고 싶으면 명령 프롬프트에서:
   ```
   run_windows.bat --once --dry-run
   ```

### 맥 / 리눅스 🍎🐧

터미널에서 이 폴더로 이동한 뒤:

```bash
chmod +x run_mac_linux.sh
./run_mac_linux.sh
```

- 처음 실행 시 `.venv` 가상환경 자동 생성 → 패키지 자동 설치 → 실행
- `.env` 가 없으면 `.env.example` 을 복사해 `.env` 를 만들어 주고 종료합니다 → `.env` 에 토큰을 채우고 다시 실행.
- 1회 테스트: `./run_mac_linux.sh --once --dry-run`

### 실행 모드 정리

| 명령 | 동작 |
|---|---|
| `python bot.py` | **기본 상시 루프** — 30분 간격으로 계속 스캔·알림 (종료: Ctrl+C) |
| `python bot.py --once` | **1회 스캔 후 종료** — 작업 스케줄러·GitHub Actions용 |
| `python bot.py --once --dry-run` | **텔레그램 전송 없이 콘솔 테스트** (알림 메시지 미리보기 출력, `state.json` 저장 안 함) |
| `python bot.py --interval 60` | 상시 루프 간격을 60분으로 변경 |
| `python bot.py --verbose` | 스캔한 전체 후보의 지표·제외 사유 출력 |

---

## 4. AI 브리핑 선택 연동 (안 해도 무료)

- `.env` 에 **`GEMINI_API_KEY`** 또는 **`OPENAI_API_KEY`** 를 넣으면, 1차 통과 후보의 지표·뉴스를 넘겨
  AI가 **진입 타점 해석 / 예상 보유 기간 / 리스크**를 5줄 이내로 브리핑해 알림에 붙습니다.
- 두 키를 **비워두면 외부 AI를 전혀 호출하지 않는 0원 기본 모드**로 동작합니다.
  (정량 지표 + 뉴스 링크 + 규칙 기반 스타일/보유기간 추정치가 담긴 깔끔한 알림이 그대로 전송됩니다)
- AI가 실패하거나 응답이 없어도 자동으로 기본 포맷으로 대체됩니다.
- 어떤 모드에서도 **레버리지 배수는 추천하지 않습니다.**

---

## 5. PC 없이 아이폰(GitHub Actions)으로 24시간 무료 실행하기 📱

아이폰 사파리/크롬 + GitHub 계정만 있으면 **PC 없이 24시간 자동 실행**이 가능합니다.
GitHub Actions의 예약 실행(`*/30 * * * *`)으로 30분마다 위 스캔을 돌립니다. (저장소를 **Public** 으로 만들면 무료·사용량 제한 없음)

> 🔑 준비: 먼저 텔레그램에서 봇을 만들고(`@BotFather`), 봇에게 **`/start`** 를 보내 두세요.

**1. GitHub 가입 → 새 저장소 만들기**
- `github.com` 에서 무료 가입 → 오른쪽 위 **+ → New repository**
- 이름 예: `crypto-scan-bot` → 공개 범위 **Public** 선택 → **Create repository**

**2. 파일 올리기** (아이폰 파일 앱에서 `crypto_scanner_telegram_bot.zip` 을 탭해 압축을 풉니다)
- 저장소 화면 → **Add file → Upload files** → 압축을 푼 파일들
  (`bot.py`, `requirements.txt`, `.env.example`, `README.md` 등)을 선택해 업로드 → **Commit changes**
- 워크플로 파일은 숨김 폴더(`.github`)라 아이폰에서 안 보일 수 있으니, **직접 만들기**가 가장 확실합니다:
  - 저장소 화면 → **Add file → Create new file**
  - 파일 이름 칸에 정확히 입력: `.github/workflows/scan.yml`
  - 이 패키지의 **`.github/workflows/scan.yml` 내용 전체**를 복사해 붙여넣기 → **Commit changes**

**3. Secrets 등록 (토큰을 코드에 적지 않고 안전하게 넣는 곳)**
- 저장소 → **Settings → Secrets and variables → Actions → New repository secret**
- 아래를 하나씩 추가합니다.
  - `TELEGRAM_BOT_TOKEN` : 봇파더가 준 토큰 **(필수)**
  - `TELEGRAM_CHAT_ID` : 채팅방 ID **(선택 — 비워두면 `/start` 보낸 방을 자동 감지)**
  - `GEMINI_API_KEY` 또는 `OPENAI_API_KEY` : **(선택 — 없으면 0원 기본 모드)**

**4. 첫 실행 테스트**
- 저장소 위쪽 **Actions** 탭 → 왼쪽 **Crypto Scanner Telegram Bot** → **Run workflow** 버튼 → **Run workflow**
- 1~2분 뒤 초록색 체크가 뜨고, 텔레그램에 알림(또는 콘솔 로그)이 오면 성공!

**5. 그 다음부터는 자동**
- 30분마다 자동으로 스캔·알림됩니다. (GitHub 서버 상황에 따라 몇 분~십여 분 늦어질 수 있음)
- `state.json`(중복 방지·OI 이력)은 `actions/cache` 로 실행 간에 자동으로 이어집니다.
- **참고**:
  - 저장소가 **Private** 이면 무료 한도(월 2,000분)가 있어 30분 주기로는 빠듯할 수 있습니다 → **Public** 추천.
  - 60일 동안 저장소에 커밋이 없으면 GitHub가 예약 실행을 잠시 멈춥니다 → Actions 탭에서 **Enable workflow** 를 누르면 다시 시작됩니다.
  - Secrets가 비어 있어도 워크플로는 에러 없이 돌아가며, 로그만 남깁니다.

---

## 6. 알림 읽는 법 / 판정 기준 요약

**트랙 구분**
- **트랙 A (메이저)** — BTC·ETH·SOL·BNB·XRP·DOGE·ADA·AVAX·LINK·LTC·BCH·DOT·TRX·TON·SUI 등 대형 코인
  - 거래량 배수 기준 완화(0.8배 이상), **상위 봉(4H·1D) 돌파와 심리적 라운드 넘버 돌파·안착** 중심
- **트랙 B (알트·밈)** — 그 외 중소형 알트/밈코인
  - **거래량 급증 필수(`volR >= 1.3`)**, RSI 과열(1H 70 / 4H 72 초과) 제외, 펀딩비 과열 제외
  - 숏스퀴즈성 15m 단발 급등(지속성 없는 스파이크)은 탈락

**fomo 표기 & 유동성 3단계 (전 종목 공통 · 롱·숏 동일)**
| 조건 | 처리 |
|---|---|
| 선물 24h 거래대금 **$3,000,000 미만** (저유동성 휩쏘 컷) | ❌ 제외 |
| 선물 24h 거래대금 **$3,000,000 ~ $5,000,000** (또는 현물 유동성 $200,000 미만) | ⚠️ **`[초기 단타·고위험]`** 태그 — 소액·짧은 익절 전용 |
| 선물 24h 거래대금 **$5,000,000 이상** 또는 **현물 유동성 $200,000 이상** | ✅ 일반 진입·스윙 가능 |

**대장 BTC 추세 필터 (스캔 시 먼저 판정)**
- BTC **4H·1H 모두 약세**(종가 < EMA20 또는 EMA20 < EMA50 역배열) → **알트 롱 시그널 보류** · 알트 숏 허용
- BTC가 **완전 약세가 아니면**(혼조/중립 또는 강세 정배열) → **알트 숏 시그널 보류**
- BTC 자체 시그널은 자기 차단 예외

**공통 제외 필터**
- **HTF EMA200 동조 필터** — 롱은 1H 확정 종가가 1H EMA200 **아래**면 역추세 차단(`1H EMA200 아래 역추세`), 숏은 1H EMA200 **위**면 역추세 차단(`1H EMA200 위 역추세`). 1H 확정 캔들 200봉 미만으로 EMA200이 없으면 차단하지 않음(기존 `min_bars_ema: 100` 안전장치 유지, 하위 호환)
- **신규 상장·캔들 100봉 미만(1H·4H) EMA 판정 제외** — 1H·4H 확정 마감봉이 100봉에 못 미치면 EMA50이 안정적이지 않아 롱·숏 모두 판정하지 않음 (`min_bars_ema: 100`)
- 미마감 봉 사용 금지 (직전 확정 마감봉만)
- 4H·1D 상위 추세 역배열
- 1H·4H 윗꼬리 매물(거래량 실린 긴 윗꼬리 + 종가 하단 마감)
- 펀딩비 일간 환산 **+0.10%/일 초과** 과열
- 1H 종가가 EMA20보다 6%(트랙 B) / 5%(트랙 A) 초과 이격 (추격 과열)
- **롱: 1H RSI > 70 또는 4H RSI > 72** 과열 구간 추격 매수 보류 (트랙 공통)
- **롱: 15m RSI > 72** 과열 구간 추격 매수 보류
- **숏: 15m 또는 1H RSI < 38** 과매도 바닥 추격 차단, **일간 펀딩비 ≤ -0.05%** 숏 스퀴즈 위험 차단
- 4H·1D EMA20 < EMA50 (트랙 B)

**진입 트리거 (확정 종가 기준)**
- 1H/4H/15m 확정봉이 **직전 20봉 고점(20Hx)을 돌파·안착** (트랙 B는 거래량 1.3배 이상)
- 또는 1H **첫 눌림목이 EMA20을 지지하고 양봉으로 반등 마감**
- (트랙 A) 라운드 넘버 돌파·안착, 1D 20봉 고점 돌파

**알림에 표시되는 것**
- `[Perps 선물]` / `[Tokens 현물 · 체인명]` 구분, 유동성 구간, 현재가·24h 변동·거래대금, OI(직전 스캔 대비 변화)와 펀딩비
- `🔗 상관노출` 한 줄 — 아래 상관노출 지표 참고
- 진입 타점 근거, 15m/1H/4H/1D 지표, `HTF 동조 (1H EMA200 위/아래)` 한 줄, 직전 20봉 고점, 관련 뉴스 링크, CoinGecko 트렌딩 순위
- 추천 스타일과 **예상 보유 기간(추정치)**, 리스크
- `※ 자동 스캔 정보이며 투자 권유가 아닙니다. 레버리지 배수는 추천하지 않습니다.`

**상관노출 지표 (참고용 표시 · 진입 필터 아님)**
Hyperliquid에서 이미 수집한 1H 확정 종가 캔들을 재사용해(추가 API 호출 없음 · BTC/ETH 1H 캔들만 보장) 시그널 종목마다 계산합니다. 판정·필터·중복 방지에는 쓰지 않습니다.
| 지표 | 계산 | 표시 |
|---|---|---|
| `btc_corr_1h` | BTC와의 1H 단순 수익률 `(c[i]/c[i-1]-1)` 피어슨 상관계수 r (마감시각이 겹치는 최근 최대 72봉, 공통 24봉 미만·분산 0이면 `-`) | `BTC r=0.82 (강동조)` — r ≥ 0.7 강동조 · ≥ 0.4 동조 · ±0.4 미만 중립 · ≤ -0.4 역상관 · ≤ -0.7 강역상관. BTC 자기 자신은 `1.0` |
| `eth_corr_1h` | ETH와의 같은 방식 피어슨 r (ETH 자기 자신은 `1.0`) | `ETH r=0.76` |
| `btc_beta_1h` | 실현 베타 `cov(코인, BTC) / var(BTC)` (BTC 자기 자신은 `1.0`) | `β=1.35` · 롱 `(BTC -5% 시 약 -6.8%)` · 숏 `(BTC +5% 시 약 +6.8%)` · β ≤ 0이면 `독립/역행` 안내 |
| 동일 방향 노출 경고 | `state.json`의 `last_notified_coins`에서 최근 24시간 같은 방향 시그널 종목 수 + 이번 배치 발송 예정 종목(중복 1종) | **3종목 초과 시** 메시지에 `⚠️ 동일 방향 노출 주의 (최근 24h N종)` 1줄 — 신규 시그널 차단 없음 |

예시: `🔗 상관노출: BTC r=0.82 (강동조) | ETH r=0.76 | β=1.35 (BTC -5% 시 약 -6.8%)`

**중복 방지**: 같은 코인은 마지막 알림 후 2시간(기본) 동안 다시 알리지 않습니다. (`state.json` 의 `last_notified_coins`)

---

## 7. 문제 해결

- **알림이 안 와요**
  - `.env`(또는 GitHub Secrets)에 `TELEGRAM_BOT_TOKEN` 이 정확한지 확인
  - 텔레그램에서 봇에게 **`/start`** 를 보냈는지 확인
  - `python bot.py --once --dry-run` 으로 스캔·판정은 되는지 먼저 확인
  - 진입 타점이 0종이면 알림을 보내지 않는 것이 정상입니다 (상시 루프·Actions 에서는 콘솔 로그만 남김)
- **채팅방 ID를 못 찾아요** → `https://api.telegram.org/bot<토큰>/getUpdates` 에서 `chat.id` 를 복사해 `TELEGRAM_CHAT_ID` 에 직접 입력
- **AI 브리핑이 안 붙어요** → 키가 비어 있으면 0원 기본 모드로 정상 동작하는 것입니다. 키 오류일 때는 로그에 실패 사유가 찍히고 기본 포맷으로 대체됩니다.
- **뉴스 수집 실패 로그** → 해당 매체만 건너뛰고 스캔은 계속됩니다.
- **429 / 타임아웃** → 자동으로 1~2회 재시도하며, 그래도 실패하면 다음 주기에 다시 시도합니다.

---

## 8. 파일 구성

```
crypto_scanner_telegram_bot/
├── bot.py                          # 스캔 + 텔레그램 알림 본체 (Python 3.9+)
├── test_bot.py                     # 오프라인 단위 테스트 (python test_bot.py)
├── .env.example                    # 환경변수 예시 (실제 토큰 없음 — 복사해서 .env 로)
├── requirements.txt                # requests, python-dotenv
├── run_windows.bat                 # 윈도우 자동 실행 (venv 생성·설치·실행)
├── run_mac_linux.sh                # 맥·리눅스 자동 실행
├── README.md                       # 이 문서
├── .gitignore                      # .env·state.json 등 민감 파일 업로드 방지
├── .github/workflows/scan.yml      # GitHub Actions 30분 자동 실행 (아이폰 24시간 무료)
└── state.json                      # (자동 생성) 중복 방지·채팅방 ID·OI 이력
```

---

## 부록: `.github/workflows/scan.yml` 직접 만들기 (복사용)

> GitHub 연결 권한에 따라 워크플로 파일이 자동 업로드되지 않았을 수 있습니다.
> 그럴 때는 저장소 페이지에서 **Add file → Create new file** → 파일 이름에 `.github/workflows/scan.yml` 입력 →
> 아래 내용 전체를 붙여넣기 → **Commit changes** 를 하면 됩니다. (아이폰 사파리/크롬에서도 가능)

```yaml
name: Crypto Scanner Telegram Bot

# 30분마다 자동 스캔 + Actions 탭에서 수동 실행 버튼(workflow_dispatch)
on:
  schedule:
    - cron: '*/30 * * * *'
  workflow_dispatch:

permissions:
  contents: read

# 이전 실행이 아직 돌고 있으면 겹치지 않게 순서대로 처리
concurrency:
  group: crypto-scanner-telegram
  cancel-in-progress: false

jobs:
  scan:
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps:
      - name: 1) 저장소 체크아웃
        uses: actions/checkout@v4

      - name: 2) 이전 state.json 복원 (중복 알림 방지 · OI 이력 유지)
        uses: actions/cache/restore@v4
        with:
          path: state.json
          key: scanner-state-${{ github.run_id }}
          restore-keys: |
            scanner-state-

      - name: 3) Python 설치
        uses: actions/setup-python@v5
        with:
          python-version: '3.11'

      - name: 4) 패키지 설치
        run: pip install -r requirements.txt

      - name: 5) 스캔 1회 실행 (30분마다 자동 알림)
        # Secrets 가 비어 있어도 봇이 에러 없이 동작합니다.
        # (TELEGRAM_BOT_TOKEN 이 없으면 콘솔 로그만 남기고 정상 종료)
        env:
          TELEGRAM_BOT_TOKEN: ${{ secrets.TELEGRAM_BOT_TOKEN }}
          TELEGRAM_CHAT_ID: ${{ secrets.TELEGRAM_CHAT_ID }}
          GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}
          OPENAI_API_KEY: ${{ secrets.OPENAI_API_KEY }}
          SCAN_INTERVAL_MINUTES: '30'
          NOTIFY_COOLDOWN_MINUTES: '120'
        run: python bot.py --once

      - name: 6) state.json 캐시 저장 (다음 실행으로 이어짐)
        if: always() && hashFiles('state.json') != ''
        uses: actions/cache/save@v4
        with:
          path: state.json
          key: scanner-state-${{ github.run_id }}
```
