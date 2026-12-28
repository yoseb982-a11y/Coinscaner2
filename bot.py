#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
🚀 코인 급상승(롱) + 하락(숏) 스캔 + 텔레그램 자동 알림 봇
====================================================
- 데이터: Hyperliquid 공개 API (metaAndAssetCtxs, candleSnapshot 15m/1H/4H/1D)
          + fomo.family 공개 API (prices, market-stats) 교차 필터
- 뉴스/트렌딩: 블록미디어 RSS · 블록체인투데이 RSS · Cointelegraph RSS · CoinGecko 트렌딩
- 판정: 반드시 '미마감 진행 중인 마지막 봉'을 제외한 '직전 확정 마감봉'만 사용
- 방향: 🟢 롱(상승 돌파·눌림목 지지) / 🔴 숏(하락 이탈·EMA20 저항 재하락) — 한 채팅방에서 구분 표시
        숏은 Hyperliquid Perps(선물) 거래 가능 종목만 대상, 과매도·음수 펀딩비(숏 스퀴즈) 필터 적용
- 알림: 텔레그램 sendMessage (TELEGRAM_BOT_TOKEN). CHAT_ID가 비어 있으면
        getUpdates에서 /start를 보낸 최신 채팅방을 자동으로 찾아 state.json에 저장
- AI 브리핑(선택): GEMINI_API_KEY 또는 OPENAI_API_KEY가 있을 때만 호출.
                    키가 없으면 추가 비용 0원, 정량 지표 + 뉴스 링크 포맷으로 전송
- 중복 방지: state.json의 last_notified_coins로 같은 코인 2시간(기본) 이내 재알림 방지
- 레버리지 배수는 절대 추천하지 않습니다.

실행 예:
    python bot.py                     # 30분 간격 상시 루프 (기본)
    python bot.py --once              # 1회 스캔 후 종료 (GitHub Actions/작업 스케줄러용)
    python bot.py --once --dry-run    # 텔레그램 전송 없이 콘솔에서 테스트 (state.json 미저장)
    python bot.py --interval 60       # 상시 루프 간격 변경(분)
"""

import argparse
import datetime
import json
import math
import os
import re
import sys
import threading
import time
import traceback
import xml.etree.ElementTree as ET
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

try:
    import requests
except ImportError:  # pragma: no cover
    print("requests 패키지가 필요합니다. 먼저 실행해 주세요:  pip install -r requirements.txt")
    sys.exit(1)

try:
    from dotenv import load_dotenv  # python-dotenv (선택: 없어도 내장 파서로 .env를 읽습니다)
except Exception:  # pragma: no cover
    load_dotenv = None


# ============================================================
# 기본 설정 / 경로
# ============================================================
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ENV_PATH = os.path.join(BASE_DIR, ".env")
STATE_PATH = os.path.join(BASE_DIR, "state.json")

KST = datetime.timezone(datetime.timedelta(hours=9))

HL_INFO_URL = "https://api.hyperliquid.xyz/info"
FOMO_BASE = "https://prod-api.fomo.family"
FOMO_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; CryptoScannerBot/1.0)",
    "Origin": "https://fomo.family",
    "Referer": "https://fomo.family/prices",
    "Accept": "application/json",
}
CG_TRENDING_URL = "https://api.coingecko.com/api/v3/search/trending"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"

NEWS_FEEDS = [
    ("블록미디어", "https://www.blockmedia.co.kr/feed"),
    ("블록체인투데이", "https://www.blockchaintoday.co.kr/rss/allArticle.xml"),
    ("Cointelegraph", "https://cointelegraph.com/rss"),
]

# fomo.family networkId -> 체인명 (fomo 공개 JS/API 기준)
NETWORK_NAMES = {
    1399811149: "Solana",
    1: "Ethereum",
    8453: "Base",
    56: "BNB Chain",
    4663: "Robinhood Chain",
    143: "Monad",
    5042: "Arc",
    99901: "Elysium",
}

# 트랙 A(메이저) 기본 목록 — .env의 MAJOR_COINS 로 덮어쓸 수 있음
DEFAULT_MAJOR_SYMBOLS = {
    "BTC", "ETH", "SOL", "BNB", "XRP", "DOGE", "ADA", "AVAX",
    "LINK", "LTC", "BCH", "DOT", "TRX", "TON", "SUI",
}

# 타임프레임별 수집 기간(ms)
TF_KEYS = ("15m", "1h", "4h", "1d")
TF_SPAN_MS = {
    "15m": 4 * 24 * 3600 * 1000,    # 약 384봉
    "1h": 15 * 24 * 3600 * 1000,    # 약 360봉
    "4h": 65 * 24 * 3600 * 1000,    # 약 390봉
    "1d": 230 * 24 * 3600 * 1000,   # 약 230봉
}
TF_LABEL = {"15m": "15m", "1h": "1H", "4h": "4H", "1d": "1D"}

# 유동성 3단계 기준 (트랙 B 규칙, 전 종목 공통 적용 — 롱·숏 동일)
#   제외   : 선물 24h 거래대금 < $3,000,000 (저유동성 휩쏘 컷)
#   고위험 : 선물 24h 거래대금 $3,000,000 ~ $5,000,000 (또는 현물 유동성 $200,000 미만) → 초기 단타·고위험
#   일반   : 선물 24h 거래대금 ≥ $5,000,000 또는 현물 유동성 ≥ $200,000
SPOT_LIQ_EXCLUDE_USD = 50_000
SPOT_LIQ_NORMAL_USD = 200_000
PERP_VOL_MIN_USD = 3_000_000       # 선물 24h 거래대금 절대 하한 — 미만은 롱·숏 모두 제외 (휩쏘 방지)
PERP_VOL_NORMAL_USD = 5_000_000    # 선물 24h 거래대금 일반 진입 기준 (기존 $1M → $5M 상향)

# 뉴스 매칭용 한글·영문 별칭(제목에 티커가 없어도 매칭되도록)
KOREAN_ALIASES = {
    "BTC": ["비트코인", "Bitcoin"], "ETH": ["이더리움", "이더", "Ethereum"],
    "SOL": ["솔라나", "Solana"], "BNB": ["바이낸스코인", "BNB Chain"],
    "XRP": ["리플", "Ripple"], "DOGE": ["도지코인", "도지", "Dogecoin"],
    "ADA": ["에이다", "Cardano"], "AVAX": ["아발란체", "Avalanche"],
    "LINK": ["체인링크", "Chainlink"], "LTC": ["라이트코인", "Litecoin"],
    "BCH": ["비트코인캐시", "Bitcoin Cash"], "DOT": ["폴카닷", "Polkadot"],
    "TRX": ["트론", "Tron"], "TON": ["톤코인", "Toncoin"], "SUI": ["수이", "Sui"],
    "NEAR": ["니어", "NEAR Protocol"], "APT": ["앱토스", "Aptos"],
    "ARB": ["아비트럼", "Arbitrum"], "OP": ["옵티미즘", "Optimism"],
    "INJ": ["인젝티브", "Injective"], "FIL": ["파일코인", "Filecoin"],
    "ATOM": ["코스모스", "Cosmos"], "HYPE": ["하이퍼리퀴드", "Hyperliquid"],
    "STRK": ["스타크넷", "Starknet"], "TAO": ["비텐서", "Bittensor"],
    "WLD": ["월드코인", "Worldcoin"], "ENA": ["에테나", "Ethena"],
    "ZEC": ["지캐시", "Zcash"], "XMR": ["모네로", "Monero"],
    "UNI": ["유니스왑", "Uniswap"], "AAVE": ["에이브", "Aave"],
    "PEPE": ["페페", "Pepe"], "WIF": ["도그위햇", "dogwifhat"],
    "SHIB": ["시바이누", "Shiba Inu"], "PENDLE": ["펜들", "Pendle"],
    "MORPHO": ["모르포", "Morpho"], "VIRTUAL": ["버추얼", "Virtuals"],
    "SEI": ["세이", "Sei"], "STX": ["스택스", "Stacks"],
    "RENDER": ["렌더", "Render"], "FET": ["페치", "Fetch"],
    "ONDO": ["온도", "Ondo"], "JUP": ["주피터", "Jupiter"],
    "CRV": ["커브", "Curve"], "XLM": ["스텔라", "Stellar"],
    "HBAR": ["헤데라", "Hedera"], "ICP": ["인터넷컴퓨터", "Internet Computer"],
    "ALGO": ["알고랜드", "Algorand"], "LDO": ["리도", "Lido"],
    "EIGEN": ["아이겐레이어", "EigenLayer"], "ZRO": ["레이어제로", "LayerZero"],
    "PUMP": ["펌프펀", "Pump.fun"], "kPEPE": ["페페"],
}

AI_SYSTEM_PROMPT = (
    "당신은 암호화폐 기술적 스캐너의 보조 분석가입니다. "
    "제공된 지표와 뉴스만 근거로 간결하고 담백한 한국어로 설명하세요. "
    "확정 수익, 투자 권유, 레버리지 배수 추천, 목표가 단정은 절대 하지 마세요."
)

LEVERAGE_RECO_RE = re.compile(
    r"(?:\d+(?:\.\d+)?\s*배\s*레버리지|레버리지\s*(?:는|를|:)?\s*\d+(?:\.\d+)?\s*배)"
)


def log(msg):
    ts = datetime.datetime.now(KST).strftime("%H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)


def fmt_kst(dt):
    return dt.strftime("%Y-%m-%d %H:%M")


def safe_float(v, default=None):
    try:
        if v is None:
            return default
        f = float(v)
        if math.isnan(f) or math.isinf(f):
            return default
        return f
    except Exception:
        return default


def env_int(name, default):
    try:
        return int(str(os.environ.get(name, "")).strip())
    except Exception:
        return default


def load_env():
    """python-dotenv가 있으면 사용하고, 없으면 내장 파서로 .env를 읽는다(기존 OS 환경변수는 덮어쓰지 않음)."""
    if os.path.exists(ENV_PATH):
        if load_dotenv is not None:
            try:
                load_dotenv(dotenv_path=ENV_PATH, override=False)
                return
            except Exception:
                pass
        try:
            with open(ENV_PATH, "r", encoding="utf-8") as f:
                for raw in f:
                    line = raw.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    key, val = line.split("=", 1)
                    key = key.strip().lstrip("\ufeff")
                    val = val.strip()
                    if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
                        val = val[1:-1]
                    if key and key not in os.environ:
                        os.environ[key] = val
        except Exception as e:
            log(f".env 읽기 실패(계속 진행): {e}")


def get_config():
    majors = DEFAULT_MAJOR_SYMBOLS
    env_majors = (os.environ.get("MAJOR_COINS") or "").strip()
    if env_majors:
        majors = {s.strip().upper() for s in env_majors.split(",") if s.strip()}
    cfg = {
        "TELEGRAM_BOT_TOKEN": (os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip(),
        "TELEGRAM_CHAT_ID": (os.environ.get("TELEGRAM_CHAT_ID") or "").strip(),
        "GEMINI_API_KEY": (os.environ.get("GEMINI_API_KEY") or "").strip(),
        "OPENAI_API_KEY": (os.environ.get("OPENAI_API_KEY") or "").strip(),
        "GEMINI_MODEL": (os.environ.get("GEMINI_MODEL") or "gemini-2.5-flash").strip(),
        "OPENAI_MODEL": (os.environ.get("OPENAI_MODEL") or "gpt-4o-mini").strip(),
        "scan_interval_minutes": max(1, env_int("SCAN_INTERVAL_MINUTES", 30)),
        "notify_cooldown_minutes": max(1, env_int("NOTIFY_COOLDOWN_MINUTES", 120)),
        "max_scan_coins": max(5, env_int("MAX_SCAN_COINS", 50)),
        "major_symbols": majors,
        # 판정 기준 (기본값: 트랙별 규칙)
        "volr_min_B": 1.3,
        "volr_min_A": 0.8,
        "funding_max_daily_pct": 0.10,   # 일간 환산 펀딩비 0.10%/일(=APR 약 36.5%) 초과 시 과열 제외
        "rsi_max_1h_A": 70.0,            # 롱 고점 추격 차단: 1H RSI 70 초과 제외 (기존 80 → 70)
        "rsi_max_1h_B": 70.0,            # 롱 고점 추격 차단: 1H RSI 70 초과 제외 (기존 76 → 70)
        "rsi_max_4h_A": 72.0,            # 롱 고점 추격 차단: 4H RSI 72 초과 제외 (기존 82 → 72)
        "rsi_max_4h_B": 72.0,            # 롱 고점 추격 차단: 4H RSI 72 초과 제외 (기존 78 → 72)
        "rsi_max_15m": 72.0,             # 롱: 15m RSI 72 초과 추격 매수 보류 (기존 85 → 72, 눌림 손절 방지)
        "max_ema_dist_pct_A": 5.0,       # 1H 종가가 EMA20보다 % 이상 위면 추격 과열 (기존 7 → 5)
        "max_ema_dist_pct_B": 6.0,       # 1H 종가가 EMA20보다 % 이상 위면 추격 과열 (기존 9 → 6)
        # 신규 상장·캔들 부족 안전장치: 1H·4H 확정 마감봉이 이 봉수 미만이면 EMA 판정 자체를 제외 (롱·숏 공통)
        "min_bars_ema": 100,
        # 숏(하락) 판정 기준 — 롱보다 엄격한 과매도·숏 스퀴즈 안전 필터
        "funding_min_daily_pct_short": -0.05,  # 일간 펀딩비 <= -0.05%/일이면 숏 스퀴즈 위험 차단 (기존 -0.15 → -0.05)
        "rsi_min_15m_short": 38.0,   # 15m RSI < 38 → 과매도 바닥 추격 금지 (기존 32 → 38)
        "rsi_min_1h_short": 38.0,    # 1H RSI < 38 → 과매도 제외 (기존 32 → 38)
        "rsi_min_4h_short": 22.0,    # 4H RSI < 22 → 과매도 제외
        "max_ema_drop_pct_A": 7.0,   # 1H 종가가 EMA20보다 % 이상 아래면 추격 매도 과다
        "max_ema_drop_pct_B": 9.0,
        # 숏 20Lx 하향 이탈 거래량 배수 — 하락은 거래량 폭발 없이 흘러내리는 경우를 반영해 완화
        "volr_min_A_short": 0.65,          # 트랙 A: 0.65배 이상 (기존 0.8)
        "volr_min_B_short": 0.95,          # 트랙 B: 0.95배 이상 (기존 1.3)
        "volr_sustain_1h_B_short": 0.7,    # 트랙 B 15m 이탈 시 1H 지속 거래량 0.7배 이상 (기존 0.9)
        "volr_min_pullback_short": 0.7,    # 눌림목 숏(EMA20 저항 재하락) 거래량 0.7배 유지
    }
    return cfg


# ============================================================
# 상태 파일 (state.json)
# ============================================================
def load_state(path=STATE_PATH):
    try:
        with open(path, "r", encoding="utf-8") as f:
            st = json.load(f)
        if isinstance(st, dict):
            st.setdefault("telegram_chat_id", None)
            st.setdefault("last_notified_coins", {})
            st.setdefault("oi_history", {})
            return st
    except FileNotFoundError:
        pass
    except Exception as e:
        log(f"state.json 읽기 실패(새로 시작): {e}")
    return {"telegram_chat_id": None, "last_notified_coins": {}, "oi_history": {}}


def save_state(state, path=STATE_PATH):
    try:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except Exception as e:
        log(f"state.json 저장 실패: {e}")


def notify_key(direction, ticker):
    """state.json 중복 방지 키 — 롱·숏이 서로 간섭하지 않게 LONG:/SHORT: 로 분리."""
    return f"{'SHORT' if direction == 'short' else 'LONG'}:{ticker}"


def get_last_notified(last_notified_coins, direction, ticker):
    """방향별 최근 알림 기록 조회. 롱은 기존 티커 단독 키(레거시)도 호환해 읽는다."""
    ln = last_notified_coins or {}
    rec = ln.get(notify_key(direction, ticker))
    if rec is None and direction != "short":
        rec = ln.get(ticker)
    return rec


# ============================================================
# HTTP 유틸
# ============================================================
def get_json(url, headers=None, timeout=20, retries=2):
    last_err = None
    for attempt in range(retries):
        try:
            r = requests.get(url, headers=headers or {"User-Agent": UA}, timeout=timeout)
            r.raise_for_status()
            return r.json()
        except Exception as e:
            last_err = e
            time.sleep(0.5 * (attempt + 1))
    raise last_err


def post_json(url, payload, headers=None, timeout=20, retries=3, throttle_hl=False):
    h = {"Content-Type": "application/json", "User-Agent": UA}
    if headers:
        h.update(headers)
    last_err = None
    for attempt in range(retries):
        try:
            if throttle_hl:
                _hl_throttle()
            r = requests.post(url, data=json.dumps(payload).encode("utf-8"), headers=h, timeout=timeout)
            r.raise_for_status()
            return r.json()
        except Exception as e:
            last_err = e
            status = getattr(getattr(e, "response", None), "status_code", None)
            if attempt >= retries - 1:
                break
            if status == 429:
                retry_after = None
                try:
                    retry_after = float(e.response.headers.get("Retry-After"))
                except Exception:
                    retry_after = None
                time.sleep(retry_after if retry_after else 4.0 * (attempt + 1))
            else:
                time.sleep(0.8 * (attempt + 1))
    raise last_err


# Hyperliquid info 요청은 동시에 몰리면 429가 날 수 있어 최소 간격을 둔다 (초당 약 4건).
_HL_LOCK = threading.Lock()
_HL_LAST_TS = [0.0]
HL_MIN_INTERVAL_SEC = 0.25


def _hl_throttle():
    with _HL_LOCK:
        now = time.time()
        wait = _HL_LAST_TS[0] + HL_MIN_INTERVAL_SEC - now
        if wait > 0:
            time.sleep(wait)
            now = _HL_LAST_TS[0] + HL_MIN_INTERVAL_SEC
        _HL_LAST_TS[0] = now


# ============================================================
# Hyperliquid 공개 API
# ============================================================
def fetch_hl_meta():
    """metaAndAssetCtxs → 종목별 현재가/24h 변동%/24h 거래대금/OI/펀딩비."""
    data = post_json(HL_INFO_URL, {"type": "metaAndAssetCtxs"}, timeout=25, retries=4, throttle_hl=True)
    if not isinstance(data, list) or len(data) < 2:
        raise ValueError("Hyperliquid metaAndAssetCtxs 응답 형식이 올바르지 않습니다")
    universe = (data[0] or {}).get("universe") or []
    ctxs_raw = data[1] or []
    out = {}
    for u, c in zip(universe, ctxs_raw):
        try:
            name = (u.get("name") or "").strip()
            if not name:
                continue
            mark = safe_float(c.get("markPx"))
            prev = safe_float(c.get("prevDayPx"))
            vol = safe_float(c.get("dayNtlVlm"), 0.0) or 0.0
            oi_coin = safe_float(c.get("openInterest"), 0.0) or 0.0
            funding = safe_float(c.get("funding"), 0.0) or 0.0
            if mark is None or mark <= 0:
                continue
            chg = ((mark / prev - 1.0) * 100.0) if (prev and prev > 0) else 0.0
            out[name] = {
                "name": name,
                "delisted": bool(u.get("isDelisted")),
                "mark": mark,
                "prev": prev,
                "chg24": chg,
                "vol24": vol,
                "oi_coin": oi_coin,
                "oi_usd": oi_coin * mark,
                "funding_hourly": funding,
                "funding_daily_pct": funding * 24.0 * 100.0,
                "funding_apr_pct": funding * 24.0 * 365.0 * 100.0,
            }
        except Exception:
            continue
    return out


def fetch_closed_candles(coin, interval, span_ms, now_ms):
    """candleSnapshot을 받아 '이미 마감된 봉'(T <= now_ms)만 반환."""
    payload = {
        "type": "candleSnapshot",
        "req": {
            "coin": coin,
            "interval": interval,
            "startTime": now_ms - span_ms,
            "endTime": now_ms,
        },
    }
    try:
        data = post_json(HL_INFO_URL, payload, timeout=20, retries=4, throttle_hl=True)
    except Exception:
        return []
    if not isinstance(data, list):
        return []
    closed = []
    for c in data:
        try:
            t_close = int(c.get("T", 0))
            if t_close <= 0 or t_close > now_ms:   # 진행 중인 미마감 마지막 봉 제외
                continue
            o = safe_float(c.get("o"))
            h = safe_float(c.get("h"))
            l = safe_float(c.get("l"))
            cl = safe_float(c.get("c"))
            v = safe_float(c.get("v"), 0.0) or 0.0
            if None in (o, h, l, cl):
                continue
            closed.append({
                "t": int(c.get("t", 0)),
                "T": t_close,
                "o": o, "h": h, "l": l, "c": cl, "v": v,
            })
        except Exception:
            continue
    closed.sort(key=lambda x: x["T"])
    # 같은 마감시각 중복 제거
    dedup = []
    for c in closed:
        if dedup and dedup[-1]["T"] == c["T"]:
            dedup[-1] = c
        else:
            dedup.append(c)
    return dedup


def fetch_all_candles(coins, now_ms, max_workers=3):
    result = {c: {tf: [] for tf in TF_KEYS} for c in coins}
    tasks = [(c, tf) for c in coins for tf in TF_KEYS]

    def work(args):
        c, tf = args
        return c, tf, fetch_closed_candles(c, tf, TF_SPAN_MS[tf], now_ms)

    if not tasks:
        return result
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        for c, tf, data in ex.map(work, tasks):
            result[c][tf] = data
    # 한 번 놓친 타임프레임은 잠시 쉬었다가 순서대로 재수집
    missing_tasks = [(c, tf) for c in coins for tf in TF_KEYS if not result[c][tf]]
    if missing_tasks:
        log(f"누락 캔들 {len(missing_tasks)}건 재수집 중...")
        time.sleep(2.0)
        for c, tf in missing_tasks:
            result[c][tf] = fetch_closed_candles(c, tf, TF_SPAN_MS[tf], now_ms)
    missing = [c for c in coins if not result[c].get("1h") or not result[c].get("4h")]
    if missing:
        log(f"캔들 일부 수집 실패({len(missing)}종: {', '.join(missing[:10])}{' ...' if len(missing) > 10 else ''}) — 해당 종목은 데이터 부족으로 보류")
    return result


# ============================================================
# fomo.family 공개 API (교차 필터 · 유동성 · 체인)
# ============================================================
def fetch_fomo_prices():
    j = get_json(FOMO_BASE + "/public/prices", headers=FOMO_HEADERS, timeout=30, retries=2)
    tokens = ((j.get("responseObject") or {}).get("tokens")) or []
    by_symbol = {}
    for t in tokens:
        try:
            allow = t.get("allowlist") or {}
            md = t.get("marketData") or {}
            tok = md.get("token") or {}
            if tok.get("isScam") is True:
                continue
            ticker = (allow.get("ticker") or "").strip().upper()
            if not ticker:
                continue
            nid = allow.get("networkId")
            liq = safe_float(md.get("liquidity"), 0.0) or 0.0
            chg = safe_float(md.get("change24"), 0.0) or 0.0
            entry = {
                "ticker": ticker,
                "name": tok.get("name") or ticker,
                "chain": NETWORK_NAMES.get(nid, f"Chain {nid}"),
                "network_id": nid,
                "address": allow.get("tokenAddress"),
                "liquidity": liq,
                "volume24": safe_float(md.get("volume24"), 0.0) or 0.0,
                "price": safe_float(md.get("priceUSD")),
                "chg24": chg * 100.0,
                "holders": md.get("holders"),
                "hidden": bool(md.get("isHiddenFromDiscovery")),
            }
            by_symbol.setdefault(ticker, []).append(entry)
        except Exception:
            continue
    # 보이는 토큰 우선, 그다음 유동성 큰 순
    for k in by_symbol:
        by_symbol[k].sort(key=lambda e: (not e["hidden"], e["liquidity"]), reverse=True)
    return by_symbol


def fomo_spot_info(ticker, fomo_by_symbol):
    """해당 티커의 fomo Tokens 현물 정보(가장 유동성 큰 체인 기준 + 전체 체인 목록)."""
    if not fomo_by_symbol:
        return None
    lst = fomo_by_symbol.get(ticker) or fomo_by_symbol.get((ticker or "").upper()) or []
    if not lst:
        return None
    best = lst[0]
    chains = []
    for e in lst:
        if e["chain"] not in chains:
            chains.append(e["chain"])
    return {
        "best": best,
        "chains": chains,
        "liquidity": best["liquidity"],
        "chg24": best["chg24"],
        "volume24": best["volume24"],
        "price": best["price"],
        "holders": best["holders"],
        "name": best["name"],
    }


def fetch_fomo_market_stats():
    try:
        j = get_json(FOMO_BASE + "/public/market-stats", headers=FOMO_HEADERS, timeout=15, retries=1)
        ro = j.get("responseObject") or {}
        g = ro.get("global") or {}
        s = ro.get("sentiment") or {}
        return {
            "btc_dominance": safe_float(g.get("btcDominancePercent")),
            "market_cap": safe_float(g.get("marketCapUsd")),
            "volume24": safe_float(g.get("volume24hUsd")),
            "fng_value": s.get("value"),
            "fng_class": s.get("classification"),
        }
    except Exception as e:
        log(f"fomo market-stats 조회 실패(계속 진행): {e}")
        return {}


# ============================================================
# 뉴스 RSS · CoinGecko 트렌딩
# ============================================================
def parse_rss(content, source, limit=25):
    root = ET.fromstring(content)
    out = []
    for el in root.iter():
        tag = el.tag.split("}")[-1].split(":")[-1].lower()
        if tag not in ("item", "entry"):
            continue
        title = None
        link = None
        date = ""
        for ch in list(el):
            ctag = ch.tag.split("}")[-1].split(":")[-1].lower()
            if ctag == "title" and title is None:
                title = "".join(ch.itertext()).strip()
            elif ctag == "link":
                if ch.text and ch.text.strip():
                    link = ch.text.strip()
                elif ch.attrib.get("href"):
                    link = ch.attrib["href"].strip()
            elif ctag in ("pubdate", "published", "updated", "date") and not date:
                date = (ch.text or "").strip()
        if title and link:
            title = re.sub(r"<[^>]+>", " ", title)
            title = re.sub(r"\s+", " ", title).strip()
            out.append({"source": source, "title": title, "link": link, "date": date})
        if len(out) >= limit:
            break
    return out


def fetch_news(limit_per_feed=25):
    items = []
    statuses = {}
    for source, url in NEWS_FEEDS:
        try:
            r = requests.get(
                url,
                headers={"User-Agent": UA, "Accept": "application/rss+xml, application/xml, text/xml, */*"},
                timeout=12,
            )
            r.raise_for_status()
            parsed = parse_rss(r.content, source, limit_per_feed)
            statuses[source] = len(parsed)
            items.extend(parsed)
        except Exception as e:
            statuses[source] = f"실패({type(e).__name__})"
            log(f"뉴스 수집 실패 [{source}] (건너뛰고 계속): {e}")
    seen = set()
    uniq = []
    for it in items:
        key = re.sub(r"\s+", "", it["title"]).lower()
        if not key or key in seen:
            continue
        seen.add(key)
        uniq.append(it)
    return uniq, statuses


def fetch_cg_trending():
    try:
        j = get_json(CG_TRENDING_URL, headers={"User-Agent": UA, "Accept": "application/json"}, timeout=15, retries=1)
        out = []
        for row in (j.get("coins") or []):
            it = row.get("item") or {}
            d = it.get("data") or {}
            pchg = d.get("price_change_percentage_24h")
            chg = None
            if isinstance(pchg, dict):
                chg = safe_float(pchg.get("usd"))
            elif isinstance(pchg, (int, float)):
                chg = float(pchg)
            price = d.get("price")
            if not isinstance(price, (int, float)):
                price = None
            out.append({
                "symbol": (it.get("symbol") or "").upper(),
                "name": it.get("name") or "",
                "rank": it.get("market_cap_rank"),
                "price": safe_float(price),
                "chg24": chg,
            })
        return out
    except Exception as e:
        log(f"CoinGecko 트렌딩 조회 실패(계속 진행): {e}")
        return []


def match_news(ticker, news_items, extra_names=None):
    """후보 티커/별칭/영문 이름이 제목에 있는 기사만 추린다."""
    ascii_terms = []
    if ticker and ticker.isalpha() and len(ticker) >= 3:
        ascii_terms.append(ticker)
    for nm in (extra_names or []):
        nm = (nm or "").strip()
        if nm and nm.upper() != ticker.upper() and len(nm) >= 4 and re.match(r"^[A-Za-z0-9 .\-]+$", nm):
            ascii_terms.append(nm)
    korean_terms = []
    for a in KOREAN_ALIASES.get(ticker, []):
        if not a or a == ticker:
            continue
        if re.match(r"^[A-Za-z0-9 .\-]+$", a):
            ascii_terms.append(a)
        else:
            korean_terms.append(a)
    seen_terms = set()
    patterns = []
    for term in ascii_terms:
        key = term.lower()
        if key in seen_terms:
            continue
        seen_terms.add(key)
        patterns.append(re.compile(r"(?<![A-Za-z0-9])" + re.escape(term) + r"(?![A-Za-z0-9])", re.IGNORECASE))
    out = []
    for it in news_items:
        title = it.get("title") or ""
        hit = any(p.search(title) for p in patterns)
        if not hit:
            low = title.lower()
            hit = any(a.lower() in low for a in korean_terms)
        if hit:
            out.append(it)
    return out


# ============================================================
# 기술적 지표
# ============================================================
def ema_series(values, period):
    if not values:
        return []
    k = 2.0 / (period + 1.0)
    out = [float(values[0])]
    for v in values[1:]:
        out.append(v * k + out[-1] * (1.0 - k))
    return out


def rsi_series(closes, period=14):
    n = len(closes)
    if n < period + 1:
        return [None] * n
    gains = []
    losses = []
    for i in range(1, n):
        ch = closes[i] - closes[i - 1]
        gains.append(max(ch, 0.0))
        losses.append(max(-ch, 0.0))
    ag = sum(gains[:period]) / period
    al = sum(losses[:period]) / period
    out = [None] * period
    out.append(100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al))
    for i in range(period, len(gains)):
        ag = (ag * (period - 1) + gains[i]) / period
        al = (al * (period - 1) + losses[i]) / period
        out.append(100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al))
    return out


def macd_series(closes):
    if len(closes) < 26:
        return None
    e12 = ema_series(closes, 12)
    e26 = ema_series(closes, 26)
    line = [a - b for a, b in zip(e12, e26)]
    sig = ema_series(line, 9)
    hist = [(a - b) * 2.0 for a, b in zip(line, sig)]
    return line, sig, hist


def bollinger(closes, period=20, k=2.0):
    if len(closes) < period:
        return None
    s = closes[-period:]
    mid = sum(s) / period
    var = sum((x - mid) ** 2 for x in s) / period
    sd = math.sqrt(max(var, 0.0))
    return mid, mid + k * sd, mid - k * sd


def adx_last(highs, lows, closes, period=14):
    if len(closes) < 2 * period + 1:
        return None
    trs = []
    pdm = []
    ndm = []
    for i in range(1, len(closes)):
        h, l, pc = highs[i], lows[i], closes[i - 1]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
        up = h - highs[i - 1]
        dn = lows[i - 1] - l
        pdm.append(up if (up > dn and up > 0) else 0.0)
        ndm.append(dn if (dn > up and dn > 0) else 0.0)

    def smooth(x):
        s = [sum(x[:period])]
        for i in range(period, len(x)):
            s.append(s[-1] - s[-1] / period + x[i])
        return s

    tr_s = smooth(trs)
    p_s = smooth(pdm)
    n_s = smooth(ndm)
    dxs = []
    for i in range(len(tr_s)):
        pdi = 100.0 * p_s[i] / tr_s[i] if tr_s[i] > 0 else 0.0
        ndi = 100.0 * n_s[i] / tr_s[i] if tr_s[i] > 0 else 0.0
        dxs.append(100.0 * abs(pdi - ndi) / (pdi + ndi) if (pdi + ndi) > 0 else 0.0)
    if len(dxs) < period:
        return None
    a = sum(dxs[:period]) / period
    for x in dxs[period:]:
        a = (a * (period - 1) + x) / period
    return a


def analyze_tf(candles):
    """확정 마감봉 리스트(오름차순) → 마지막 '확정 마감봉' 기준 지표 dict."""
    if not candles or len(candles) < 22:
        return None
    opens = [c["o"] for c in candles]
    closes = [c["c"] for c in candles]
    highs = [c["h"] for c in candles]
    lows = [c["l"] for c in candles]
    vols = [c["v"] for c in candles]
    n = len(closes)

    e20 = ema_series(closes, 20)
    e50 = ema_series(closes, 50) if n >= 50 else None
    e200 = ema_series(closes, 200) if n >= 200 else None
    rsi_s = rsi_series(closes, 14)
    macd_res = macd_series(closes) if n >= 26 else None
    bb = bollinger(closes, 20, 2.0) if n >= 20 else None
    adx_v = adx_last(highs, lows, closes, 14) if n >= 30 else None

    base = vols[-21:-1]
    vol_base = (sum(base) / len(base)) if base else 0.0
    volr = (vols[-1] / vol_base) if vol_base > 0 else 0.0
    base_prev = vols[-22:-2] if n >= 22 else []
    vol_base_prev = (sum(base_prev) / len(base_prev)) if base_prev else 0.0
    volr_prev = (vols[-2] / vol_base_prev) if (vol_base_prev > 0 and n >= 22) else 0.0

    hi20x = max(highs[-21:-1])
    lo20x = min(lows[-21:-1])
    rng = highs[-1] - lows[-1]
    upper_wick = highs[-1] - max(opens[-1], closes[-1])
    close_pos = ((closes[-1] - lows[-1]) / rng) if rng > 0 else 0.5
    upper_wick_ratio = (upper_wick / rng) if rng > 0 else 0.0

    bb_mid = bb[0] if bb else None
    bb_up = bb[1] if bb else None
    bb_lo = bb[2] if bb else None
    bb_pctb = None
    bb_bw = None
    if bb and bb_up is not None and bb_up > bb_lo:
        bb_pctb = (closes[-1] - bb_lo) / (bb_up - bb_lo)
        bb_bw = (bb_up - bb_lo) / bb_mid * 100.0 if bb_mid else None

    prev_close = closes[-2] if n >= 2 else closes[-1]
    chg1 = ((closes[-1] / prev_close - 1.0) * 100.0) if prev_close else 0.0
    chg4 = ((closes[-1] / closes[-5] - 1.0) * 100.0) if n >= 5 and closes[-5] else 0.0

    recent_closes = closes[-10:]
    recent_high_prev = max(highs[-11:-1]) if n >= 11 else hi20x
    recent_low_prev = min(lows[-11:-1]) if n >= 11 else lo20x
    higher_highs = max(highs[-5:]) > max(highs[-10:-5]) if n >= 10 else False
    higher_lows = min(lows[-5:]) > min(lows[-10:-5]) if n >= 10 else False

    return {
        "n": n,
        "bars": n,  # 확정 마감봉 개수 — 신규 상장·캔들 부족(100봉 미만) 안전장치에서 사용
        "open": opens[-1],
        "close": closes[-1],
        "high": highs[-1],
        "low": lows[-1],
        "volume": vols[-1],
        "prev_close": prev_close,
        "ema20": e20[-1],
        "ema50": e50[-1] if e50 else None,
        "ema200": e200[-1] if e200 else None,  # HTF EMA200 동조 필터용 (200봉 미만이면 None)
        "rsi": rsi_s[-1] if rsi_s else None,
        "macd_hist": macd_res[2][-1] if macd_res else None,
        "macd_hist_prev": macd_res[2][-2] if (macd_res and len(macd_res[2]) >= 2) else None,
        "macd_line": macd_res[0][-1] if macd_res else None,
        "macd_signal": macd_res[1][-1] if macd_res else None,
        "bb_mid": bb_mid, "bb_up": bb_up, "bb_lo": bb_lo,
        "bb_pctb": bb_pctb, "bb_bw": bb_bw,
        "adx": adx_v,
        "volr": volr,
        "volr_prev": volr_prev,
        "hi20x": hi20x,
        "lo20x": lo20x,
        "chg1": chg1,
        "chg4": chg4,
        "close_pos": close_pos,
        "upper_wick_ratio": upper_wick_ratio,
        "recent_closes": recent_closes,
        "recent_high_prev": recent_high_prev,
        "recent_low_prev": recent_low_prev,
        "higher_highs": higher_highs,
        "higher_lows": higher_lows,
        "close_time": candles[-1]["T"],
        "open_time": candles[-1]["t"],
    }


# ============================================================
# 숫자 포맷
# ============================================================
def fmt_price(p):
    if p is None:
        return "-"
    try:
        p = float(p)
    except Exception:
        return str(p)
    ap = abs(p)
    if ap >= 1000:
        return f"{p:,.2f}"
    if ap >= 100:
        return f"{p:,.3f}"
    if ap >= 1:
        return f"{p:,.4f}"
    if ap >= 0.01:
        return f"{p:.5f}"
    if ap == 0:
        return "0"
    return f"{p:.8f}".rstrip("0").rstrip(".")


def fmt_usd(v):
    if v is None:
        return "-"
    try:
        v = float(v)
    except Exception:
        return "-"
    a = abs(v)
    if a >= 1e9:
        return f"${v / 1e9:.2f}B"
    if a >= 1e6:
        return f"${v / 1e6:.2f}M"
    if a >= 1e3:
        return f"${v / 1e3:.1f}K"
    return f"${v:,.0f}"


def round_level(price):
    """심리적 라운드 넘버(가격 자릿수 기준 10분의 1 자리 단위)."""
    if not price or price <= 0:
        return 0.0, 1.0
    exp = math.floor(math.log10(price))
    step = 10.0 ** (exp - 1)
    return math.floor(price / step) * step, step


# ============================================================
# 후보 선정 · 판정
# ============================================================
def select_candidates(ctxs, trending, fomo_by_symbol, max_n, major_symbols=None, min_vol_usd=None):
    if major_symbols is None:
        major_symbols = get_config()["major_symbols"]
    vol_floor = PERP_VOL_MIN_USD if min_vol_usd is None else min_vol_usd
    trending_syms = {t["symbol"] for t in trending if t.get("symbol")}
    scored = []
    for name, c in ctxs.items():
        if c.get("delisted") or c["mark"] <= 0:
            continue
        vol = c["vol24"]
        if vol < vol_floor:   # 저유동성 휩쏘 컷 — 기본 $3M 미만은 롱 후보에서도 제외
            continue
        chg = c["chg24"]
        spot = fomo_spot_info(name, fomo_by_symbol)
        score = 0.0
        if name in major_symbols:
            score += 100
        if vol >= 5_000_000:
            score += 30
        elif vol >= 3_000_000:
            score += 20
        if chg >= 8:
            score += 18
        elif chg >= 4:
            score += 12
        elif chg >= 1.5:
            score += 6
        elif chg <= -8:
            score -= 6
        if name in trending_syms:
            score += 14
        if spot and spot["liquidity"] >= SPOT_LIQ_EXCLUDE_USD:
            if spot["chg24"] >= 20:
                score += 10
            elif spot["chg24"] >= 8:
                score += 5
        if score > 0:
            scored.append((score, name))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [n for _, n in scored[:max_n]], trending_syms


def select_short_candidates(ctxs, trending, fomo_by_symbol, max_n, major_symbols=None, min_vol_usd=None):
    """숏(하락) 후보 선정 — ctxs(Hyperliquid Perps)만 대상으로 하여 현물 전용 토큰은 제외된다."""
    if major_symbols is None:
        major_symbols = get_config()["major_symbols"]
    vol_floor = PERP_VOL_MIN_USD if min_vol_usd is None else min_vol_usd
    trending_syms = {t["symbol"] for t in trending if t.get("symbol")}
    scored = []
    for name, c in ctxs.items():
        if c.get("delisted") or c["mark"] <= 0:
            continue
        vol = c["vol24"]
        if vol < vol_floor:   # 저유동성 휩쏘 컷 — 기본 $3M 미만은 숏 후보에서도 제외
            continue
        chg = c["chg24"]
        spot = fomo_spot_info(name, fomo_by_symbol)
        score = 0.0
        if name in major_symbols:
            score += 100
        if vol >= 5_000_000:
            score += 30
        elif vol >= 3_000_000:
            score += 20
        # 하락 방향에 가점 (롱 후보 선정과 대칭)
        if chg <= -8:
            score += 18
        elif chg <= -4:
            score += 12
        elif chg <= -1.5:
            score += 6
        elif chg >= 8:
            score -= 6
        if name in trending_syms:
            score += 10
        if c.get("funding_daily_pct", 0.0) <= -0.03:
            score += 4
        if spot and spot["liquidity"] >= SPOT_LIQ_EXCLUDE_USD:
            if spot["chg24"] <= -20:
                score += 10
            elif spot["chg24"] <= -8:
                score += 5
        if score > 0:
            scored.append((score, name))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [n for _, n in scored[:max_n]], trending_syms


def evaluate_btc_trend(tfs):
    """대장 BTC의 4H·1H 확정 종가·EMA20·EMA50 배열로 시장 추세를 판정한다.

    - weak (알트 롱 차단 · 알트 숏 허용): 4H·1H 모두 약세 — 종가 < EMA20 또는 EMA20 < EMA50(역배열)
    - strong (알트 숏 차단) : 4H·1H 모두 강세 정배열 — 종가 > EMA20 > EMA50
    - 혼조/중립 (알트 숏 차단): 완전 약세가 확인되지 않은 상태 — 알트 숏은 weak일 때만 허용(block_short = not weak)
    데이터가 부족하면 None을 반환해 필터를 적용하지 않는다(기존 동작 유지).
    """
    t1 = (tfs or {}).get("1h")
    t4 = (tfs or {}).get("4h")
    if not t1 or not t4:
        return None

    def _state(tf):
        close = tf.get("close")
        ema20 = tf.get("ema20")
        ema50 = tf.get("ema50")
        if close is None or ema20 is None:
            return None
        bear_align = ema50 is not None and ema20 < ema50
        bull_align = ema50 is not None and ema20 > ema50
        return {
            "close": close, "ema20": ema20, "ema50": ema50,
            "weak": bool(close < ema20 or bear_align),
            "strong": bool(close > ema20 and bull_align),
            "bear_align": bool(bear_align), "bull_align": bool(bull_align),
        }

    s1 = _state(t1)
    s4 = _state(t4)
    if not s1 or not s4:
        return None
    weak = bool(s4["weak"] and s1["weak"])
    strong = bool(s4["strong"] and s1["strong"])
    if weak:
        label = "약세"
    elif strong:
        label = "강세 정배열"
    else:
        label = "혼조/중립"
    return {
        "4h": s4, "1h": s1,
        "weak": weak, "strong": strong, "label": label,
        "block_long": weak, "block_short": not weak,
    }


def btc_trend_summary(btc_trend):
    """로그·메시지용 BTC 추세 요약 문자열."""
    if not btc_trend:
        return "BTC 추세 데이터 부족(필터 미적용)"
    parts = []
    for key, label in (("4h", "4H"), ("1h", "1H")):
        s = btc_trend[key]
        pos = ">" if s["close"] >= s["ema20"] else "<"
        align = "정배열" if s["bull_align"] else ("역배열" if s["bear_align"] else "-")
        parts.append(f"{label} C ${fmt_price(s['close'])} {pos} EMA20 ${fmt_price(s['ema20'])} ({align})")
    if btc_trend["weak"]:
        effect = " → 알트 롱 시그널 보류 · 알트 숏 허용 (BTC 완전 약세)"
    else:
        effect = " → 알트 롱 허용 · 알트 숏 시그널 보류 (BTC 완전 약세 확인 전까지)"
    return f"BTC {btc_trend['label']} · " + " / ".join(parts) + effect


def check_min_bars(tfs, cfg):
    """1H·4H 확정 마감봉이 cfg['min_bars_ema'](기본 100) 미만인지 검사한다.
    반환: (부족 여부, 1H 봉수, 4H 봉수). bars 키가 없는 구형 지표 dict 항목은 검사하지 않는다."""
    min_bars = int(cfg.get("min_bars_ema", 100))
    t1 = tfs.get("1h") or {}
    t4 = tfs.get("4h") or {}
    b1 = t1.get("bars")
    b4 = t4.get("bars")
    insufficient = (b1 is not None and b1 < min_bars) or (b4 is not None and b4 < min_bars)
    return insufficient, b1, b4


def min_bars_reject_text(n1, n4, min_bars):
    s1 = str(n1) if n1 is not None else "-"
    s4 = str(n4) if n4 is not None else "-"
    return f"신규 상장·캔들 부족 (1H {s1}봉 / 4H {s4}봉 < {min_bars}봉) — EMA 판정 제외"


# ============================================================
# A/B 그림자 비교 (#3·#5 이전 기준 재판정 · 로그 전용 · 실전 알림/필터 무영향)
# ============================================================
SHADOW_OLD_VOL_MIN_USD = 1_000_000   # #3 이전 선물 24h 거래대금 하한 ($1M)
SHADOW_OLD_CAPS = {                  # #5 이전 롱 고점 과열 상한
    "rsi_max_1h_A": 80.0, "rsi_max_1h_B": 76.0,
    "rsi_max_4h_A": 82.0, "rsi_max_4h_B": 78.0,
    "max_ema_dist_pct_A": 7.0, "max_ema_dist_pct_B": 9.0,
}


def build_shadow_old_cfg(cfg):
    """#3·#5 이전(개선 전) 과열 상한을 적용한 그림자 전용 설정 복사본을 반환한다."""
    old_cfg = dict(cfg)
    old_cfg.update(SHADOW_OLD_CAPS)
    return old_cfg


def build_shadow_old_btc_trend(btc_trend):
    """#3 이전 숏 BTC 필터 재현: block_short = strong (BTC 강세 정배열일 때만 알트 숏 차단)."""
    if not btc_trend:
        return None
    old = dict(btc_trend)
    old["block_short"] = bool(btc_trend.get("strong"))
    return old


def _shadow_old_reason(live_res, ticker, direction, ctx, btc_trend):
    """실전 판정을 막은 사유가 #3·#5 변경점 중 어느 것인지 돌려준다. 해당 없으면 None."""
    reject = live_res.get("reject") or ""
    if live_res.get("status") == "excluded" or (ctx.get("vol24") or 0) < PERP_VOL_MIN_USD:
        return "vol_1m_3m"
    if direction == "short":
        if (
            btc_trend and not btc_trend.get("weak") and not btc_trend.get("strong")
            and str(ticker).upper() != "BTC" and "대장 BTC 약세 미확인 필터" in reject
        ):
            return "short_mixed"
        return None
    if reject.startswith("RSI 과열 (1H"):
        return "rsi_1h_70_80"
    if reject.startswith("RSI 과열 (4H"):
        return "rsi_4h_72_82"
    if reject.startswith("1H EMA20 이격 과다"):
        return "ema_dist"
    return None


def evaluate_shadow_old(ticker, track, ctx, tfs, spot, trending_syms, cfg, direction="long", btc_trend=None, live_res=None):
    """#3·#5 이전 기준(그림자)으로 후보 1종을 재판정한다. 읽기 전용 — 알림·상태·실전 판정에 쓰지 않는다.
    실전(live)에서는 탈락했지만 이전 기준으로는 통과하는 후보만 dict로 반환한다."""
    direction = "short" if str(direction).lower() == "short" else "long"
    if live_res is None:
        live_res = evaluate_candidate(
            ticker, track, ctx, tfs, spot, trending_syms, cfg,
            direction=direction, btc_trend=btc_trend,
        )
    if live_res.get("status") == "alert":
        return None
    reason = _shadow_old_reason(live_res, ticker, direction, ctx, btc_trend)
    if not reason:
        return None
    old_res = evaluate_candidate(
        ticker, track, ctx, tfs, spot, trending_syms, build_shadow_old_cfg(cfg),
        direction=direction, btc_trend=build_shadow_old_btc_trend(btc_trend),
        vol_min_usd=SHADOW_OLD_VOL_MIN_USD,
    )
    if old_res.get("status") != "alert":
        return None
    return {
        "symbol": ticker,
        "side": "SHORT" if direction == "short" else "LONG",
        "price": ctx.get("mark", live_res.get("price")),
        "reason": reason,
        "track": track,
        "btc_label": ((btc_trend or {}).get("label") or "데이터 부족"),
    }


def evaluate_candidate(ticker, track, ctx, tfs, spot, trending_syms, cfg, direction="long", btc_trend=None, vol_min_usd=None):
    """트랙 A/B 별 규칙으로 후보 1종을 판정 (direction: long=롱 / short=숏).
    btc_trend: evaluate_btc_trend() 결과. BTC 약세면 알트 롱을, 완전 약세(weak)가 아니면(혼조/중립·강세 정배열) 알트 숏을 차단한다.
    vol_min_usd: 유동성 하한 override (A/B 그림자 재판정 전용 · 실전 호출은 기본값 PERP_VOL_MIN_USD).
    status: alert / reject / excluded."""
    direction = "short" if str(direction).lower() == "short" else "long"
    mark = ctx["mark"]
    vol24 = ctx["vol24"]
    chg24 = ctx["chg24"]
    res = {
        "ticker": ticker, "track": track, "price": mark, "chg24": chg24, "vol24": vol24,
        "ctx": ctx, "spot": spot, "metrics": {}, "signals": [], "flags": {}, "score": 0.0,
        "status": "reject", "reject": None, "tier": None, "liq_label": "",
        "direction": direction,
        "direction_label": "숏" if direction == "short" else "롱",
        "tag": "[🔴 숏]" if direction == "short" else "[🟢 롱]",
        "notify_key": notify_key(direction, ticker),
    }

    # ---- fomo 교차 표기 & 유동성 3단계 ----
    perp_vol = vol24
    spot_liq = spot["liquidity"] if spot else None

    # 저유동성 휩쏘 컷: Hyperliquid 선물 24h 거래대금 $3M 미만은 롱·숏 모두 제외
    # (vol_min_usd는 A/B 그림자 재판정 전용 — 실전 호출은 항상 PERP_VOL_MIN_USD)
    vol_floor = PERP_VOL_MIN_USD if vol_min_usd is None else vol_min_usd
    if perp_vol < vol_floor:
        tier = "excluded"
        liq_label = f"선물 24h 거래대금 ${vol_floor:,.0f} 미만 제외 (저유동성 휩쏘 방지)"
    elif perp_vol >= PERP_VOL_NORMAL_USD or (spot_liq is not None and spot_liq >= SPOT_LIQ_NORMAL_USD):
        tier = "normal"
        liq_label = "일반 진입 가능"
    elif spot_liq is not None and spot_liq < SPOT_LIQ_EXCLUDE_USD:
        tier = "high_risk"
        liq_label = "초기 단타·고위험 (현물 유동성 $50,000 미만·선물 24h 거래대금 $5M 미만)"
    elif spot_liq is not None and spot_liq < SPOT_LIQ_NORMAL_USD:
        tier = "high_risk"
        liq_label = "초기 단타·고위험 (현물 유동성 $200,000 미만·선물 24h 거래대금 $5M 미만)"
    else:
        tier = "high_risk"
        liq_label = "초기 단타·고위험 (선물 24h 거래대금 $5M 미만)"

    res["tier"] = tier
    res["liq_label"] = liq_label
    if tier == "excluded":
        res["status"] = "excluded"
        res["reject"] = "유동성 기준 미달: " + liq_label
        return res

    if spot:
        chain_txt = " / ".join(spot["chains"][:3])
        res["market_type"] = f"[Perps 선물] + [Tokens 현물 · {chain_txt}]"
        res["market_type_short"] = f"Perps+Tokens({'+'.join(spot['chains'][:2])})"
    else:
        res["market_type"] = "[Perps 선물]"
        res["market_type_short"] = "Perps"

    t15 = tfs.get("15m")
    t1 = tfs.get("1h")
    t4 = tfs.get("4h")
    t1d = tfs.get("1d")
    res["metrics"] = {"15m": t15, "1h": t1, "4h": t4, "1d": t1d}
    if not t1 or not t4:
        res["reject"] = "확정 캔들 데이터 부족"
        return res

    # ---- 신규 상장·캔들 부족 안전장치 (1H·4H 100봉 미만 EMA 판정 제외 · 롱·숏 공통) ----
    bars_short, n1, n4 = check_min_bars(tfs, cfg)
    if bars_short:
        res["reject"] = min_bars_reject_text(n1, n4, int(cfg.get("min_bars_ema", 100)))
        return res

    # ---- 대장 BTC 추세 필터 (역추세 진입 차단 · BTC 자체 시그널은 예외) ----
    if btc_trend and str(ticker).upper() != "BTC":
        if direction == "long" and btc_trend.get("weak"):
            res["reject"] = "대장 BTC 약세 추세 필터 (4H·1H 모두 종가<EMA20 또는 역배열) — 알트 롱 보류"
            return res
        if direction == "short" and btc_trend.get("block_short"):
            res["reject"] = (
                f"대장 BTC 약세 미확인 필터 (BTC {btc_trend.get('label', '혼조/중립')} — 알트 숏은 4H·1H 모두 약세일 때만 허용)"
                " — 알트 숏 보류"
            )
            return res

    if direction == "short":
        return _evaluate_short_candidate(res, ticker, track, ctx, tfs, spot, trending_syms, cfg)

    # ---- HTF EMA200 동조 필터 (롱: 1H 확정 종가가 EMA200 아래면 역추세 차단 · ema200 없으면 미적용) ----
    ema200_1h = t1.get("ema200")
    if ema200_1h is not None and t1["close"] < ema200_1h:
        res["reject"] = "1H EMA200 아래 역추세"
        return res

    # ---- 공통 필터 ----
    # 1) 펀딩비 과열 (일간 환산)
    fund_daily = ctx["funding_daily_pct"]
    if fund_daily > cfg["funding_max_daily_pct"]:
        res["reject"] = f"펀딩비 과열 ({fund_daily:+.4f}%/일 > {cfg['funding_max_daily_pct']:.2f}%)"
        return res

    # 2) RSI 과열 필터
    r15 = t15["rsi"] if t15 else None
    r1 = t1["rsi"]
    r4 = t4["rsi"]
    rsi_max_1h = cfg["rsi_max_1h_A"] if track == "A" else cfg["rsi_max_1h_B"]
    rsi_max_4h = cfg["rsi_max_4h_A"] if track == "A" else cfg["rsi_max_4h_B"]
    if r1 is not None and r1 > rsi_max_1h:
        res["reject"] = f"RSI 과열 (1H {r1:.1f} > {rsi_max_1h:.0f})"
        return res
    if r4 is not None and r4 > rsi_max_4h:
        res["reject"] = f"RSI 과열 (4H {r4:.1f} > {rsi_max_4h:.0f})"
        return res
    if r15 is not None and r15 > cfg["rsi_max_15m"]:
        res["reject"] = f"RSI 과열 (15m {r15:.1f} > {cfg['rsi_max_15m']:.0f})"
        return res

    # 3) 1H EMA20 이격 과다 (추격 매수 방지)
    ema_dist1 = ((t1["close"] / t1["ema20"] - 1.0) * 100.0) if t1["ema20"] else 0.0
    max_ema_dist = cfg["max_ema_dist_pct_A"] if track == "A" else cfg["max_ema_dist_pct_B"]
    if ema_dist1 > max_ema_dist:
        res["reject"] = f"1H EMA20 이격 과다 (+{ema_dist1:.1f}% > {max_ema_dist:.1f}%)"
        return res

    # 4) 윗꼬리 매물(설거지) 필터 — 거래량 실린 긴 윗꼬리 + 종가 하단 마감
    for label, tf in (("1H", t1), ("4H", t4)):
        if (tf["volr"] >= 1.2 and tf["upper_wick_ratio"] >= 0.5 and tf["close_pos"] <= 0.45 and tf["chg1"] > 1.0):
            res["reject"] = f"{label} 윗꼬리 매물(고점 반납, 거래량 {tf['volr']:.2f}배)"
            return res

    # 5) 상위 추세(4H·1D) 필터
    ema_up_4h = t4["ema50"] is not None and t4["ema20"] > t4["ema50"]
    above50_4h = t4["ema50"] is not None and t4["close"] > t4["ema50"]
    ema_up_1d = t1d is not None and t1d["ema50"] is not None and t1d["ema20"] > t1d["ema50"]
    above50_1d = t1d is not None and t1d["ema50"] is not None and t1d["close"] > t1d["ema50"]
    above20_1d = t1d is not None and t1d["close"] > t1d["ema20"]
    bear_1d = t1d is not None and t1d["ema50"] is not None and t1d["close"] < t1d["ema50"] and t1d["ema20"] < t1d["ema50"]
    htf_bear = bear_1d and (t4["ema50"] is not None and t4["close"] < t4["ema50"])

    if track == "B":
        htf_ok = (ema_up_4h and above50_4h) or (ema_up_1d and above50_1d and above20_1d and above50_4h)
        if bear_1d:
            res["reject"] = "상위 추세 역배열 (1D EMA20<EMA50·종가<EMA50)"
            return res
    else:
        htf_ok = (above50_4h or above20_1d) and not htf_bear
    if not htf_ok:
        res["reject"] = "상위 추세(4H·1D) 정배열 미충족"
        return res

    # ---- 확정 종가 기준 트리거 ----
    volr_min = cfg["volr_min_A"] if track == "A" else cfg["volr_min_B"]
    flags = {}
    signals = []
    score = 0.0

    break_4h = (
        t4["close"] > t4["hi20x"] and t4["volr"] >= volr_min
        and t4["close"] > t4["open"] and t4["close_pos"] >= 0.5
    )
    break_1h = (
        t1["close"] > t1["hi20x"] and t1["volr"] >= volr_min
        and t1["close"] > t1["open"] and t1["close_pos"] >= 0.5
    )
    break_15m = bool(
        t15 and t15["close"] > t15["hi20x"] and t15["volr"] >= volr_min
        and t15["close"] > t15["open"] and t15["close_pos"] >= 0.5
    )
    sustained_15m = bool(
        t1["close"] > t1["ema20"] and t1["volr"] >= (0.9 if track == "B" else 0.6)
    )
    touched_ema = t1["low"] <= t1["ema20"] * 1.008
    held_ema = t1["close"] >= t1["ema20"]
    bullish_1h = t1["close"] > t1["open"] and t1["close_pos"] >= 0.55
    prior_ext = t1["recent_high_prev"] >= t1["ema20"] * 1.02
    rsi_ok_pb = t1["rsi"] is not None and 40.0 <= t1["rsi"] <= 70.0
    pullback_1h = bool(
        touched_ema and held_ema and bullish_1h and prior_ext and rsi_ok_pb
        and t1["volr"] >= 0.7 and ema_up_4h and above50_4h
    )
    break_1d = bool(
        t1d and t1d["close"] > t1d["hi20x"] and t1d["close"] > t1d["open"]
        and t1d["volr"] >= volr_min
    )

    # 트랙 B: 숏스퀴즈성 단발 급등(지속성 없는 15m 스파이크) 탈락
    if track == "B" and t15 and t15["chg1"] > 15.0 and t15["volr"] > 3.0 and t15["volr_prev"] < 0.8:
        res["reject"] = "15m 단발 급등(숏스퀴즈성) — 거래량 지속성 미확인"
        return res

    # 트랙 A: 라운드 넘버 돌파·안착
    lvl, step = round_level(t1["close"])
    round_ok = False
    round_desc = ""
    if lvl > 0:
        crossed = t1["prev_close"] < lvl <= t1["close"]
        recent_before = t1["recent_closes"][-7:-1] if len(t1["recent_closes"]) >= 2 else []
        holding = (0 <= (t1["close"] - lvl) / lvl <= 0.005) and bool(recent_before) and min(recent_before) < lvl
        round_ok = crossed or holding
        if round_ok:
            round_desc = (
                f"라운드 넘버 ${fmt_price(lvl)} {'돌파' if crossed else '위 안착'}"
                f" (이격 {(t1['close'] / lvl - 1.0) * 100.0:+.2f}%)"
            )

    if track == "A":
        base_trigger = (
            break_4h or break_1h or (break_15m and t1["close"] > t1["ema20"])
            or pullback_1h or (break_1d and t1["close"] > t1["ema20"])
        )
        trigger = base_trigger and (round_ok or break_4h or pullback_1h or break_1d)
    else:
        trigger = break_4h or break_1h or (break_15m and sustained_15m) or pullback_1h

    if not trigger:
        res["reject"] = "진입 트리거 미충족 (확정 종가 돌파/눌림목 지지 대기)"
        return res

    # ---- 신호 문구 & 점수 ----
    if break_4h:
        signals.append(
            f"4H 확정봉 종가 ${fmt_price(t4['close'])} > 직전 20봉 고점(20Hx) ${fmt_price(t4['hi20x'])} 돌파·안착 "
            f"(거래량 {t4['volr']:.2f}배, RSI {t4['rsi']:.1f})" if t4["rsi"] is not None else
            f"4H 확정봉 종가 ${fmt_price(t4['close'])} > 직전 20봉 고점(20Hx) ${fmt_price(t4['hi20x'])} 돌파·안착 (거래량 {t4['volr']:.2f}배)"
        )
        score += 32
    if break_1h:
        signals.append(
            f"1H 확정봉 종가 ${fmt_price(t1['close'])} > 직전 20봉 고점(20Hx) ${fmt_price(t1['hi20x'])} 돌파·안착 "
            f"(거래량 {t1['volr']:.2f}배, RSI {t1['rsi']:.1f})" if t1["rsi"] is not None else
            f"1H 확정봉 종가 ${fmt_price(t1['close'])} > 직전 20봉 고점(20Hx) ${fmt_price(t1['hi20x'])} 돌파·안착 (거래량 {t1['volr']:.2f}배)"
        )
        score += 26
    if break_15m and (track == "A" or sustained_15m):
        signals.append(
            f"15m 확정봉 종가 ${fmt_price(t15['close'])} > 직전 20봉 고점(20Hx) ${fmt_price(t15['hi20x'])} 돌파 "
            f"(거래량 {t15['volr']:.2f}배)" + ("" if track == "A" else " · 1H 거래량 지속")
        )
        score += 16
    if pullback_1h:
        signals.append(
            f"1H 눌림목 지지: 저가 ${fmt_price(t1['low'])}가 EMA20(${fmt_price(t1['ema20'])}) 지지 후 "
            f"종가 ${fmt_price(t1['close'])} 양봉 반등 마감 (RSI {t1['rsi']:.1f})"
        )
        score += 20
    if track == "A" and round_ok:
        signals.append(round_desc)
        score += 10
    if break_1d:
        signals.append(
            f"1D 확정봉 종가 ${fmt_price(t1d['close'])} > 직전 20봉 고점 ${fmt_price(t1d['hi20x'])} 돌파 "
            f"(거래량 {t1d['volr']:.2f}배)"
        )
        score += 20

    score += min(t1["volr"], 3.0) * 4.0 + min(t4["volr"], 3.0) * 3.0
    if t1d and t1d["ema50"] is not None and t1d["ema20"] > t1d["ema50"] and t1d["close"] > t1d["ema50"]:
        score += 8
    if ticker in trending_syms:
        score += 6
    if track == "A":
        score += 5

    flags.update({
        "break_4h": break_4h, "break_1h": break_1h, "break_15m": break_15m,
        "pullback_1h": pullback_1h, "break_1d": break_1d, "round_ok": round_ok,
    })
    res["flags"] = flags
    res["signals"] = signals
    res["score"] = score
    res["status"] = "alert"
    return res


def _evaluate_short_candidate(res, ticker, track, ctx, tfs, spot, trending_syms, cfg):
    """하락(숏) 타점 판정 — Hyperliquid Perps(선물) 거래 가능 종목만 대상 (현물 전용 토큰 제외).
    핵심 전제는 4H 하락 추세(EMA20<EMA50·종가<EMA50) + 1H 하락 구조(종가<EMA20<EMA50)이며,
    1D는 완연한 강세 정배열(종가>EMA20>EMA50)일 때만 역추세 숏으로 제외한다.
    진입 트리거는 1H·15m 확정 종가 기준 20Lx 하향 이탈 또는 EMA20 저항 재하락(눌림목 숏).
    숏 스퀴즈·과매도 안전 필터(RSI 바닥, 음수 펀딩비)는 롱보다 엄격하게 적용한다."""
    t15 = tfs.get("15m")
    t1 = tfs.get("1h")
    t4 = tfs.get("4h")
    t1d = tfs.get("1d")

    # ---- 신규 상장·캔들 부족 안전장치 (1H·4H 100봉 미만 EMA 판정 제외) ----
    bars_short, n1, n4 = check_min_bars(tfs, cfg)
    if bars_short:
        res["reject"] = min_bars_reject_text(n1, n4, int(cfg.get("min_bars_ema", 100)))
        return res

    # 숏은 Hyperliquid Perps(선물)에서만 진입 가능 — 현물 전용 토큰 제외
    res["market_type"] = "[Perps 선물]"
    res["market_type_short"] = "Perps"
    if ctx.get("delisted"):
        res["reject"] = "상장폐지 종목 — 숏 대상 제외"
        return res

    # ---- HTF EMA200 동조 필터 (숏: 1H 확정 종가가 EMA200 위면 역추세 차단 · ema200 없으면 미적용) ----
    ema200_1h = t1.get("ema200")
    if ema200_1h is not None and t1["close"] > ema200_1h:
        res["reject"] = "1H EMA200 위 역추세"
        return res

    # ---- 숏 스퀴즈·과매도 안전 필터 (롱보다 엄격) ----
    # 1) 음수 펀딩비 과열 컷 — 너무 마이너스면 숏 스퀴즈 위험
    fund_daily = ctx["funding_daily_pct"]
    fund_min = cfg["funding_min_daily_pct_short"]
    if fund_daily <= fund_min:
        res["reject"] = (
            f"음수 펀딩비 과열 ({fund_daily:+.4f}%/일 <= {fund_min:.2f}%) — 숏 스퀴즈 위험"
        )
        return res

    # 2) RSI 과매도 필터 — 바닥 추격 금지
    r15 = t15["rsi"] if t15 else None
    r1 = t1["rsi"]
    r4 = t4["rsi"]
    if r15 is not None and r15 < cfg["rsi_min_15m_short"]:
        res["reject"] = f"RSI 과매도 (15m {r15:.1f} < {cfg['rsi_min_15m_short']:.0f})"
        return res
    if r1 is not None and r1 < cfg["rsi_min_1h_short"]:
        res["reject"] = f"RSI 과매도 (1H {r1:.1f} < {cfg['rsi_min_1h_short']:.0f})"
        return res
    if r4 is not None and r4 < cfg["rsi_min_4h_short"]:
        res["reject"] = f"RSI 과매도 (4H {r4:.1f} < {cfg['rsi_min_4h_short']:.0f})"
        return res

    # 3) 1H EMA20 음의 이격 과다 (추격 매도 방지)
    ema_dist1 = ((t1["close"] / t1["ema20"] - 1.0) * 100.0) if t1["ema20"] else 0.0
    max_ema_drop = cfg["max_ema_drop_pct_A"] if track == "A" else cfg["max_ema_drop_pct_B"]
    if ema_dist1 < -max_ema_drop:
        res["reject"] = f"1H EMA20 음의 이격 과다 ({ema_dist1:.1f}% < -{max_ema_drop:.1f}%)"
        return res

    # 4) 상위 추세 — 4H 하락 추세는 핵심 전제, 1D는 완연한 강세 정배열일 때만 역추세 숏 제외
    if not t1d or t1d.get("ema50") is None:
        res["reject"] = "1D EMA50 데이터 부족"
        return res
    strong_bull_1d = t1d["close"] > t1d["ema20"] > t1d["ema50"]
    if strong_bull_1d:
        res["reject"] = "1D 완연한 강세 정배열 (종가>EMA20>EMA50) — 역추세 숏 제외"
        return res
    if t4.get("ema50") is None:
        res["reject"] = "4H EMA50 데이터 부족"
        return res
    ema_down_4h = t4["ema20"] < t4["ema50"] and t4["close"] < t4["ema50"]
    if not ema_down_4h:
        res["reject"] = "4H 하락 추세 미충족 (EMA20<EMA50·종가<EMA50 필요)"
        return res

    # 5) 1H 하락 구조 — 확정 종가 < EMA20 < EMA50
    if t1.get("ema50") is None:
        res["reject"] = "1H EMA50 데이터 부족"
        return res
    if not (t1["close"] < t1["ema20"] < t1["ema50"]):
        res["reject"] = "1H 하락 구조 미충족 (종가<EMA20<EMA50 필요)"
        return res

    # ---- 확정 종가 기준 숏 트리거 (1H·15m) ----
    volr_min = cfg["volr_min_A_short"] if track == "A" else cfg["volr_min_B_short"]
    flags = {}
    signals = []
    score = 0.0

    breakdown_1h = bool(
        t1["close"] < t1["lo20x"] and t1["volr"] >= volr_min
        and t1["close"] < t1["open"] and t1["close_pos"] <= 0.5
    )
    breakdown_15m = bool(
        t15 and t15["close"] < t15["lo20x"] and t15["volr"] >= volr_min
        and t15["close"] < t15["open"] and t15["close_pos"] <= 0.5
    )
    sustained_15m_short = bool(
        t1["close"] < t1["ema20"]
        and t1["volr"] >= (cfg["volr_sustain_1h_B_short"] if track == "B" else 0.6)
    )
    # EMA20 저항 맞고 재하락(눌림목 숏) — 롱 눌림목 지지의 대칭
    touched_ema_res = t1["high"] >= t1["ema20"] * 0.992
    held_below_ema = t1["close"] <= t1["ema20"]
    bearish_1h = t1["close"] < t1["open"] and t1["close_pos"] <= 0.45
    prior_ext_down = t1["recent_low_prev"] <= t1["ema20"] * 0.98
    rsi_ok_pb = t1["rsi"] is not None and cfg["rsi_min_1h_short"] <= t1["rsi"] <= 60.0
    pullback_1h_short = bool(
        touched_ema_res and held_below_ema and bearish_1h and prior_ext_down and rsi_ok_pb
        and t1["volr"] >= cfg["volr_min_pullback_short"] and ema_down_4h
    )

    # 트랙 B: 롱스퀴즈성 단발 급락(지속성 없는 15m 플러시) 탈락 — 대칭 필터
    if track == "B" and t15 and t15["chg1"] < -15.0 and t15["volr"] > 3.0 and t15["volr_prev"] < 0.8:
        res["reject"] = "15m 단발 급락(롱스퀴즈성) — 거래량 지속성 미확인"
        return res

    if track == "A":
        trigger = breakdown_1h or breakdown_15m or pullback_1h_short
    else:
        trigger = breakdown_1h or (breakdown_15m and sustained_15m_short) or pullback_1h_short

    if not trigger:
        res["reject"] = "숏 진입 트리거 미충족 (1H/15m 확정 종가 20Lx 이탈·EMA20 저항 재하락 대기)"
        return res

    # ---- 신호 문구 & 점수 ----
    if breakdown_1h:
        rsi_txt = f", RSI {r1:.1f}" if r1 is not None else ""
        signals.append(
            f"1H 확정봉 종가 ${fmt_price(t1['close'])} < 직전 20봉 저점(20Lx) ${fmt_price(t1['lo20x'])} 하향 이탈 "
            f"(거래량 {t1['volr']:.2f}배{rsi_txt})"
        )
        score += 26
    if breakdown_15m and (track == "A" or sustained_15m_short):
        signals.append(
            f"15m 확정봉 종가 ${fmt_price(t15['close'])} < 직전 20봉 저점(20Lx) ${fmt_price(t15['lo20x'])} 하향 이탈 "
            f"(거래량 {t15['volr']:.2f}배)" + ("" if track == "A" else " · 1H 거래량 지속")
        )
        score += 16
    if pullback_1h_short:
        signals.append(
            f"1H EMA20 저항(${fmt_price(t1['ema20'])}) 터치 후 재하락: 고가 ${fmt_price(t1['high'])} → "
            f"종가 ${fmt_price(t1['close'])} 음봉 마감"
            + (f" (RSI {r1:.1f})" if r1 is not None else "")
        )
        score += 20
    # 1H 하락 구조 (모든 숏 타점 공통 근거)
    signals.append(
        f"1H 하락 구조: 확정 종가 ${fmt_price(t1['close'])} < EMA20 ${fmt_price(t1['ema20'])} "
        f"< EMA50 ${fmt_price(t1['ema50'])}"
    )
    score += 5

    score += min(t1["volr"], 3.0) * 4.0 + min(t4["volr"], 3.0) * 3.0
    if t1d and t1d.get("ema50") is not None and t1d["ema20"] < t1d["ema50"] and t1d["close"] < t1d["ema50"]:
        score += 8
    if ticker in trending_syms:
        score += 6
    if track == "A":
        score += 5

    flags.update({
        "breakdown_1h": breakdown_1h, "breakdown_15m": breakdown_15m,
        "pullback_1h": pullback_1h_short,
    })
    res["flags"] = flags
    res["signals"] = signals
    res["score"] = score
    res["status"] = "alert"
    return res
def estimate_style(flags, tfs, direction="long"):
    t4 = tfs.get("4h")
    t1d = tfs.get("1d")
    if direction == "short":
        strong_1d_down = bool(
            t1d and t1d["ema50"] is not None and t1d["ema20"] < t1d["ema50"]
            and t1d["close"] < t1d["ema50"] and t4 and t4["rsi"] is not None and t4["rsi"] <= 42.0
        )
        if strong_1d_down:
            return "스윙(숏)", "약 3~7일"
        if flags.get("breakdown_1h") or flags.get("pullback_1h"):
            return "단기 스윙(숏)", "약 1~3일"
        return "단타(숏)", "약 2~10시간"
    strong_1d = bool(
        t1d and t1d["ema50"] is not None and t1d["ema20"] > t1d["ema50"]
        and t1d["close"] > t1d["ema50"] and t4 and t4["rsi"] is not None and t4["rsi"] >= 58.0
    )
    if flags.get("break_4h") or strong_1d:
        return "스윙", "약 3~7일"
    if flags.get("break_1h") or flags.get("pullback_1h") or flags.get("break_1d"):
        return "단기 스윙", "약 1~3일"
    return "단타", "약 2~10시간"


def build_risk_text(res, tfs):
    tips = []
    if res.get("tier") == "high_risk":
        tips.append("초기 단타·고위험 구간 — 소액·짧은 익절 원칙")
    t1 = tfs.get("1h")
    t4 = tfs.get("4h")
    t1d = tfs.get("1d")
    if res.get("direction") == "short":
        if t1d and t1d["ema50"] is not None and t1d["close"] < t1d["ema50"]:
            tips.append("1D EMA50 아래 하락 추세 — 과매도 반등·숏 스퀴즈 변동성 주의")
        if res["ctx"]["funding_daily_pct"] < -0.03:
            tips.append(f"음수 펀딩비 부담({res['ctx']['funding_daily_pct']:+.3f}%/일) — 숏 스퀴즈 주의")
        if t1 and t1["rsi"] is not None and t1["rsi"] < 35:
            tips.append(f"1H RSI {t1['rsi']:.0f} — 과매도권 근접, 바닥 추격 주의")
        if t4 and t4["rsi"] is not None and t4["rsi"] < 30:
            tips.append(f"4H RSI {t4['rsi']:.0f} 과매도권 근접")
        near20lx = None
        if t1 and t1["lo20x"]:
            near20lx = (1.0 - t1["lo20x"] / t1["close"]) * 100.0
        if near20lx is not None and 0 < near20lx < 1.5 and not res["flags"].get("breakdown_1h"):
            tips.append(f"1H 직전 저점 지지 ${fmt_price(t1['lo20x'])} 근접")
        if not tips:
            tips.append("손절 기준(직전 확정봉 고점·EMA20 회복) 사전 설정 필수")
        return " / ".join(tips)
    if t1d and t1d["ema50"] is not None and t1d["close"] < t1d["ema50"]:
        tips.append("1D EMA50 아래 — 반등 초기 변동성 주의")
    if res["ctx"]["funding_daily_pct"] > 0.05:
        tips.append(f"펀딩비 부담({res['ctx']['funding_daily_pct']:+.3f}%/일)")
    if t1 and t1["rsi"] is not None and t1["rsi"] > 68:
        tips.append(f"1H RSI {t1['rsi']:.0f} — 추격 주의")
    if t4 and t4["rsi"] is not None and t4["rsi"] > 70:
        tips.append(f"4H RSI {t4['rsi']:.0f} 과열권 근접")
    near20hx = None
    if t1 and t1["hi20x"]:
        near20hx = (t1["hi20x"] / t1["close"] - 1.0) * 100.0
    if near20hx is not None and 0 < near20hx < 1.5 and not res["flags"].get("break_1h"):
        tips.append(f"1H 직전 고점 저항 ${fmt_price(t1['hi20x'])} 근접")
    if not tips:
        tips.append("손절 기준(직전 확정봉 저점·EMA20 이탈) 사전 설정 필수")
    return " / ".join(tips)


def compute_oi_change(hist, oi_now, now_epoch):
    if not hist:
        return "OI 이력 없음(첫 수집)"
    ref = [h for h in hist if h.get("t") and h.get("oi") and h["t"] <= now_epoch - 600]
    if not ref:
        return "OI 이력 없음(첫 수집)"
    last = ref[-1]
    mins = int((now_epoch - last["t"]) / 60)
    chg = (oi_now / last["oi"] - 1.0) * 100.0 if last["oi"] else 0.0
    return f"직전 대비 {chg:+.2f}% ({mins}분 전)"


def build_market_summary(ctxs, market_stats, trending, btc_trend=None):
    parts = []
    btc = ctxs.get("BTC")
    if btc:
        parts.append(f"BTC ${fmt_price(btc['mark'])} ({btc['chg24']:+.2f}%)")
    if btc_trend:
        def _state_word(s):
            return "약세" if s["weak"] else ("강세" if s["strong"] else "중립")
        parts.append(f"BTC 추세 4H {_state_word(btc_trend['4h'])} · 1H {_state_word(btc_trend['1h'])}")
    if market_stats.get("btc_dominance") is not None:
        parts.append(f"BTC.D {market_stats['btc_dominance']:.1f}%")
    if market_stats.get("fng_class"):
        parts.append(f"공포탐욕 {market_stats['fng_class']} ({market_stats.get('fng_value')})")
    if trending:
        syms = [t["symbol"] for t in trending[:5] if t.get("symbol")]
        if syms:
            parts.append("CG 트렌딩: " + ", ".join(syms))
    return " · ".join(parts)


def tf_line(label, tf):
    if not tf:
        return f"• {label}: 데이터 부족"
    if tf.get("ema50") is not None:
        ema_state = "EMA20>EMA50 정배열" if tf["ema20"] > tf["ema50"] else "EMA20<EMA50 역배열"
    else:
        ema_state = "EMA50 데이터 부족"
    pos = "위" if tf["close"] >= tf["ema20"] else "아래"
    rsi_s = f"{tf['rsi']:.1f}" if tf.get("rsi") is not None else "-"
    bits = [
        f"종가 ${fmt_price(tf['close'])} (EMA20 {pos} · {ema_state})",
        f"RSI {rsi_s}",
        f"거래량 {tf['volr']:.2f}배",
    ]
    if tf.get("bb_up") is not None and tf.get("bb_lo") is not None:
        pctb = f" · %B {tf['bb_pctb'] * 100:.0f}%" if tf.get("bb_pctb") is not None else ""
        bits.append(f"볼린저 ${fmt_price(tf['bb_lo'])}~${fmt_price(tf['bb_up'])}{pctb}")
    if tf.get("adx") is not None:
        bits.append(f"ADX {tf['adx']:.1f}")
    if tf.get("macd_hist") is not None:
        bits.append(f"MACD hist {tf['macd_hist']:+.4g}")
    return f"• {label}: " + " · ".join(bits)


def format_htf_ema200_line(t1):
    """텔레그램·AI 프롬프트용 HTF EMA200 동조 한 줄. 1H ema200·종가가 없으면 None(하위 호환)."""
    if not t1:
        return None
    ema200 = t1.get("ema200")
    close = t1.get("close")
    if ema200 is None or close is None:
        return None
    above = close >= ema200
    rel = "위" if above else "아래"
    cmp = "≥" if above else "<"
    return f"HTF 동조 (1H EMA200 {rel}) — 종가 ${fmt_price(close)} {cmp} EMA200 ${fmt_price(ema200)}"


def compute_short_levels(alert, tfs):
    """숏 타점의 손절선(상단 저항/스윙 하이 위) · 1차/2차 익절선(하단 목표가) 계산.
    기준 진입가는 1H 확정 종가이며, 손절선은 1H EMA20 · 1H 확정봉 고가(스윙 하이) 위 0.3% 버퍼,
    익절선은 손절폭(R)의 1.0배 / 2.0배 아래로 계산한다."""
    t1 = tfs.get("1h") or {}
    t4 = tfs.get("4h") or {}
    t1d = tfs.get("1d") or {}
    entry = safe_float(t1.get("close"))
    if not entry or entry <= 0:
        entry = safe_float(alert.get("price"))
    if not entry or entry <= 0:
        return None

    # 상단 저항/스윙 하이: 1H EMA20 · 1H 확정봉 고가(근접 저항) → 없으면 1H 직전 20봉 고점(20Hx)
    primary = []
    if t1.get("ema20") and t1["ema20"] > entry:
        primary.append(("1H EMA20", t1["ema20"]))
    if t1.get("high") and t1["high"] > entry:
        primary.append(("1H 확정봉 고가", t1["high"]))
    if primary:
        stop_label, stop_ref = max(primary, key=lambda x: x[1])
    elif t1.get("hi20x") and t1["hi20x"] > entry:
        stop_label, stop_ref = "1H 직전 20봉 고점(20Hx)", t1["hi20x"]
    else:
        stop_label, stop_ref = "기준가 +2%", entry * 1.02
    stop = stop_ref * 1.003  # 저항/스윙 하이 위 0.3% 버퍼
    risk = stop - entry
    if risk <= 0:
        stop_label, stop_ref = "기준가 +2%", entry * 1.02
        stop = stop_ref
        risk = stop - entry

    tp1 = entry - risk * 1.0
    tp2 = entry - risk * 2.0
    if tp1 <= 0:
        tp1 = entry * 0.5
    if tp2 <= 0:
        tp2 = entry * 0.25

    supports = []
    for label, val in (
        ("1H 직전 20봉 저점(20Lx)", t1.get("lo20x")),
        ("1H 볼린저 하단", t1.get("bb_lo")),
        ("4H 직전 20봉 저점(20Lx)", t4.get("lo20x")),
        ("4H 볼린저 하단", t4.get("bb_lo")),
        ("1D 직전 20봉 저점(20Lx)", t1d.get("lo20x")),
    ):
        if val and 0 < val < entry:
            supports.append((label, val))
    supports.sort(key=lambda x: -x[1])  # 진입가에 가까운 순 (높은 가격 → 낮은 가격)

    return {
        "entry": entry,
        "stop": stop,
        "stop_ref": stop_ref,
        "stop_label": stop_label,
        "risk": risk,
        "risk_pct": risk / entry * 100.0,
        "tp1": tp1, "tp1_pct": (1.0 - tp1 / entry) * 100.0,
        "tp2": tp2, "tp2_pct": (1.0 - tp2 / entry) * 100.0,
        "supports": supports,
    }


# ============================================================
# 상관노출 지표 (BTC·ETH 1H 상관계수 · 실현 베타 · 동일 방향 노출도)
#   - Hyperliquid에서 이미 수집한 1H 확정 종가 캔들만 재사용 (추가 API 호출 없음 · BTC/ETH 캔들만 보장)
#   - 경고는 텔레그램 메시지 1줄만 추가 — 판정/필터/중복방지/알림 차단에는 쓰지 않는다
# ============================================================
CORR_WINDOW_BARS = 72     # 최근 최대 72개 1H 수익률로 상관계수·베타 계산
CORR_MIN_BARS = 24        # 공통 1H 수익률 24개 미만이면 계산하지 않음(None)
EXPOSURE_WINDOW_HOURS = 24
EXPOSURE_WARN_OVER = 3    # 같은 방향 3종목 초과(4종목 이상)일 때 경고


def _closes_by_close_ts(candles):
    """1H 확정 캔들 리스트 → {마감시각(T): 종가} 매핑 (두 종목의 같은 시각 봉끼리 맞추기 위함)."""
    out = {}
    for c in (candles or []):
        try:
            ts = c.get("T")
            cl = safe_float(c.get("c"))
            if ts is None or cl is None or cl <= 0:
                continue
            out[int(ts)] = cl
        except Exception:
            continue
    return out


def _simple_returns(closes):
    """단순 수익률 (c[i] / c[i-1] - 1)."""
    rets = []
    for i in range(1, len(closes)):
        prev = closes[i - 1]
        if not prev:
            continue
        rets.append(closes[i] / prev - 1.0)
    return rets


def aligned_1h_returns(coin_candles, bench_candles, max_bars=CORR_WINDOW_BARS):
    """두 1H 확정 캔들에서 마감시각(T)이 겹치는 최근 max_bars개 수익률(최대 max_bars+1개 종가) 쌍을 반환한다."""
    a = _closes_by_close_ts(coin_candles)
    b = _closes_by_close_ts(bench_candles)
    if not a or not b:
        return [], []
    common = sorted(set(a.keys()) & set(b.keys()))
    if len(common) < 2:
        return [], []
    common = common[-(max_bars + 1):]
    return _simple_returns([a[t] for t in common]), _simple_returns([b[t] for t in common])


def pearson_corr(xs, ys):
    """피어슨 상관계수 r. 표본 2개 미만이거나 어느 한쪽 분산이 0이면 None."""
    n = min(len(xs or []), len(ys or []))
    if n < 2:
        return None
    xs = xs[-n:]
    ys = ys[-n:]
    mx = sum(xs) / n
    my = sum(ys) / n
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    vx = sum((x - mx) ** 2 for x in xs)
    vy = sum((y - my) ** 2 for y in ys)
    if vx <= 0 or vy <= 0:
        return None
    r = cov / math.sqrt(vx * vy)
    return max(-1.0, min(1.0, r))


def realized_beta(xs, ys):
    """실현 베타 = cov(코인, BTC) / var(BTC). 표본 2개 미만이거나 BTC 분산이 0이면 None."""
    n = min(len(xs or []), len(ys or []))
    if n < 2:
        return None
    xs = xs[-n:]
    ys = ys[-n:]
    mx = sum(xs) / n
    my = sum(ys) / n
    var_y = sum((y - my) ** 2 for y in ys) / n
    if var_y <= 0:
        return None
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / n
    return cov / var_y


def compute_corr_beta(ticker, coin_1h_candles, btc_1h_candles, eth_1h_candles):
    """종목 1H 수익률 기준 BTC·ETH 상관계수(r)와 BTC 실현 베타를 계산한다.
    BTC 자기 자신은 r=1.0 · β=1.0, ETH 자기 자신은 r=1.0으로 고정한다.
    반환: {"btc_corr_1h", "eth_corr_1h", "btc_beta_1h"} (계산 불가 항목은 None)."""
    tk = str(ticker or "").upper()
    out = {"btc_corr_1h": None, "eth_corr_1h": None, "btc_beta_1h": None}
    if tk == "BTC":
        out["btc_corr_1h"] = 1.0
        out["btc_beta_1h"] = 1.0
    else:
        rx, rb = aligned_1h_returns(coin_1h_candles, btc_1h_candles)
        if len(rx) >= CORR_MIN_BARS:
            out["btc_corr_1h"] = pearson_corr(rx, rb)
            out["btc_beta_1h"] = realized_beta(rx, rb)
    if tk == "ETH":
        out["eth_corr_1h"] = 1.0
    else:
        rx, re_ = aligned_1h_returns(coin_1h_candles, eth_1h_candles)
        if len(rx) >= CORR_MIN_BARS:
            out["eth_corr_1h"] = pearson_corr(rx, re_)
    return out


def corr_strength_label(r):
    """상관계수 r → 한글 강도 라벨."""
    if r is None:
        return "데이터 부족"
    if r >= 0.7:
        return "강동조"
    if r >= 0.4:
        return "동조"
    if r <= -0.7:
        return "강역상관"
    if r <= -0.4:
        return "역상관"
    return "중립"


def format_corr_beta_line(btc_corr, eth_corr, beta, direction="long"):
    """텔레그램·AI 프롬프트용 상관노출 한 줄 표시.
    예) BTC r=0.82 (강동조) | ETH r=0.76 | β=1.35 (BTC -5% 시 약 -6.8%)
    롱은 BTC -5% 시 예상 하락률, 숏은 BTC +5% 시 예상 역행 상승률로 방향에 맞춰 표시한다."""
    if btc_corr is None:
        btc_txt = "BTC r=- (데이터 부족)"
    else:
        btc_txt = f"BTC r={btc_corr:.2f} ({corr_strength_label(btc_corr)})"
    eth_txt = "ETH r=-" if eth_corr is None else f"ETH r={eth_corr:.2f}"
    is_short = str(direction).lower() == "short"
    if beta is None:
        beta_txt = "β=- (데이터 부족)"
    elif beta <= 0:
        if is_short:
            beta_txt = f"β={beta:.2f} (BTC +5% 시 독립/역행 — 역행 위험 낮음)"
        else:
            beta_txt = f"β={beta:.2f} (BTC -5% 시 독립/역행 — 동반 하락 위험 낮음)"
    elif is_short:
        beta_txt = f"β={beta:.2f} (BTC +5% 시 약 +{5.0 * beta:.1f}%)"
    else:
        beta_txt = f"β={beta:.2f} (BTC -5% 시 약 -{5.0 * beta:.1f}%)"
    return f"{btc_txt} | {eth_txt} | {beta_txt}"


def exposure_warning_text(same_dir_24h):
    """같은 방향 최근 24시간 시그널 종목 수가 3종목을 초과하면 경고 1줄, 아니면 None."""
    try:
        n = int(same_dir_24h)
    except (TypeError, ValueError):
        return None
    if n > EXPOSURE_WARN_OVER:
        return f"⚠️ 동일 방향 노출 주의 (최근 24h {n}종)"
    return None


def count_same_direction_24h(state, direction, now_epoch, pending_tickers=None):
    """최근 24시간 내 같은 방향으로 발송된(또는 이번 배치에서 발송 예정인) 시그널 종목 수.
    중복 종목은 1종으로 세고, 기존 state.json의 last_notified_coins(키: LONG:티커 / SHORT:티커,
    레거시 티커 단독 키는 롱)를 읽기 전용으로 집계한다 — 신규 시그널 차단에는 쓰지 않는다."""
    want_short = str(direction).lower() == "short"
    horizon = safe_float(now_epoch, 0.0) - EXPOSURE_WINDOW_HOURS * 3600.0
    tickers = set()
    ln = (state or {}).get("last_notified_coins") or {}
    for key, rec in ln.items():
        rec = rec or {}
        key_s = str(key)
        d = rec.get("direction")
        if d is None:
            d = "short" if key_s.startswith("SHORT:") else "long"
        if (str(d).lower() == "short") != want_short:
            continue
        ep = safe_float(rec.get("epoch"))
        if ep is None and rec.get("notified_at"):
            try:
                ep = datetime.datetime.fromisoformat(str(rec["notified_at"])).timestamp()
            except Exception:
                ep = None
        if ep is None or ep < horizon:
            continue
        tk = rec.get("ticker") or (key_s.split(":", 1)[1] if ":" in key_s else key_s)
        if tk:
            tickers.add(str(tk).upper())
    for tk in (pending_tickers or []):
        if tk:
            tickers.add(str(tk).upper())
    return len(tickers)


# ============================================================
# 메시지 조립
# ============================================================
def build_alert_message(alert, market_summary, ai_text=None, ai_source=None, now_dt=None, same_dir_24h=None):
    now_dt = now_dt or datetime.datetime.now(KST)
    t = alert["ticker"]
    ctx = alert["ctx"]
    spot = alert["spot"]
    m = alert["metrics"]
    is_short = alert.get("direction") == "short"
    dir_head = "[🔴 숏 진입]" if is_short else "[🟢 롱 진입]"
    chart_icon = "📉" if is_short else "📈"
    track_title = "트랙 A · 메이저" if alert["track"] == "A" else "트랙 B · 알트·밈"

    lines = []
    lines.append(f"{dir_head} [{track_title}] 진입 타점 포착 — {t}")
    lines.append(f"🕒 {fmt_kst(now_dt)} KST 기준 · 확정 마감봉 판정")
    lines.append("")
    lines.append(f"구분: {alert['market_type']}")
    if is_short:
        liq_extra = f"선물 24h 거래대금 {fmt_usd(alert['vol24'])}"
        if spot:
            liq_extra += f" · 현물 유동성 {fmt_usd(spot['liquidity'])}"
        lines.append(f"유동성: {alert['liq_label']} ({liq_extra})")
    elif spot:
        lines.append(f"유동성: {alert['liq_label']} (현물 유동성 {fmt_usd(spot['liquidity'])})")
    else:
        lines.append(f"유동성: {alert['liq_label']} (선물 24h 거래대금 {fmt_usd(alert['vol24'])})")
    lines.append(f"현재가: ${fmt_price(alert['price'])} (24h {alert['chg24']:+.2f}%) · HL 24h 거래대금 {fmt_usd(alert['vol24'])}")
    lines.append(
        f"OI: {fmt_usd(ctx['oi_usd'])} ({alert.get('oi_chg_text', '-')}) · "
        f"펀딩비: {ctx['funding_daily_pct']:+.4f}%/일 (APR {ctx['funding_apr_pct']:+.1f}%)"
    )
    if alert.get("tier") == "high_risk":
        lines.append("⚠️ [초기 단타·고위험] 소액·짧은 익절 전용 구간")
    if any(k in alert for k in ("btc_corr_1h", "eth_corr_1h", "btc_beta_1h")):
        lines.append(
            "🔗 상관노출: " + format_corr_beta_line(
                alert.get("btc_corr_1h"), alert.get("eth_corr_1h"), alert.get("btc_beta_1h"),
                alert.get("direction", "long"),
            )
        )
    exp_warn = exposure_warning_text(same_dir_24h)
    if exp_warn:
        lines.append(exp_warn)
    lines.append("")
    lines.append(f"{chart_icon} 진입 타점 근거 (확정 종가 기준)")
    for s in alert["signals"]:
        lines.append(f"• {s}")
    if is_short:
        lv = compute_short_levels(alert, m)
        if lv:
            lines.append("")
            lines.append(f"🎯 숏 타점 계획 (기준 진입가 ${fmt_price(lv['entry'])} · 1H 확정 종가)")
            lines.append(
                f"• 손절선: ${fmt_price(lv['stop'])} (+{lv['risk_pct']:.2f}% · "
                f"{lv['stop_label']} ${fmt_price(lv['stop_ref'])} 위 0.3%)"
            )
            lines.append(f"• 1차 익절: ${fmt_price(lv['tp1'])} (-{lv['tp1_pct']:.2f}% · 손절폭 1.0배)")
            lines.append(f"• 2차 익절: ${fmt_price(lv['tp2'])} (-{lv['tp2_pct']:.2f}% · 손절폭 2.0배)")
            if lv["supports"]:
                sup_txt = " / ".join(f"{lbl} ${fmt_price(val)}" for lbl, val in lv["supports"][:3])
                lines.append(f"• 하단 지지 참고: {sup_txt}")
    lines.append("")
    lines.append("🧭 멀티 타임프레임")
    for key in TF_KEYS:
        lines.append(tf_line(TF_LABEL[key], m.get(key)))
    htf_ema_line = format_htf_ema200_line(m.get("1h"))
    if htf_ema_line:
        lines.append("• " + htf_ema_line)
    if is_short:
        lx_bits = []
        for key in TF_KEYS:
            tf = m.get(key)
            if tf:
                lx_bits.append(f"{TF_LABEL[key]} ${fmt_price(tf['lo20x'])}")
        if lx_bits:
            lines.append("• 직전 20봉 저점(20Lx): " + " / ".join(lx_bits))
    else:
        hx_bits = []
        for key in TF_KEYS:
            tf = m.get(key)
            if tf:
                hx_bits.append(f"{TF_LABEL[key]} ${fmt_price(tf['hi20x'])}")
        if hx_bits:
            lines.append("• 직전 20봉 고점(20Hx): " + " / ".join(hx_bits))
    lines.append("")
    lines.append("📰 관련 뉴스")
    matched = alert.get("news") or []
    if matched:
        for n in matched[:3]:
            lines.append(f"• {n['title']} ({n['source']}) {n['link']}")
    else:
        lines.append("• 일치하는 최신 기사 없음")
    if alert.get("trending_rank"):
        lines.append(f"🔥 CoinGecko 트렌딩 {alert['trending_rank']}위 종목")
    if market_summary:
        lines.append("")
        lines.append(f"📊 시장: {market_summary}")
    if ai_text:
        lines.append("")
        lines.append(f"🤖 AI 브리핑 ({ai_source})")
        lines.append(ai_text)
    lines.append("")
    lines.append(f"⏱ 추천 스타일: {alert['style']} · 예상 보유 기간: {alert['horizon']} (지표 기반 추정치)")
    lines.append(f"⚠️ 리스크: {alert['risk_text']}")
    lines.append("")
    lines.append("※ 자동 스캔 정보이며 투자 권유가 아닙니다. 레버리지 배수는 추천하지 않습니다.")
    return "\n".join(lines)


# ============================================================
# AI 브리핑 (선택 · 키 없으면 호출 안 함 = 0원 모드)
# ============================================================
def build_ai_prompt(alert):
    m = alert["metrics"]
    ctx = alert["ctx"]
    is_short = alert.get("direction") == "short"
    dir_txt = "🔴 숏 진입" if is_short else "🟢 롱 진입"
    lines = []
    lines.append(
        f"종목: {alert['ticker']} ({'트랙 A 메이저' if alert['track'] == 'A' else '트랙 B 알트·밈'} · {dir_txt})"
    )
    lines.append(f"구분: {alert['market_type']} · 방향: {'숏(하락)' if is_short else '롱(상승)'}")
    lines.append(f"유동성: {alert['liq_label']}")
    lines.append(
        f"현재가 ${fmt_price(alert['price'])}, 24h {alert['chg24']:+.2f}%, "
        f"HL 24h 거래대금 {fmt_usd(alert['vol24'])}, OI {fmt_usd(ctx['oi_usd'])} ({alert.get('oi_chg_text', '-')}), "
        f"펀딩비 {ctx['funding_daily_pct']:+.4f}%/일"
    )
    lines.append("확정 마감봉 지표:")
    for key in TF_KEYS:
        tf = m.get(key)
        if not tf:
            continue
        if tf.get("ema50") is None:
            ema = "EMA50 데이터 부족"
        else:
            ema = "EMA20>EMA50" if tf["ema20"] > tf["ema50"] else "EMA20<EMA50"
        e50 = f"${fmt_price(tf['ema50'])}" if tf.get("ema50") is not None else "n/a"
        rsi_s = f"{tf['rsi']:.1f}" if tf.get("rsi") is not None else "-"
        bb_s = f"${fmt_price(tf['bb_lo'])}~${fmt_price(tf['bb_up'])}" if tf.get("bb_up") is not None else "n/a"
        lines.append(
            f"- {TF_LABEL[key]}: 종가 ${fmt_price(tf['close'])}, EMA20 ${fmt_price(tf['ema20'])} / EMA50 {e50} ({ema}), "
            f"RSI {rsi_s}, 거래량 {tf['volr']:.2f}배, 20Hx ${fmt_price(tf['hi20x'])}, 20Lx ${fmt_price(tf['lo20x'])}, 볼린저 {bb_s}"
        )
    htf_ema_line = format_htf_ema200_line(m.get("1h"))
    if htf_ema_line:
        lines.append(htf_ema_line)
    if any(k in alert for k in ("btc_corr_1h", "eth_corr_1h", "btc_beta_1h")):
        lines.append(
            "상관노출: " + format_corr_beta_line(
                alert.get("btc_corr_1h"), alert.get("eth_corr_1h"), alert.get("btc_beta_1h"),
                alert.get("direction", "long"),
            )
        )
    lines.append("포착 신호: " + " | ".join(alert["signals"]))
    if is_short:
        lv = compute_short_levels(alert, m)
        if lv:
            lines.append(
                f"숏 타점 계획(참고 수치): 손절 ${fmt_price(lv['stop'])} (+{lv['risk_pct']:.2f}%, "
                f"{lv['stop_label']} ${fmt_price(lv['stop_ref'])} 위), "
                f"1차 익절 ${fmt_price(lv['tp1'])} (-{lv['tp1_pct']:.2f}%), "
                f"2차 익절 ${fmt_price(lv['tp2'])} (-{lv['tp2_pct']:.2f}%)"
            )
    lines.append("관련 뉴스:")
    if alert.get("news"):
        for n in alert["news"][:3]:
            lines.append(f"- {n['title']} ({n['source']})")
    else:
        lines.append("- 없음")
    if is_short:
        lines.append(
            "요청: 위 지표만 근거로 ① 이 숏(하락) 타점이 왜 유효한지 기술적 해석 ② 예상 보유 기간(추정) "
            "③ 주요 리스크(과매도 반등·숏 스퀴즈 포함)를 각 1~2문장, 총 5줄 이내 한국어로 작성하세요. "
            "레버리지 배수·진입 금액·진입 수량은 추천하지 마세요. "
            "표시된 손절·익절 수치는 참고용이며 단정적 목표가로 표현하지 마세요."
        )
    else:
        lines.append(
            "요청: 위 지표만 근거로 ① 이 타점이 왜 유효한지 기술적 해석 ② 예상 보유 기간(추정) ③ 주요 리스크를 "
            "각 1~2문장, 총 5줄 이내 한국어로 작성하세요. 레버리지 배수·진입 금액·매수 수량은 추천하지 마세요."
        )
    return "\n".join(lines)


def sanitize_ai_text(text):
    if not text:
        return text
    text = LEVERAGE_RECO_RE.sub("[레버리지 배수 추천 생략]", text)
    return text.strip()


def generate_ai_briefing(alert, cfg):
    """GEMINI_API_KEY 또는 OPENAI_API_KEY가 있을 때만 호출. 실패 시 None 반환(기본 포맷으로 대체)."""
    gem = cfg.get("GEMINI_API_KEY") or ""
    oai = cfg.get("OPENAI_API_KEY") or ""
    if not gem and not oai:
        return None, None
    prompt = build_ai_prompt(alert)
    try:
        if gem:
            model = cfg.get("GEMINI_MODEL") or "gemini-2.5-flash"
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            payload = {
                "system_instruction": {"parts": [{"text": AI_SYSTEM_PROMPT}]},
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.4, "maxOutputTokens": 500},
            }
            r = requests.post(url, params={"key": gem}, json=payload, timeout=35)
            r.raise_for_status()
            j = r.json()
            cands = j.get("candidates") or []
            parts = (((cands[0].get("content") or {}).get("parts")) if cands else []) or []
            text = "".join(p.get("text", "") for p in parts).strip()
            if text:
                return sanitize_ai_text(text), f"Gemini · {model}"
        if oai:
            model = cfg.get("OPENAI_MODEL") or "gpt-4o-mini"
            payload = {
                "model": model,
                "messages": [
                    {"role": "system", "content": AI_SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0.4,
                "max_tokens": 500,
            }
            r = requests.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {oai}", "Content-Type": "application/json"},
                json=payload,
                timeout=35,
            )
            r.raise_for_status()
            j = r.json()
            text = (((j.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
            if text:
                return sanitize_ai_text(text), f"OpenAI · {model}"
    except Exception as e:
        log(f"AI 브리핑 생성 실패 → 0원 기본 정량 포맷으로 대체: {e}")
    return None, None


# ============================================================
# 텔레그램
# ============================================================
def tg_api(token, method, payload=None, params=None, timeout=20):
    url = f"https://api.telegram.org/bot{token}/{method}"
    r = requests.post(url, json=payload, params=params, timeout=timeout)
    try:
        return r.json()
    except Exception:
        return {"ok": False, "description": (r.text or "")[:300]}


def discover_chat_id(token):
    """getUpdates에서 /start를 보낸 최신 채팅방 ID를 찾는다(없으면 최신 메시지의 채팅방)."""
    try:
        j = tg_api(token, "getUpdates", params={"timeout": 0, "limit": 100}, timeout=15)
    except Exception as e:
        return None, str(e)
    if not j.get("ok"):
        return None, j.get("description") or "getUpdates 실패"
    updates = j.get("result") or []
    fallback = None
    for upd in reversed(updates):
        msg = upd.get("message") or upd.get("edited_message") or upd.get("channel_post")
        chat = None
        text = ""
        if isinstance(msg, dict):
            chat = msg.get("chat")
            text = (msg.get("text") or "").strip()
        elif isinstance(upd.get("my_chat_member"), dict):
            chat = upd["my_chat_member"].get("chat")
        if isinstance(chat, dict) and chat.get("id") is not None:
            if text.startswith("/start"):
                return str(chat["id"]), None
            if fallback is None:
                fallback = str(chat["id"])
    return fallback, None


TEST_PING_ID = "2026-12-20-test-1"
TEST_PING_MESSAGE = (
    "✅ [테스트] 코인 급상승 스캐너 텔레그램 알림이 정상 연결되었습니다!\n"
    "이제 24시간 내내 30분마다 진입 타점이 포착되면 이 채팅방으로 바로 알려드립니다."
)


def maybe_send_test_ping(cfg, state):
    """1회성 텔레그램 연결 테스트 알림 (TEST_PING_ID로 중복 방지)."""
    if state.get("last_test_ping_id") == TEST_PING_ID:
        log("[테스트 알림] 이미 전송된 테스트 핑 — 건너뜀")
        return
    token = cfg.get("TELEGRAM_BOT_TOKEN") or ""
    chat_env = cfg.get("TELEGRAM_CHAT_ID") or ""
    chat_saved = state.get("telegram_chat_id")
    if not token:
        log("[테스트 알림] TELEGRAM_BOT_TOKEN 없음 — 테스트 알림 생략")
        return
    if not chat_env and not chat_saved:
        log("[테스트 알림] TELEGRAM_CHAT_ID 없음 — 테스트 알림 생략")
        return
    log(
        "[테스트 알림] TELEGRAM_CHAT_ID 환경변수 "
        + (f"감지됨(끝 4자리 {chat_env[-4:]})" if chat_env else "비어 있음")
        + (" · state 저장 chat_id 있음" if chat_saved else "")
        + " — 테스트 메시지 전송 시도"
    )
    ok, err = send_telegram(TEST_PING_MESSAGE, cfg, state)
    if ok:
        state["last_test_ping_id"] = TEST_PING_ID
        if chat_env:
            state["telegram_chat_id"] = chat_env
        save_state(state, STATE_PATH)
        log(f"[테스트 알림 전송 완료] id={TEST_PING_ID}")
    else:
        log(f"[테스트 알림 전송 실패] {err}")


def split_message(text, limit=3900):
    if len(text) <= limit:
        return [text]
    chunks = []
    cur = ""
    for line in text.split("\n"):
        if len(cur) + len(line) + 1 > limit and cur:
            chunks.append(cur)
            cur = line
        else:
            cur = (cur + "\n" + line) if cur else line
    if cur:
        chunks.append(cur)
    return chunks


def send_telegram(message, cfg, state):
    token = cfg.get("TELEGRAM_BOT_TOKEN") or ""
    if not token:
        return False, "TELEGRAM_BOT_TOKEN 미설정 (.env 또는 GitHub Secrets 확인)"
    chat_id = cfg.get("TELEGRAM_CHAT_ID") or ""
    if not chat_id and state.get("telegram_chat_id"):
        chat_id = str(state["telegram_chat_id"])
    if not chat_id:
        cid, err = discover_chat_id(token)
        if cid:
            chat_id = cid
            state["telegram_chat_id"] = cid
            log(f"텔레그램 /start 채팅방 자동 감지 → chat_id={cid}")
        else:
            hint = "텔레그램에서 봇에게 /start 를 보낸 뒤 다시 실행하세요"
            return False, f"TELEGRAM_CHAT_ID 없음 — {hint}" + (f" ({err})" if err else "")
    for ch in split_message(message):
        try:
            j = tg_api(
                token, "sendMessage",
                payload={"chat_id": chat_id, "text": ch, "disable_web_page_preview": True},
                timeout=25,
            )
        except Exception as e:
            return False, str(e)
        if not j.get("ok"):
            return False, j.get("description") or str(j)
        time.sleep(0.3)
    return True, None


# ============================================================
# 스캔 실행
# ============================================================
def compact_debug_line(res):
    tfs = res.get("metrics") or {}
    t1 = tfs.get("1h")
    t4 = tfs.get("4h")
    t15 = tfs.get("15m")
    is_short = res.get("direction") == "short"
    bits = [
        f"{res['ticker']:<8}",
        f"[{'숏' if is_short else '롱'}·{res['track']}]",
        f"${fmt_price(res['price'])}",
        f"24h {res['chg24']:+.1f}%",
        f"vol {fmt_usd(res['vol24'])}",
        f"tier={res.get('tier')}",
    ]
    if t1 and t1.get("rsi") is not None:
        bits.append(
            f"1H C={fmt_price(t1['close'])} 20Hx={fmt_price(t1['hi20x'])} 20Lx={fmt_price(t1['lo20x'])} "
            f"vR={t1['volr']:.2f} RSI={t1['rsi']:.0f}"
        )
    if t4 and t4.get("rsi") is not None:
        ema = "정" if (t4.get("ema50") is not None and t4["ema20"] > t4["ema50"]) else "역"
        bits.append(f"4H {ema} vR={t4['volr']:.2f} RSI={t4['rsi']:.0f}")
    if t15 and t15.get("rsi") is not None:
        bits.append(f"15m vR={t15['volr']:.2f} RSI={t15['rsi']:.0f}")
    if res["status"] == "alert":
        bits.append("→ ✅ " + " / ".join(s[:38] for s in res["signals"]))
    else:
        bits.append("→ ✖ " + (res.get("reject") or ""))
    return " | ".join(bits)


def run_scan(dry_run=False, verbose=False, cfg=None):
    cfg = cfg or get_config()
    now_dt = datetime.datetime.now(KST)
    now_epoch = time.time()
    now_ms = int(now_epoch * 1000)

    log("=" * 70)
    log(f"스캔 시작 — {fmt_kst(now_dt)} KST" + (" [DRY-RUN: 전송/저장 없음]" if dry_run else ""))

    state = load_state(STATE_PATH)

    # 0) 1회성 텔레그램 테스트 알림 (TEST_PING_ID당 1회)
    if not dry_run:
        maybe_send_test_ping(cfg, state)

    # 1) Hyperliquid 메타/컨텍스트
    try:
        ctxs = fetch_hl_meta()
    except Exception as e:
        log(f"[치명 오류] Hyperliquid metaAndAssetCtxs 실패: {e}")
        return False
    log(f"Hyperliquid Perps {len(ctxs)}종 조회 완료")

    # 2) fomo 교차 필터 & 시장 통계
    fomo_by_symbol = {}
    try:
        fomo_by_symbol = fetch_fomo_prices()
        token_cnt = sum(len(v) for v in fomo_by_symbol.values())
        log(f"fomo.family 공개 prices 조회 완료: {len(fomo_by_symbol)}개 심볼 / {token_cnt}개 토큰")
    except Exception as e:
        log(f"fomo.family prices 조회 실패(교차 필터 없이 계속): {e}")
    market_stats = fetch_fomo_market_stats()

    # 3) 트렌딩 & 뉴스 (실패해도 스캔은 계속)
    trending = fetch_cg_trending()
    news_items, news_status = fetch_news()
    log(f"CoinGecko 트렌딩 {len(trending)}종 · 뉴스 {len(news_items)}건 (피드별: {news_status})")

    # 4) 후보 선정 (롱·숏 분리 — 숏은 Hyperliquid Perps만 대상)
    long_candidates, trending_syms = select_candidates(
        ctxs, trending, fomo_by_symbol, cfg["max_scan_coins"], cfg["major_symbols"]
    )
    short_candidates, _ = select_short_candidates(
        ctxs, trending, fomo_by_symbol, cfg["max_scan_coins"], cfg["major_symbols"]
    )
    # A/B 그림자(#3 이전 $1M 유동성 하한): 실전 $3M 컷에서 빠진 $1M~$3M 종목만 별도로 추린다
    # (로그 비교용 · 실전 후보/알림/state 집계에는 넣지 않음)
    shadow_old_long_pool, _ = select_candidates(
        ctxs, trending, fomo_by_symbol, cfg["max_scan_coins"], cfg["major_symbols"],
        min_vol_usd=SHADOW_OLD_VOL_MIN_USD,
    )
    shadow_old_short_pool, _ = select_short_candidates(
        ctxs, trending, fomo_by_symbol, cfg["max_scan_coins"], cfg["major_symbols"],
        min_vol_usd=SHADOW_OLD_VOL_MIN_USD,
    )
    shadow_extra_long = [
        s for s in shadow_old_long_pool
        if s not in long_candidates and SHADOW_OLD_VOL_MIN_USD <= ctxs[s]["vol24"] < PERP_VOL_MIN_USD
    ]
    shadow_extra_short = [
        s for s in shadow_old_short_pool
        if s not in short_candidates and SHADOW_OLD_VOL_MIN_USD <= ctxs[s]["vol24"] < PERP_VOL_MIN_USD
    ]
    log(f"롱 후보 {len(long_candidates)}종 선정: {', '.join(long_candidates[:15])}{' ...' if len(long_candidates) > 15 else ''}")
    log(f"숏 후보 {len(short_candidates)}종 선정: {', '.join(short_candidates[:15])}{' ...' if len(short_candidates) > 15 else ''}")
    log(f"A/B 그림자 유동성($1M~$3M) 추가 후보: 롱 {len(shadow_extra_long)}종 · 숏 {len(shadow_extra_short)}종 (로그 전용)")
    thin_cut = sum(
        1 for c in ctxs.values()
        if not c.get("delisted") and c["mark"] > 0 and c["vol24"] < PERP_VOL_MIN_USD
    )
    log(f"저유동성 컷: 선물 24h 거래대금 ${PERP_VOL_MIN_USD:,} 미만 {thin_cut}종 제외")

    # 5) 캔들 수집 (롱·숏 후보 합집합 — 중복 종목은 1회만) + 대장 BTC 추세 판정용 BTC 보장
    all_candidates = list(dict.fromkeys(long_candidates + short_candidates))
    shadow_extra = list(dict.fromkeys(shadow_extra_long + shadow_extra_short))
    fetch_tickers = list(dict.fromkeys(all_candidates + shadow_extra))
    # 대장 BTC 추세 판정 + 상관노출 지표(BTC·ETH 1H 수익률)용 벤치마크 캔들 보장
    for bench in ("BTC", "ETH"):
        if bench in ctxs and bench not in fetch_tickers:
            fetch_tickers.append(bench)
    t0 = time.time()
    candles = fetch_all_candles(fetch_tickers, now_ms)
    log(f"확정 마감 캔들 수집 완료 ({len(fetch_tickers)}종 · {time.time() - t0:.1f}s)")

    # 6) 평가 (롱 → 숏) — 먼저 대장 BTC 추세를 판정해 알트 역추세 진입을 차단한다
    alerts = []
    rejects = []
    reject_counter = Counter()
    trending_rank = {t["symbol"]: i + 1 for i, t in enumerate(trending) if t.get("symbol")}
    tfs_cache = {}

    def _tfs_for(tk):
        if tk not in tfs_cache:
            tfs_cache[tk] = {tf_key: analyze_tf(candles[tk].get(tf_key) or []) for tf_key in TF_KEYS}
        return tfs_cache[tk]

    btc_trend = evaluate_btc_trend(_tfs_for("BTC")) if "BTC" in candles else None
    log(f"[대장 BTC 추세 필터] {btc_trend_summary(btc_trend)}")
    # 상관노출 지표용 벤치마크 1H 확정 캔들 (이미 수집된 캔들 재사용 — 추가 호출 없음)
    btc_1h_candles = (candles.get("BTC") or {}).get("1h") or []
    eth_1h_candles = (candles.get("ETH") or {}).get("1h") or []

    def _evaluate(ticker, direction):
        track = "A" if ticker in cfg["major_symbols"] else "B"
        tfs = _tfs_for(ticker)
        spot = fomo_spot_info(ticker, fomo_by_symbol)
        res = evaluate_candidate(
            ticker, track, ctxs[ticker], tfs, spot, trending_syms, cfg,
            direction=direction, btc_trend=btc_trend,
        )
        res["oi_chg_text"] = compute_oi_change(state.get("oi_history", {}).get(ticker) or [], ctxs[ticker]["oi_usd"], now_epoch)
        if res["status"] == "alert":
            # 상관노출: BTC·ETH 1H 수익률 피어슨 r · BTC 실현 베타 (1H 확정 캔들 재사용)
            try:
                res.update(compute_corr_beta(
                    ticker, (candles.get(ticker) or {}).get("1h") or [],
                    btc_1h_candles, eth_1h_candles,
                ))
            except Exception as e:
                res.update({"btc_corr_1h": None, "eth_corr_1h": None, "btc_beta_1h": None})
                log(f"[상관노출] {ticker} 계산 실패(계속 진행): {e}")
            extra_names = []
            if spot and spot.get("name"):
                extra_names.append(spot["name"])
            for tr in trending:
                if tr.get("symbol") == ticker and tr.get("name"):
                    extra_names.append(tr["name"])
            res["news"] = match_news(ticker, news_items, extra_names)
            res["trending_rank"] = trending_rank.get(ticker)
            res["style"], res["horizon"] = estimate_style(res["flags"], tfs, res.get("direction", direction))
            res["risk_text"] = build_risk_text(res, tfs)
            alerts.append(res)
        else:
            reason = res.get("reject") or "기타"
            if direction == "short":
                reason = "[숏] " + reason
            reject_counter[reason] += 1
            rejects.append(res)
        if verbose or dry_run:
            print("   " + compact_debug_line(res), flush=True)
        return res

    shadow_old_hits = []

    def _shadow_check(ticker, direction, live_res=None):
        """#3·#5 이전 기준 그림자 재판정 — 통과 시 [SHADOW_OLD] JSON 한 줄만 stdout에 남긴다."""
        track = live_res.get("track") if live_res else ("A" if ticker in cfg["major_symbols"] else "B")
        payload = evaluate_shadow_old(
            ticker, track, ctxs[ticker], _tfs_for(ticker),
            fomo_spot_info(ticker, fomo_by_symbol), trending_syms, cfg,
            direction=direction, btc_trend=btc_trend, live_res=live_res,
        )
        if payload:
            shadow_old_hits.append(payload)
            print("[SHADOW_OLD] " + json.dumps(payload, ensure_ascii=False), flush=True)
        return payload

    for ticker in long_candidates:
        _shadow_check(ticker, "long", _evaluate(ticker, "long"))
    for ticker in short_candidates:
        _shadow_check(ticker, "short", _evaluate(ticker, "short"))
    # $1M~$3M 구간(#3 이전 유동성 하한) — 실전 판정/알림에 넣지 않고 그림자 로그만 비교
    for ticker in shadow_extra_long:
        _shadow_check(ticker, "long")
    for ticker in shadow_extra_short:
        _shadow_check(ticker, "short")

    bars_cut = sum(
        1 for r in rejects
        if (r.get("reject") or "").startswith("신규 상장·캔들 부족")
    )
    # HTF EMA200 동조 필터 제외 건수 (롱: 1H EMA200 아래 · 숏: 1H EMA200 위 역추세)
    ema200_cut = sum(
        1 for r in rejects
        if "1H EMA200" in (r.get("reject") or "") and "역추세" in (r.get("reject") or "")
    )
    ema200_cut_long = sum(
        1 for r in rejects
        if (r.get("reject") or "") == "1H EMA200 아래 역추세"
    )
    ema200_cut_short = sum(
        1 for r in rejects
        if (r.get("reject") or "") == "1H EMA200 위 역추세"
    )

    alerts.sort(key=lambda a: -a["score"])
    long_alerts = [a for a in alerts if a.get("direction") != "short"]
    short_alerts = [a for a in alerts if a.get("direction") == "short"]
    market_summary = build_market_summary(ctxs, market_stats, trending, btc_trend=btc_trend)
    for a in alerts:
        log(
            f"[상관노출] {a['tag']} {a['ticker']}: "
            + format_corr_beta_line(
                a.get("btc_corr_1h"), a.get("eth_corr_1h"), a.get("btc_beta_1h"),
                a.get("direction", "long"),
            )
        )

    # 7) 2시간 중복 방지 (LONG:SYMBOL / SHORT:SYMBOL — 롱·숏 상호 간섭 없음)
    cooldown_sec = cfg["notify_cooldown_minutes"] * 60
    to_notify = []
    for a in alerts:
        last = get_last_notified(state.get("last_notified_coins") or {}, a.get("direction", "long"), a["ticker"])
        skip_reason = None
        if last:
            last_epoch = safe_float(last.get("epoch"))
            if last_epoch is None and last.get("notified_at"):
                try:
                    last_epoch = datetime.datetime.fromisoformat(last["notified_at"]).timestamp()
                except Exception:
                    last_epoch = None
            if last_epoch and (now_epoch - last_epoch) < cooldown_sec:
                skip_reason = (
                    f"최근 알림 {int((now_epoch - last_epoch) / 60)}분 전 — "
                    f"{cfg['notify_cooldown_minutes']}분 중복 방지로 생략"
                )
        if skip_reason:
            a["skipped"] = skip_reason
            log(f"[중복 생략] {a['tag']} {a['ticker']}: {skip_reason}")
        else:
            to_notify.append(a)

    # 7-1) 동일 방향 노출도 (최근 24h 같은 방향 시그널 종목 수 · 경고 전용 — 신규 시그널 차단 없음)
    pending_long = [a["ticker"] for a in to_notify if a.get("direction", "long") != "short"]
    pending_short = [a["ticker"] for a in to_notify if a.get("direction") == "short"]
    exposure_long_24h = count_same_direction_24h(state, "long", now_epoch, pending_long)
    exposure_short_24h = count_same_direction_24h(state, "short", now_epoch, pending_short)
    log(
        f"[동일 방향 노출] 최근 24h 롱 {exposure_long_24h}종 / 숏 {exposure_short_24h}종 "
        f"(같은 방향 {EXPOSURE_WARN_OVER}종 초과 시 텔레그램 경고 1줄)"
    )

    # 8) 메시지 조립 + 전송
    notified_records = {}
    for a in to_notify:
        ai_text, ai_source = (None, None)
        if cfg["GEMINI_API_KEY"] or cfg["OPENAI_API_KEY"]:
            ai_text, ai_source = generate_ai_briefing(a, cfg)
        same_dir_24h = exposure_short_24h if a.get("direction") == "short" else exposure_long_24h
        msg = build_alert_message(
            a, market_summary, ai_text=ai_text, ai_source=ai_source, now_dt=now_dt,
            same_dir_24h=same_dir_24h,
        )
        record = {
            "ticker": a["ticker"],
            "direction": a.get("direction", "long"),
            "market_type": a["market_type_short"],
            "notified_at": now_dt.isoformat(timespec="seconds"),
            "epoch": now_epoch,
            "price": a["price"],
        }
        if dry_run:
            print("\n" + "-" * 70)
            print(f"[DRY-RUN] 아래 알림 메시지를 전송했을 것입니다 → {a['tag']} {a['ticker']} ({a['market_type_short']})")
            print("-" * 70)
            print(msg)
            print("-" * 70 + "\n")
            notified_records[a["notify_key"]] = record
        else:
            ok, err = send_telegram(msg, cfg, state)
            if ok:
                notified_records[a["notify_key"]] = record
                log(f"[텔레그램 전송 완료] {a['tag']} {a['ticker']} ({a['market_type_short']})")
            else:
                log(f"[텔레그램 전송 실패] {a['tag']} {a['ticker']}: {err}")
                print("\n" + "-" * 70)
                print(f"[전송 실패 — 콘솔 출력] {a['tag']} {a['ticker']}")
                print("-" * 70)
                print(msg)
                print("-" * 70 + "\n")

    # 9) 상태 갱신
    oi_hist = state.setdefault("oi_history", {})
    for ticker in all_candidates:
        arr = oi_hist.get(ticker) or []
        arr.append({"t": round(now_epoch, 1), "oi": ctxs[ticker]["oi_usd"]})
        arr = [x for x in arr if now_epoch - float(x.get("t", 0)) <= 26 * 3600]
        if len(arr) > 120:
            arr = arr[-120:]
        oi_hist[ticker] = arr

    ln = state.setdefault("last_notified_coins", {})
    for k in list(ln.keys()):
        ep = safe_float(ln[k].get("epoch"))
        if ep and (now_epoch - ep) > 48 * 3600:
            del ln[k]
    ln.update(notified_records)

    state["last_scan_at"] = now_dt.isoformat(timespec="seconds")
    state["last_scan_summary"] = {
        "scanned": len(all_candidates),
        "evaluated": len(all_candidates),
        "long_candidates": len(long_candidates),
        "short_candidates": len(short_candidates),
        "alerts": len(alerts),
        "long_alerts": len(long_alerts),
        "short_alerts": len(short_alerts),
        "notified": len(notified_records),
        "bars_cut": bars_cut,
        "ema200_cut": ema200_cut,
        "ema200_cut_long": ema200_cut_long,
        "ema200_cut_short": ema200_cut_short,
        "btc_trend": (btc_trend or {}).get("label"),
        "exposure_long_24h": exposure_long_24h,
        "exposure_short_24h": exposure_short_24h,
    }
    if dry_run:
        log("[DRY-RUN] state.json 저장 생략")
    else:
        save_state(state, STATE_PATH)

    # 10) 요약 로그
    log(
        f"스캔 완료 — BTC 추세 {(btc_trend or {}).get('label', '데이터 부족')} · 롱 후보 {len(long_candidates)}종 · 숏 후보 {len(short_candidates)}종 · "
        f"진입 타점 롱 {len(long_alerts)}종 / 숏 {len(short_alerts)}종 · "
        f"알림 {'예정 ' if dry_run else ''}{len(notified_records)}종 · 1H EMA200 역추세 제외 {ema200_cut}건"
    )
    if bars_cut:
        log(f"캔들 {cfg.get('min_bars_ema', 100)}봉 미만 EMA 판정 제외: {bars_cut}건 (1H·4H 확정 마감봉 부족)")
    log(
        f"1H EMA200 동조 필터 제외: {ema200_cut}건 "
        f"(롱 EMA200 아래 {ema200_cut_long}건 / 숏 EMA200 위 {ema200_cut_short}건)"
    )
    if reject_counter:
        top = reject_counter.most_common(6)
        log("제외 사유 상위: " + " | ".join(f"{k} {v}종" for k, v in top))
    log(f"A/B 그림자(#3·#5 이전 기준) 통과 {len(shadow_old_hits)}종 — 로그 전용(텔레그램 알림 없음)")
    for a in alerts:
        if a.get("skipped"):
            log(f"  - {a['tag']} {a['ticker']}: 진입 타점 포착이지만 {a['skipped']}")
        else:
            log(f"  - {a['tag']} {a['ticker']} ({a['market_type_short']} · 트랙 {a['track']} · score {a['score']:.1f}): {a['signals'][0]}")
    return True


# ============================================================
# CLI
# ============================================================
def parse_args(argv=None):
    p = argparse.ArgumentParser(
        description="Hyperliquid + fomo.family 코인 급상승 스캔 → 텔레그램 자동 알림 봇"
    )
    p.add_argument("--once", action="store_true", help="1회 스캔 후 종료 (기본: 30분 간격 상시 루프)")
    p.add_argument("--dry-run", action="store_true", help="텔레그램 전송/state 저장 없이 콘솔에서 테스트 (1회 실행)")
    p.add_argument("--interval", type=int, default=None, help="상시 루프 스캔 간격(분). 기본 30")
    p.add_argument("--verbose", action="store_true", help="스캔한 전체 후보의 지표/판정 사유 출력")
    return p.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    load_env()
    cfg = get_config()
    if args.interval:
        cfg["scan_interval_minutes"] = max(1, int(args.interval))

    if args.dry_run:
        log("DRY-RUN 모드: 텔레그램 전송 및 state.json 저장을 하지 않습니다.")
    elif not cfg["TELEGRAM_BOT_TOKEN"]:
        log("경고: TELEGRAM_BOT_TOKEN 이 비어 있습니다. .env 를 설정해야 텔레그램 전송이 됩니다. (지금은 콘솔 출력만)")
    if not cfg["GEMINI_API_KEY"] and not cfg["OPENAI_API_KEY"]:
        log("AI 키 없음 → 0원 기본 모드(정량 지표 + 뉴스 링크 알림)로 동작합니다.")

    if args.once or args.dry_run:
        ok = run_scan(dry_run=args.dry_run, verbose=args.verbose, cfg=cfg)
        return 0 if ok else 1

    interval = cfg["scan_interval_minutes"]
    log(f"상시 루프 시작 — {interval}분 간격 스캔 (종료: Ctrl+C)")
    while True:
        try:
            run_scan(dry_run=False, verbose=args.verbose, cfg=cfg)
        except KeyboardInterrupt:
            log("사용자 중단(Ctrl+C) — 종료합니다.")
            return 0
        except Exception as e:
            log(f"[오류] 스캔 중 예외 발생(다음 주기에 재시도): {e}")
            if args.verbose:
                traceback.print_exc()
        next_dt = datetime.datetime.now(KST) + datetime.timedelta(minutes=interval)
        log(f"다음 스캔 예정: {fmt_kst(next_dt)} KST ({interval}분 후)")
        try:
            time.sleep(interval * 60)
        except KeyboardInterrupt:
            log("사용자 중단(Ctrl+C) — 종료합니다.")
            return 0


if __name__ == "__main__":
    sys.exit(main())
