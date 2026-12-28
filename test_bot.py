#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Coinscaner2 bot.py 단위 테스트 (네트워크 호출 없음).

검증 항목
- 대장 BTC 추세 필터: BTC 하락장 알트 롱 차단 / BTC 완전 약세일 때만 알트 숏 허용(혼조·강세 차단) / BTC 자체 시그널 예외
- 롱 고점 과열 상한: 1H RSI > 70, 4H RSI > 72, 15m RSI > 72, 1H EMA20 이격 > 6%(트랙 B) / 5%(트랙 A) 차단
- 단기 과열·과매도·음수 펀딩비 컷: 롱 15m RSI > 72, 숏 15m·1H RSI < 38, 숏 일간 펀딩비 <= -0.05%
- 저유동성 휩쏘 컷: Hyperliquid 선물 24h 거래대금 $3M 미만 롱·숏 모두 제외 + 유동성 3단계 유지
- 텔레그램 메시지 포맷·로그 감지 패턴([텔레그램 전송 완료], [🟢 롱], [🔴 숏]) 보존
- 상관노출 지표: BTC·ETH 1H 수익률 피어슨 r(최대 72봉·공통 24봉 미만/분산 0이면 None)·실현 베타(β)·BTC ±5% 예상 변동 표시
- 동일 방향 노출 경고: 최근 24시간 같은 방향 3종목 초과 시 `⚠️ 동일 방향 노출 주의 (최근 24h N종)` 1줄(차단 없음)
- HTF EMA200 동조 필터: 1H 확정 종가 < EMA200 롱 차단 / > EMA200 숏 차단 · ema200=None(200봉 미만)·구형 dict 하위 호환

실행: python test_bot.py
"""
import copy
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bot  # noqa: E402

BASE_CFG = bot.get_config()
failures = []


def check(name, cond, detail=""):
    status = "PASS" if cond else "FAIL"
    print(f"[{status}] {name}" + (f" — {detail}" if detail and not cond else ""))
    if not cond:
        failures.append(name)


def make_tf(**kw):
    base = dict(
        n=260, bars=260, open=100.0, close=100.0, high=101.0, low=99.0, volume=1000.0,
        prev_close=100.0, ema20=100.0, ema50=100.0, rsi=50.0,
        macd_hist=0.0, macd_hist_prev=0.0, macd_line=0.0, macd_signal=0.0,
        bb_mid=100.0, bb_up=105.0, bb_lo=95.0, bb_pctb=50.0, bb_bw=10.0,
        adx=20.0, volr=1.0, volr_prev=1.0, hi20x=101.0, lo20x=99.0,
        chg1=0.0, chg4=0.0, close_pos=0.5, upper_wick_ratio=0.1,
        recent_closes=[100.0] * 10, recent_high_prev=101.0, recent_low_prev=99.0,
        higher_highs=False, higher_lows=False,
        close_time=0, open_time=0,
    )
    base.update(kw)
    return base


def make_ctx(**kw):
    base = dict(
        name="TEST", delisted=False, mark=100.0, prev=99.0, chg24=1.0,
        vol24=8_000_000.0, oi_coin=10_000.0, oi_usd=1_000_000.0,
        funding_hourly=0.0, funding_daily_pct=0.03, funding_apr_pct=10.95,
    )
    base.update(kw)
    return base


def long_tfs(volr=1.2):
    """트랙 A/B 롱 트리거(4H 20Hx 확정 돌파)를 만족하는 기본 지표."""
    t1d = make_tf(ema20=110.0, ema50=100.0, close=115.0, open=113.0, hi20x=114.0, lo20x=95.0, rsi=60.0, volr=1.2)
    t4 = make_tf(
        ema20=112.0, ema50=108.0, close=116.0, open=114.0, high=116.5, low=113.5,
        hi20x=115.0, lo20x=105.0, volr=volr, rsi=62.0, chg1=1.8, close_pos=0.8, upper_wick_ratio=0.1,
    )
    t1 = make_tf(
        ema20=113.0, ema50=110.0, close=116.0, open=114.0, high=116.5, low=113.5,
        hi20x=115.5, lo20x=106.0, volr=volr, rsi=65.0, chg1=1.5, close_pos=0.8,
        prev_close=113.8, recent_high_prev=114.0, recent_low_prev=110.0,
        recent_closes=[113.0, 113.5, 114.0, 113.8, 114.2, 114.5, 114.0, 114.8, 115.2, 115.8],
        upper_wick_ratio=0.1,
    )
    t15 = make_tf(
        close=115.8, open=115.0, high=116.0, low=114.8, hi20x=115.5, lo20x=112.0,
        volr=1.0, volr_prev=1.0, rsi=60.0, chg1=0.8, close_pos=0.7,
    )
    return {"15m": t15, "1h": t1, "4h": t4, "1d": t1d}


def short_tfs():
    """트랙 A/B 숏 트리거(1H 20Lx 확정 이탈)를 만족하는 기본 지표 — 과매도·음수 펀딩 경계 밖."""
    t1d = make_tf(ema20=90.0, ema50=100.0, close=82.0, open=83.0, hi20x=95.0, lo20x=80.0, rsi=35.0, volr=1.1)
    t4 = make_tf(
        ema20=88.0, ema50=95.0, close=82.0, open=84.0, high=85.0, low=81.5,
        hi20x=90.0, lo20x=80.0, volr=1.2, rsi=34.0, chg1=-2.0, close_pos=0.2,
        upper_wick_ratio=0.1, bb_lo=80.0, bb_up=98.0, bb_pctb=10.0, adx=25.0, macd_hist=-0.5,
    )
    t1 = make_tf(
        ema20=84.0, ema50=90.0, close=80.0, open=82.5, high=83.5, low=79.8,
        hi20x=88.0, lo20x=80.5, volr=1.5, rsi=40.0, chg1=-2.5, close_pos=0.054,
        prev_close=82.0, recent_low_prev=79.5, recent_high_prev=85.0,
        recent_closes=[84.5, 84.0, 83.6, 83.2, 82.8, 82.4, 82.0, 81.5, 81.0, 80.4],
        upper_wick_ratio=0.1, bb_lo=79.0, bb_up=88.0, bb_pctb=10.0, adx=25.0, macd_hist=-0.4,
    )
    t15 = make_tf(
        close=79.9, open=80.5, high=80.7, low=79.8, hi20x=82.0, lo20x=80.2,
        volr=1.6, volr_prev=1.0, rsi=40.0, chg1=-1.2, close_pos=0.1,
        bb_lo=79.5, bb_up=82.0, bb_pctb=20.0, adx=24.0, macd_hist=-0.1,
    )
    return {"15m": t15, "1h": t1, "4h": t4, "1d": t1d}


def btc_weak_tfs():
    """BTC 4H·1H 모두 약세 (종가 < EMA20 < EMA50 역배열)."""
    t1d = make_tf(ema20=105.0, ema50=110.0, close=98.0, rsi=38.0)
    t4 = make_tf(ema20=98.0, ema50=102.0, close=94.0, rsi=38.0)
    t1 = make_tf(ema20=95.5, ema50=97.5, close=93.0, rsi=36.0)
    t15 = make_tf(ema20=93.5, ema50=94.5, close=92.0, rsi=34.0)
    return {"15m": t15, "1h": t1, "4h": t4, "1d": t1d}


def btc_strong_tfs():
    """BTC 4H·1H 모두 강세 정배열 (종가 > EMA20 > EMA50)."""
    t1d = make_tf(ema20=110.0, ema50=100.0, close=120.0, rsi=62.0)
    t4 = make_tf(ema20=112.0, ema50=106.0, close=118.0, rsi=63.0)
    t1 = make_tf(ema20=115.0, ema50=111.0, close=119.0, rsi=64.0)
    t15 = make_tf(ema20=118.0, ema50=116.0, close=120.0, rsi=62.0)
    return {"15m": t15, "1h": t1, "4h": t4, "1d": t1d}


def eval_long(tfs=None, ctx=None, track="A", ticker="TESTLONG", spot=None, btc_trend=None, cfg=None):
    tfs = tfs or long_tfs()
    ctx = ctx or make_ctx(mark=116.0, chg24=5.0)
    return bot.evaluate_candidate(
        ticker, track, ctx, tfs, spot, set(), cfg or BASE_CFG, direction="long", btc_trend=btc_trend
    )


def eval_short(tfs=None, ctx=None, track="B", ticker="TESTSHORT", spot=None, btc_trend=None, cfg=None):
    tfs = tfs or short_tfs()
    ctx = ctx or make_ctx(mark=80.0, chg24=-5.5, funding_daily_pct=-0.02, funding_apr_pct=-7.3, oi_usd=2_000_000.0)
    return bot.evaluate_candidate(
        ticker, track, ctx, tfs, spot, set(), cfg or BASE_CFG, direction="short", btc_trend=btc_trend
    )


def finish_alert(res):
    tfs = res["metrics"]
    res["oi_chg_text"] = "OI 이력 없음(첫 수집)"
    res["news"] = []
    res["trending_rank"] = None
    res["style"], res["horizon"] = bot.estimate_style(res["flags"], tfs, res.get("direction", "long"))
    res["risk_text"] = bot.build_risk_text(res, tfs)
    return res


# ============================================================
# 0) 기본 타점 동작 (기준선)
# ============================================================
res_long = eval_long()
check("baseline: 알트 롱 타점 정상 포착", res_long["status"] == "alert", str(res_long.get("reject")))
res_long_b = eval_long(tfs=long_tfs(volr=1.4), track="B")
check("baseline: 트랙 B 롱 타점 정상 포착", res_long_b["status"] == "alert", str(res_long_b.get("reject")))
res_short = eval_short()
check("baseline: 숏 타점 정상 포착", res_short["status"] == "alert", str(res_short.get("reject")))
res_short_a = eval_short(track="A")
check("baseline: 트랙 A 숏 타점 정상 포착", res_short_a["status"] == "alert", str(res_short_a.get("reject")))

# ============================================================
# 1) 대장 BTC 추세 필터
# ============================================================
btc_weak = bot.evaluate_btc_trend(btc_weak_tfs())
btc_strong = bot.evaluate_btc_trend(btc_strong_tfs())
check("BTC 추세: 약세 판정 — 알트 롱 차단·알트 숏 허용", btc_weak and btc_weak["weak"] is True and btc_weak["strong"] is False and btc_weak["block_long"] is True and btc_weak["block_short"] is False,
      str(btc_weak))
check("BTC 추세: 강세 정배열 판정 — 알트 숏 차단", btc_strong and btc_strong["strong"] is True and btc_strong["weak"] is False and btc_strong["block_long"] is False and btc_strong["block_short"] is True,
      str(btc_strong))

# 약세 조건은 '종가<EMA20 또는 역배열' — 종가가 EMA20 위여도 역배열이면 약세, 둘 중 한 TF만 약세면 차단 안 함
mixed = {
    "4h": make_tf(ema20=100.0, ema50=105.0, close=106.0),   # 종가>EMA20 이지만 역배열 → 약세
    "1h": make_tf(ema20=100.0, ema50=95.0, close=99.0),     # 종가<EMA20 → 약세
}
w2 = bot.evaluate_btc_trend(mixed)
check("BTC 약세: 종가>EMA20 여도 역배열이면 약세(OR 조건)", w2 and w2["weak"] is True, str(w2))

half = {
    "4h": make_tf(ema20=98.0, ema50=102.0, close=94.0),      # 약세
    "1h": make_tf(ema20=115.0, ema50=111.0, close=119.0),    # 강세 정배열
}
h2 = bot.evaluate_btc_trend(half)
check("BTC 추세: 4H·1H 엇갈리면(혼조) — 롱 허용·숏 차단(block_short = not weak)", h2 and not h2["weak"] and not h2["strong"] and h2["block_long"] is False and h2["block_short"] is True, str(h2))
check("BTC 추세: 데이터 부족 시 None", bot.evaluate_btc_trend({"1h": make_tf(), "4h": None}) is None)

# BTC 약세 → 알트 롱 차단
r = eval_long(btc_trend=btc_weak)
check("BTC 하락장: 알트 롱 시그널 차단", r["status"] != "alert" and "대장 BTC 약세 추세 필터" in (r.get("reject") or ""), str(r.get("reject")))
r = eval_long(tfs=long_tfs(volr=1.4), track="B", btc_trend=btc_weak)
check("BTC 하락장: 트랙 B 알트 롱도 차단", r["status"] != "alert" and "대장 BTC 약세" in (r.get("reject") or ""), str(r.get("reject")))

# BTC 약세 → 숏은 허용
r = eval_short(btc_trend=btc_weak)
check("BTC 하락장: 알트 숏은 허용", r["status"] == "alert", str(r.get("reject")))

# BTC 강세 → 알트 숏 차단 (완전 약세가 아니면 모두 차단)
r = eval_short(btc_trend=btc_strong)
check("BTC 상승장: 알트 숏 시그널 차단", r["status"] != "alert" and "대장 BTC 약세 미확인 필터" in (r.get("reject") or "") and "강세 정배열" in (r.get("reject") or ""), str(r.get("reject")))
r = eval_short(track="A", btc_trend=btc_strong)
check("BTC 상승장: 트랙 A 알트 숏도 차단", r["status"] != "alert" and "대장 BTC 약세 미확인 필터" in (r.get("reject") or ""), str(r.get("reject")))

# BTC 혼조/중립 → 알트 숏 차단 (반등 초입 숏 차단)
r = eval_short(btc_trend=h2)
check("BTC 혼조/중립: 알트 숏 시그널 차단", r["status"] != "alert" and "대장 BTC 약세 미확인 필터" in (r.get("reject") or "") and "혼조/중립" in (r.get("reject") or ""), str(r.get("reject")))
r = eval_short(track="A", btc_trend=h2)
check("BTC 혼조/중립: 트랙 A 알트 숏도 차단", r["status"] != "alert" and "대장 BTC 약세 미확인 필터" in (r.get("reject") or ""), str(r.get("reject")))
r = eval_long(btc_trend=h2)
check("BTC 혼조/중립: 알트 롱은 허용", r["status"] == "alert", str(r.get("reject")))

# BTC 강세 → 롱은 허용
r = eval_long(btc_trend=btc_strong)
check("BTC 상승장: 알트 롱은 허용", r["status"] == "alert", str(r.get("reject")))

# BTC 자체 시그널은 자기 차단 예외
r = eval_long(ticker="BTC", track="A", btc_trend=btc_weak)
check("BTC 예외: BTC 약세장에도 BTC 자체 롱 시그널은 통과", r["status"] == "alert", str(r.get("reject")))
r = eval_short(ticker="BTC", track="A", tfs=short_tfs(), btc_trend=btc_strong)
check("BTC 예외: BTC 강세장에도 BTC 자체 숏 시그널은 통과", r["status"] == "alert", str(r.get("reject")))

# 필터 미전달(None) 시 기존 동작 유지
r = eval_long(btc_trend=None)
check("BTC 필터 미적용(None): 기존처럼 알트 롱 통과", r["status"] == "alert", str(r.get("reject")))

# ============================================================
# 2) 단기 과열·과매도·음수 펀딩비 컷
# ============================================================
tfs = long_tfs()
tfs["15m"]["rsi"] = 72.5
r = eval_long(tfs=tfs)
check("롱 과열 컷: 15m RSI 72.5 > 72 차단", r["status"] != "alert" and "RSI 과열 (15m" in (r.get("reject") or ""), str(r.get("reject")))
tfs = long_tfs()
tfs["15m"]["rsi"] = 72.0
r = eval_long(tfs=tfs)
check("롱 과열 컷: 15m RSI 72.0 경계값은 통과", r["status"] == "alert", str(r.get("reject")))

# --- 롱 고점 과열 상한 강화 (1H/4H RSI, 1H EMA20 이격) ---
# 1H RSI: 트랙 A·B 공통 70 초과 차단
tfs = long_tfs()
tfs["1h"]["rsi"] = 70.1
r = eval_long(tfs=tfs, track="A")
check("롱 과열 컷: 트랙 A 1H RSI 70.1 > 70 차단", r["status"] != "alert" and "RSI 과열 (1H 70.1 > 70)" in (r.get("reject") or ""), str(r.get("reject")))
tfs = long_tfs()
tfs["1h"]["rsi"] = 70.0
r = eval_long(tfs=tfs, track="A")
check("롱 과열 컷: 트랙 A 1H RSI 70.0 경계값은 통과", r["status"] == "alert", str(r.get("reject")))
tfs = long_tfs(volr=1.4)
tfs["1h"]["rsi"] = 70.1
r = eval_long(tfs=tfs, track="B")
check("롱 과열 컷: 트랙 B 1H RSI 70.1 > 70 차단", r["status"] != "alert" and "RSI 과열 (1H 70.1 > 70)" in (r.get("reject") or ""), str(r.get("reject")))
tfs = long_tfs(volr=1.4)
tfs["1h"]["rsi"] = 70.0
r = eval_long(tfs=tfs, track="B")
check("롱 과열 컷: 트랙 B 1H RSI 70.0 경계값은 통과", r["status"] == "alert", str(r.get("reject")))
tfs = long_tfs()
tfs["1h"]["rsi"] = 73.6
r = eval_long(tfs=tfs)
check("롱 과열 컷: 1H RSI 73.6(LIT 사례) 차단", r["status"] != "alert" and "RSI 과열 (1H" in (r.get("reject") or ""), str(r.get("reject")))

# 4H RSI: 트랙 A·B 공통 72 초과 차단
tfs = long_tfs()
tfs["4h"]["rsi"] = 72.1
r = eval_long(tfs=tfs, track="A")
check("롱 과열 컷: 트랙 A 4H RSI 72.1 > 72 차단", r["status"] != "alert" and "RSI 과열 (4H 72.1 > 72)" in (r.get("reject") or ""), str(r.get("reject")))
tfs = long_tfs()
tfs["4h"]["rsi"] = 72.0
r = eval_long(tfs=tfs, track="A")
check("롱 과열 컷: 트랙 A 4H RSI 72.0 경계값은 통과", r["status"] == "alert", str(r.get("reject")))
tfs = long_tfs(volr=1.4)
tfs["4h"]["rsi"] = 72.1
r = eval_long(tfs=tfs, track="B")
check("롱 과열 컷: 트랙 B 4H RSI 72.1 > 72 차단", r["status"] != "alert" and "RSI 과열 (4H 72.1 > 72)" in (r.get("reject") or ""), str(r.get("reject")))
tfs = long_tfs(volr=1.4)
tfs["4h"]["rsi"] = 72.0
r = eval_long(tfs=tfs, track="B")
check("롱 과열 컷: 트랙 B 4H RSI 72.0 경계값은 통과", r["status"] == "alert", str(r.get("reject")))

# 1H EMA20 이격: 트랙 A 5% 초과 / 트랙 B 6% 초과 차단
tfs = long_tfs()
tfs["1h"]["close"] = round(tfs["1h"]["ema20"] * 1.0501, 4)   # +5.01%
r = eval_long(tfs=tfs, track="A")
check("롱 이격 컷: 트랙 A 1H EMA20 이격 +5.01% 차단", r["status"] != "alert" and "1H EMA20 이격 과다" in (r.get("reject") or "") and "> 5.0%" in (r.get("reject") or ""), str(r.get("reject")))
tfs = long_tfs()
tfs["1h"]["close"] = round(tfs["1h"]["ema20"] * 1.0499, 4)    # +4.99%
r = eval_long(tfs=tfs, track="A")
check("롱 이격 컷: 트랙 A 1H EMA20 이격 +4.99% 경계 아래는 통과", r["status"] == "alert", str(r.get("reject")))
tfs = long_tfs(volr=1.4)
tfs["1h"]["close"] = round(tfs["1h"]["ema20"] * 1.0601, 4)   # +6.01%
r = eval_long(tfs=tfs, track="B")
check("롱 이격 컷: 트랙 B 1H EMA20 이격 +6.01% 차단", r["status"] != "alert" and "1H EMA20 이격 과다" in (r.get("reject") or "") and "> 6.0%" in (r.get("reject") or ""), str(r.get("reject")))
tfs = long_tfs(volr=1.4)
tfs["1h"]["close"] = round(tfs["1h"]["ema20"] * 1.0599, 4)    # +5.99%
r = eval_long(tfs=tfs, track="B")
check("롱 이격 컷: 트랙 B 1H EMA20 이격 +5.99% 경계 아래는 통과", r["status"] == "alert", str(r.get("reject")))

# 설정값 자체도 조여진 값인지 확인
check("과열 상한 설정: 1H RSI 70 / 4H RSI 72 / EMA 이격 5%·6% / 15m RSI 72",
      (BASE_CFG["rsi_max_1h_A"], BASE_CFG["rsi_max_1h_B"], BASE_CFG["rsi_max_4h_A"], BASE_CFG["rsi_max_4h_B"],
       BASE_CFG["max_ema_dist_pct_A"], BASE_CFG["max_ema_dist_pct_B"], BASE_CFG["rsi_max_15m"])
      == (70.0, 70.0, 72.0, 72.0, 5.0, 6.0, 72.0),
      str([BASE_CFG[k] for k in ("rsi_max_1h_A", "rsi_max_1h_B", "rsi_max_4h_A", "rsi_max_4h_B", "max_ema_dist_pct_A", "max_ema_dist_pct_B", "rsi_max_15m")]))
check("숏 필터·유동성 컷 유지: 숏 RSI 하한 38·38·22, 유동성 $3M",
      (BASE_CFG["rsi_min_15m_short"], BASE_CFG["rsi_min_1h_short"], BASE_CFG["rsi_min_4h_short"], bot.PERP_VOL_MIN_USD)
      == (38.0, 38.0, 22.0, 3_000_000),
      str([BASE_CFG[k] for k in ("rsi_min_15m_short", "rsi_min_1h_short", "rsi_min_4h_short")]))

tfs = short_tfs()
tfs["15m"]["rsi"] = 37.9
r = eval_short(tfs=tfs)
check("숏 과매도 컷: 15m RSI 37.9 < 38 차단", r["status"] != "alert" and "RSI 과매도 (15m 37.9 < 38)" in (r.get("reject") or ""), str(r.get("reject")))
tfs = short_tfs()
tfs["1h"]["rsi"] = 37.9
r = eval_short(tfs=tfs)
check("숏 과매도 컷: 1H RSI 37.9 < 38 차단", r["status"] != "alert" and "RSI 과매도 (1H 37.9 < 38)" in (r.get("reject") or ""), str(r.get("reject")))
tfs = short_tfs()
tfs["15m"]["rsi"] = 38.0
tfs["1h"]["rsi"] = 38.0
r = eval_short(tfs=tfs)
check("숏 과매도 컷: 15m·1H RSI 38.0 경계값은 통과", r["status"] == "alert", str(r.get("reject")))

r = eval_short(ctx=make_ctx(mark=80.0, chg24=-5.5, funding_daily_pct=-0.05, funding_apr_pct=-18.25))
check("숏 스퀴즈 컷: 일간 펀딩비 -0.05% 경계 차단(<=)", r["status"] != "alert" and "음수 펀딩비 과열" in (r.get("reject") or ""), str(r.get("reject")))
r = eval_short(ctx=make_ctx(mark=80.0, chg24=-5.5, funding_daily_pct=-0.088, funding_apr_pct=-32.1))
check("숏 스퀴즈 컷: 일간 펀딩비 -0.088% 차단(FET 사례)", r["status"] != "alert" and "음수 펀딩비 과열" in (r.get("reject") or ""), str(r.get("reject")))
r = eval_short(ctx=make_ctx(mark=80.0, chg24=-5.5, funding_daily_pct=-0.049, funding_apr_pct=-17.9))
check("숏 스퀴즈 컷: 일간 펀딩비 -0.049% 는 통과", r["status"] == "alert", str(r.get("reject")))

# ============================================================
# 3) 저유동성 휩쏘 컷 · 유동성 3단계
# ============================================================
check("저유동성 상수: PERP_VOL_MIN_USD = $3,000,000", bot.PERP_VOL_MIN_USD == 3_000_000, str(bot.PERP_VOL_MIN_USD))
r = eval_long(ctx=make_ctx(mark=116.0, chg24=5.0, vol24=999_999.0))
check("저유동성 컷: 선물 거래대금 $3M 미만 롱 제외", r["status"] == "excluded" and "3,000,000 미만" in (r.get("reject") or ""), str(r.get("reject")))
r = eval_long(ctx=make_ctx(mark=116.0, chg24=5.0, vol24=2_999_999.0))
check("저유동성 컷: 선물 거래대금 $2,999,999 롱 제외(경계 직전)", r["status"] == "excluded" and "3,000,000 미만" in (r.get("reject") or ""), str(r.get("reject")))
r = eval_short(ctx=make_ctx(mark=80.0, chg24=-5.5, funding_daily_pct=-0.02, vol24=342_000.0))
check("저유동성 컷: 선물 거래대금 $3M 미만 숏 제외(W 사례)", r["status"] == "excluded" and "3,000,000 미만" in (r.get("reject") or ""), str(r.get("reject")))
r = eval_short(ctx=make_ctx(mark=80.0, chg24=-5.5, funding_daily_pct=-0.02, vol24=413_000.0), spot={"liquidity": 5_000_000.0, "chains": ["Solana"]})
check("저유동성 컷: 현물 유동성 커도 선물 거래대금 < $3M 이면 제외", r["status"] == "excluded" and "3,000,000 미만" in (r.get("reject") or ""), str(r.get("reject")))

r = eval_long(ctx=make_ctx(mark=116.0, chg24=5.0, vol24=3_000_000.0))
check("유동성 3단계: 선물 $3M 경계값은 제외 아님·초기 단타·고위험", r["status"] == "alert" and r["tier"] == "high_risk" and "고위험" in r["liq_label"], f"{r['status']} {r['tier']} {r['liq_label']}")
r = eval_long(ctx=make_ctx(mark=116.0, chg24=5.0, vol24=3_500_000.0))
check("유동성 3단계: 선물 $3M~$5M 구간은 초기 단타·고위험(차단 아님)", r["status"] == "alert" and r["tier"] == "high_risk" and "고위험" in r["liq_label"], f"{r['status']} {r['tier']} {r['liq_label']}")
r = eval_long(ctx=make_ctx(mark=116.0, chg24=5.0, vol24=6_000_000.0))
check("유동성 3단계: 선물 $5M 이상은 일반 진입", r["status"] == "alert" and r["tier"] == "normal" and r["liq_label"] == "일반 진입 가능", f"{r['tier']} {r['liq_label']}")
r = eval_long(ctx=make_ctx(mark=116.0, chg24=5.0, vol24=3_500_000.0), spot={"liquidity": 100_000.0, "chains": ["Solana"]})
check("유동성 3단계: 선물 $3M~$5M·현물 $50K~$200K 는 초기 단타·고위험", r["status"] == "alert" and r["tier"] == "high_risk", f"{r['tier']} {r['liq_label']}")
r = eval_long(ctx=make_ctx(mark=116.0, chg24=5.0, vol24=3_500_000.0), spot={"liquidity": 30_000.0, "chains": ["Solana"]})
check("유동성 3단계: 선물 $3M~$5M·현물 $50K 미만은 제외 아닌 초기 단타·고위험", r["status"] == "alert" and r["tier"] == "high_risk" and "현물 유동성 $50,000 미만" in r["liq_label"], f"{r['status']} {r['tier']} {r['liq_label']}")
r = eval_long(ctx=make_ctx(mark=116.0, chg24=5.0, vol24=6_000_000.0), spot={"liquidity": 30_000.0, "chains": ["Solana"]})
check("유동성 3단계: 선물 $5M 이상이면 현물 유동성과 무관하게 일반 진입", r["status"] == "alert" and r["tier"] == "normal", f"{r['tier']} {r['liq_label']}")
r = eval_long(ctx=make_ctx(mark=116.0, chg24=5.0, vol24=3_500_000.0), spot={"liquidity": 250_000.0, "chains": ["Solana"]})
check("유동성 3단계: 현물 유동성 $200K 이상이면 일반 진입", r["status"] == "alert" and r["tier"] == "normal", f"{r['tier']} {r['liq_label']}")

# 후보 선정 단계에서도 저유동성($3M 미만) 제외
ctxs = {
    "THIN": make_ctx(name="THIN", mark=1.0, chg24=12.0, vol24=400_000.0),
    "LOW": make_ctx(name="LOW", mark=1.0, chg24=-9.0, vol24=2_500_000.0),
    "THICK": make_ctx(name="THICK", mark=1.0, chg24=12.0, vol24=6_000_000.0),
    "MID": make_ctx(name="MID", mark=1.0, chg24=-9.0, vol24=3_500_000.0),
}
lc, _ = bot.select_candidates(ctxs, [], {}, 50, set())
sc, _ = bot.select_short_candidates(ctxs, [], {}, 50, set())
check("후보 선정: 롱 후보에서 $3M 미만 제외", "THIN" not in lc and "LOW" not in lc and "THICK" in lc, str(lc))
check("후보 선정: 숏 후보에서 $3M 미만 제외", "THIN" not in sc and "LOW" not in sc and "MID" in sc, str(sc))

# ============================================================
# 3-1) 신규 상장·캔들 100봉 미만 안전장치 (1H·4H)
# ============================================================
check("캔들 부족 설정: min_bars_ema = 100", BASE_CFG.get("min_bars_ema") == 100, str(BASE_CFG.get("min_bars_ema")))

# analyze_tf 반환에 확정 마감봉 개수(bars)가 담긴다
def _synth_candles(count):
    out = []
    for i in range(count):
        px = 100.0 + i * 0.1
        out.append({"t": i * 60000, "T": (i + 1) * 60000, "o": px, "h": px + 0.5, "l": px - 0.5, "c": px + 0.05, "v": 1000.0 + i})
    return out

tf120 = bot.analyze_tf(_synth_candles(120))
check("analyze_tf: bars = 확정 마감봉 개수(120봉)", tf120 is not None and tf120.get("bars") == 120 and tf120.get("n") == 120, str(tf120 and tf120.get("bars")))
check("analyze_tf: 21봉은 None(기존 최소 22봉 유지)", bot.analyze_tf(_synth_candles(21)) is None)

# 롱: 1H·4H 99봉이면 차단, 100봉이면 통과
tfs = long_tfs()
tfs["1h"]["bars"] = 99
tfs["1h"]["n"] = 99
r = eval_long(tfs=tfs)
check("캔들 부족 롱: 1H 99봉(4H 260봉) 차단",
      r["status"] != "alert" and r.get("reject") == "신규 상장·캔들 부족 (1H 99봉 / 4H 260봉 < 100봉) — EMA 판정 제외", str(r.get("reject")))
tfs = long_tfs()
tfs["4h"]["bars"] = 99
tfs["4h"]["n"] = 99
r = eval_long(tfs=tfs)
check("캔들 부족 롱: 4H 99봉(1H 260봉) 차단",
      r["status"] != "alert" and r.get("reject") == "신규 상장·캔들 부족 (1H 260봉 / 4H 99봉 < 100봉) — EMA 판정 제외", str(r.get("reject")))
tfs = long_tfs()
tfs["1h"]["bars"] = 99
tfs["4h"]["bars"] = 99
r = eval_long(tfs=tfs, track="B")
check("캔들 부족 롱: 트랙 B도 1H·4H 99봉 차단",
      r["status"] != "alert" and r.get("reject") == "신규 상장·캔들 부족 (1H 99봉 / 4H 99봉 < 100봉) — EMA 판정 제외", str(r.get("reject")))
tfs = long_tfs()
tfs["1h"]["bars"] = 100
tfs["4h"]["bars"] = 100
r = eval_long(tfs=tfs)
check("캔들 부족 롱: 1H·4H 100봉 경계값은 통과", r["status"] == "alert", str(r.get("reject")))

# 숏: 1H·4H 99봉이면 차단, 100봉이면 통과
tfs = short_tfs()
tfs["1h"]["bars"] = 99
tfs["1h"]["n"] = 99
r = eval_short(tfs=tfs)
check("캔들 부족 숏: 1H 99봉(4H 260봉) 차단",
      r["status"] != "alert" and r.get("reject") == "신규 상장·캔들 부족 (1H 99봉 / 4H 260봉 < 100봉) — EMA 판정 제외", str(r.get("reject")))
tfs = short_tfs()
tfs["4h"]["bars"] = 99
tfs["4h"]["n"] = 99
r = eval_short(tfs=tfs, track="A")
check("캔들 부족 숏: 4H 99봉(1H 260봉) 차단",
      r["status"] != "alert" and r.get("reject") == "신규 상장·캔들 부족 (1H 260봉 / 4H 99봉 < 100봉) — EMA 판정 제외", str(r.get("reject")))
tfs = short_tfs()
tfs["1h"]["bars"] = 100
tfs["4h"]["bars"] = 100
r = eval_short(tfs=tfs)
check("캔들 부족 숏: 1H·4H 100봉 경계값은 통과", r["status"] == "alert", str(r.get("reject")))

# bars 키가 없는 구형 지표 dict는 차단하지 않는다(하위 호환)
tfs = long_tfs()
tfs["1h"].pop("bars", None)
tfs["4h"].pop("bars", None)
r = eval_long(tfs=tfs)
check("캔들 부족: bars 키 없는 구형 dict는 기존처럼 통과", r["status"] == "alert", str(r.get("reject")))

# AI 프롬프트: EMA50 데이터가 없을 때 'EMA20<EMA50'으로 표기하지 않는다
alert_no_e50 = finish_alert(eval_long())
alert_no_e50["metrics"]["1d"]["ema50"] = None
prompt_txt = bot.build_ai_prompt(alert_no_e50)
check("AI 프롬프트: EMA50 없으면 'EMA50 데이터 부족' 표기", "EMA50 데이터 부족" in prompt_txt and "EMA50 n/a (EMA20<EMA50)" not in prompt_txt,
      [ln for ln in prompt_txt.splitlines() if "EMA50" in ln][:2])

# ============================================================
# 4) 메시지 포맷·감지 패턴 보존
# ============================================================
long_a = finish_alert(eval_long())
short_a = finish_alert(eval_short())
msg_long = bot.build_alert_message(long_a, "BTC $94,000.00 (-3.00%) · BTC 추세 4H 약세 · 1H 약세")
msg_short = bot.build_alert_message(short_a, "BTC $94,000.00 (-3.00%)")
check("메시지: 롱 헤더 [🟢 롱 진입] 유지", "[🟢 롱 진입]" in msg_long and long_a["tag"] == "[🟢 롱]", long_a["tag"])
check("메시지: 숏 헤더 [🔴 숏 진입] 유지", "[🔴 숏 진입]" in msg_short and short_a["tag"] == "[🔴 숏]", short_a["tag"])
check("메시지: BTC 추세 시장 요약 포함", "BTC 추세 4H 약세 · 1H 약세" in msg_long)
check("키: LONG:/SHORT: 분리 유지", long_a["notify_key"] == "LONG:TESTLONG" and short_a["notify_key"] == "SHORT:TESTSHORT",
      f"{long_a['notify_key']} {short_a['notify_key']}")
check("메시지: 손절·익절 계획 포함(숏)", "🎯 숏 타점 계획" in msg_short and "손절선" in msg_short)

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "bot.py"), "r", encoding="utf-8") as f:
    src = f.read()
check("로그 감지 패턴 보존: [텔레그램 전송 완료]", 'log(f"[텔레그램 전송 완료] {a[\'tag\']} {a[\'ticker\']} ({a[\'market_type_short\']})")' in src)
check("시장 요약 함수: btc_trend 인자 지원", "def build_market_summary(ctxs, market_stats, trending, btc_trend=None):" in src)

# BTC 추세 요약 문자열
s = bot.btc_trend_summary(btc_weak)
check("BTC 추세 요약: 약세 → 알트 롱 보류·알트 숏 허용 문구", "약세" in s and "알트 롱 시그널 보류" in s and "알트 숏 허용" in s, s)
s = bot.btc_trend_summary(btc_strong)
check("BTC 추세 요약: 강세 → 알트 롱 허용·알트 숏 보류 문구", "강세 정배열" in s and "알트 롱 허용" in s and "알트 숏 시그널 보류" in s, s)
s = bot.btc_trend_summary(h2)
check("BTC 추세 요약: 혼조/중립 → 알트 롱 허용·알트 숏 보류 문구", "혼조/중립" in s and "알트 롱 허용" in s and "알트 숏 시그널 보류" in s, s)
ms = bot.build_market_summary({"BTC": make_ctx(mark=94000.0, chg24=-3.0)}, {}, [], btc_trend=btc_weak)
check("시장 요약: BTC 추세 4H/1H 약세 표기", "BTC 추세 4H 약세 · 1H 약세" in ms, ms)

# ============================================================
# 5) A/B 그림자 비교 (#3·#5 이전 기준 · 로그 전용)
# ============================================================
import json as _json

sh_old_cfg = bot.build_shadow_old_cfg(BASE_CFG)
check("그림자 설정: 이전 상한 1H RSI 80/76 · 4H RSI 82/78 · EMA 이격 7%/9%",
      (sh_old_cfg["rsi_max_1h_A"], sh_old_cfg["rsi_max_1h_B"], sh_old_cfg["rsi_max_4h_A"], sh_old_cfg["rsi_max_4h_B"],
       sh_old_cfg["max_ema_dist_pct_A"], sh_old_cfg["max_ema_dist_pct_B"])
      == (80.0, 76.0, 82.0, 78.0, 7.0, 9.0),
      str([sh_old_cfg[k] for k in bot.SHADOW_OLD_CAPS]))
check("그림자 설정: 실전 cfg 원본은 변경되지 않음(70/70/72/72/5/6)",
      (BASE_CFG["rsi_max_1h_A"], BASE_CFG["rsi_max_1h_B"], BASE_CFG["rsi_max_4h_A"], BASE_CFG["rsi_max_4h_B"],
       BASE_CFG["max_ema_dist_pct_A"], BASE_CFG["max_ema_dist_pct_B"])
      == (70.0, 70.0, 72.0, 72.0, 5.0, 6.0))
check("그림자 유동성 상수: 이전 $1M 하한, 실전 $3M 유지",
      bot.SHADOW_OLD_VOL_MIN_USD == 1_000_000 and bot.PERP_VOL_MIN_USD == 3_000_000,
      f"{bot.SHADOW_OLD_VOL_MIN_USD} {bot.PERP_VOL_MIN_USD}")

# 이전 숏 BTC 필터: block_short = strong
sh_btc_mixed_old = bot.build_shadow_old_btc_trend(h2)
check("그림자 BTC 추세: 혼조/중립이면 이전 기준 숏 허용(block_short=False)",
      sh_btc_mixed_old and sh_btc_mixed_old["block_short"] is False and sh_btc_mixed_old["block_long"] is False, str(sh_btc_mixed_old))
sh_btc_strong_old = bot.build_shadow_old_btc_trend(btc_strong)
check("그림자 BTC 추세: 강세 정배열이면 이전 기준도 숏 차단(block_short=True)",
      sh_btc_strong_old and sh_btc_strong_old["block_short"] is True, str(sh_btc_strong_old))
sh_btc_weak_old = bot.build_shadow_old_btc_trend(btc_weak)
check("그림자 BTC 추세: 약세면 숏 허용(block_short=False)", sh_btc_weak_old and sh_btc_weak_old["block_short"] is False, str(sh_btc_weak_old))
check("그림자 BTC 추세: None은 None", bot.build_shadow_old_btc_trend(None) is None)
check("그림자 BTC 추세: 원본 dict의 block_short는 변경하지 않음",
      h2["block_short"] is True and btc_strong["block_short"] is True and sh_btc_mixed_old["block_short"] is False)

SHADOW_KEYS = {"symbol", "side", "price", "reason", "track", "btc_label"}


def shadow_long(tfs=None, ctx=None, track="A", ticker="SHL", btc_trend=None):
    tfs = tfs or long_tfs()
    ctx = ctx or make_ctx(mark=116.0, chg24=5.0)
    return bot.evaluate_shadow_old(ticker, track, ctx, tfs, None, set(), BASE_CFG, "long", btc_trend)


def shadow_short(tfs=None, ctx=None, track="B", ticker="SHS", btc_trend=None):
    tfs = tfs or short_tfs()
    ctx = ctx or make_ctx(mark=80.0, chg24=-5.5, funding_daily_pct=-0.02, funding_apr_pct=-7.3, oi_usd=2_000_000.0)
    return bot.evaluate_shadow_old(ticker, track, ctx, tfs, None, set(), BASE_CFG, "short", btc_trend)


# 1H RSI: 실전 70 초과 차단 / 이전 A 80 · B 76 이하 통과
tfs = long_tfs()
tfs["1h"]["rsi"] = 75.0
sh = shadow_long(tfs=tfs, track="A")
check("그림자 롱: 1H RSI 75(트랙 A) → reason rsi_1h_70_80",
      sh and sh["reason"] == "rsi_1h_70_80" and sh["side"] == "LONG" and sh["track"] == "A" and sh["symbol"] == "SHL" and sh["price"] == 116.0,
      str(sh))
check("그림자 출력 dict: 키·JSON 직렬화 형식",
      sh is not None and set(sh.keys()) == SHADOW_KEYS and _json.loads(_json.dumps(sh))["reason"] == "rsi_1h_70_80", str(sh))
tfs = long_tfs(volr=1.4)
tfs["1h"]["rsi"] = 75.0
sh = shadow_long(tfs=tfs, track="B")
check("그림자 롱: 1H RSI 75(트랙 B, 이전 76 이하) → reason rsi_1h_70_80", sh and sh["reason"] == "rsi_1h_70_80" and sh["track"] == "B", str(sh))
tfs = long_tfs(volr=1.4)
tfs["1h"]["rsi"] = 76.5
sh = shadow_long(tfs=tfs, track="B")
check("그림자 롱: 1H RSI 76.5(트랙 B, 이전 76 초과) → 그림자 아님(None)", sh is None, str(sh))

# 4H RSI: 실전 72 초과 / 이전 A 82 · B 78 이하
tfs = long_tfs()
tfs["4h"]["rsi"] = 80.0
sh = shadow_long(tfs=tfs, track="A")
check("그림자 롱: 4H RSI 80(트랙 A, 이전 82 이하) → reason rsi_4h_72_82", sh and sh["reason"] == "rsi_4h_72_82", str(sh))
tfs = long_tfs(volr=1.4)
tfs["4h"]["rsi"] = 80.0
sh = shadow_long(tfs=tfs, track="B")
check("그림자 롱: 4H RSI 80(트랙 B, 이전 78 초과) → 그림자 아님(None)", sh is None, str(sh))
tfs = long_tfs(volr=1.4)
tfs["4h"]["rsi"] = 77.5
sh = shadow_long(tfs=tfs, track="B")
check("그림자 롱: 4H RSI 77.5(트랙 B, 이전 78 이하) → reason rsi_4h_72_82", sh and sh["reason"] == "rsi_4h_72_82", str(sh))

# 1H EMA20 이격: 실전 A 5% · B 6% / 이전 A 7% · B 9%
tfs = long_tfs()
tfs["1h"]["close"] = round(tfs["1h"]["ema20"] * 1.06, 4)
sh = shadow_long(tfs=tfs, track="A")
check("그림자 롱: 1H EMA20 이격 +6%(트랙 A, 이전 7% 이하) → reason ema_dist", sh and sh["reason"] == "ema_dist", str(sh))
tfs = long_tfs()
tfs["1h"]["close"] = round(tfs["1h"]["ema20"] * 1.08, 4)
sh = shadow_long(tfs=tfs, track="A")
check("그림자 롱: 1H EMA20 이격 +8%(트랙 A, 이전 7% 초과) → 그림자 아님(None)", sh is None, str(sh))
tfs = long_tfs(volr=1.4)
tfs["1h"]["close"] = round(tfs["1h"]["ema20"] * 1.08, 4)
sh = shadow_long(tfs=tfs, track="B")
check("그림자 롱: 1H EMA20 이격 +8%(트랙 B, 이전 9% 이하) → reason ema_dist", sh and sh["reason"] == "ema_dist", str(sh))

# 실전에서 이미 alert인 후보는 그림자 대상 아님
sh = shadow_long()
check("그림자 롱: 실전에서 이미 통과(alert)한 후보는 None", sh is None, str(sh))

# 다른 필터(#5 외)에서도 탈락하면 이전 기준으로도 통과 못 하므로 None
tfs = long_tfs()
tfs["1h"]["rsi"] = 75.0
sh = shadow_long(tfs=tfs, ctx=make_ctx(mark=116.0, chg24=5.0, funding_daily_pct=0.20, funding_apr_pct=73.0))
check("그림자 롱: 이전 기준으로도 펀딩비 과열로 탈락하면 None", sh is None, str(sh))

# 숏: BTC 혼조/중립에서 실전 차단 · 이전 기준(block_short=strong)은 허용
sh = shadow_short(btc_trend=h2)
check("그림자 숏: BTC 혼조/중립 → reason short_mixed · btc_label 혼조/중립",
      sh and sh["reason"] == "short_mixed" and sh["side"] == "SHORT" and sh["btc_label"] == "혼조/중립" and sh["track"] == "B",
      str(sh))
sh = shadow_short(btc_trend=btc_strong)
check("그림자 숏: BTC 강세 정배열이면 이전 기준도 차단 → None", sh is None, str(sh))
sh = shadow_short(btc_trend=btc_weak)
check("그림자 숏: BTC 약세면 실전에서 이미 통과(alert) → None", sh is None, str(sh))

# 유동성 $1M~$3M: 실전 제외 · 이전 기준 $1M 하한 통과
sh_ctx_vol = make_ctx(mark=116.0, chg24=5.0, vol24=2_000_000.0)
sh_live = eval_long(ctx=sh_ctx_vol)
check("그림자 유동성: $2M 롱은 실전에서 excluded", sh_live["status"] == "excluded", sh_live.get("reject"))
sh = bot.evaluate_shadow_old("SHL", "A", sh_ctx_vol, long_tfs(), None, set(), BASE_CFG, "long", None, live_res=sh_live)
check("그림자 유동성: $2M 롱 → reason vol_1m_3m", sh and sh["reason"] == "vol_1m_3m" and sh["side"] == "LONG", str(sh))
sh_ctx_vol_s = make_ctx(mark=80.0, chg24=-5.5, funding_daily_pct=-0.02, funding_apr_pct=-7.3, vol24=1_500_000.0)
sh_live_s = eval_short(ctx=sh_ctx_vol_s)
sh = bot.evaluate_shadow_old("SHS", "B", sh_ctx_vol_s, short_tfs(), None, set(), BASE_CFG, "short", btc_weak, live_res=sh_live_s)
check("그림자 유동성: $1.5M 숏(BTC 약세) → reason vol_1m_3m", sh and sh["reason"] == "vol_1m_3m" and sh["side"] == "SHORT", str(sh))
sh_ctx_thin = make_ctx(mark=116.0, chg24=5.0, vol24=900_000.0)
sh_live_t = eval_long(ctx=sh_ctx_thin)
sh = bot.evaluate_shadow_old("SHL", "A", sh_ctx_thin, long_tfs(), None, set(), BASE_CFG, "long", None, live_res=sh_live_t)
check("그림자 유동성: $900K(이전 $1M 하한 미만) → None", sh is None, str(sh))

# evaluate_candidate의 vol_min_usd override는 그림자 전용(기본은 실전 $3M 그대로)
r_old_floor = bot.evaluate_candidate("SHL", "A", sh_ctx_vol, long_tfs(), None, set(), BASE_CFG, direction="long", btc_trend=None, vol_min_usd=bot.SHADOW_OLD_VOL_MIN_USD)
check("그림자 전용 override: vol_min_usd $1M이면 $2M 롱 통과(초기 단타·고위험)",
      r_old_floor["status"] == "alert" and r_old_floor["tier"] == "high_risk", f"{r_old_floor['status']} {r_old_floor.get('reject')}")

# 후보 선정: 이전 $1M 하한에서는 $1M~$3M도 후보에 포함
sh_ctxs = {
    "S_VOL_LONG": make_ctx(name="S_VOL_LONG", mark=1.0, chg24=6.0, vol24=1_500_000.0),
    "S_VOL_SHORT": make_ctx(name="S_VOL_SHORT", mark=1.0, chg24=-6.0, vol24=1_500_000.0),
    "S_UNDER_1M": make_ctx(name="S_UNDER_1M", mark=1.0, chg24=6.0, vol24=900_000.0),
}
sh_lc_live, _ = bot.select_candidates(sh_ctxs, [], {}, 50, set())
sh_lc_old, _ = bot.select_candidates(sh_ctxs, [], {}, 50, set(), min_vol_usd=bot.SHADOW_OLD_VOL_MIN_USD)
sh_sc_live, _ = bot.select_short_candidates(sh_ctxs, [], {}, 50, set())
sh_sc_old, _ = bot.select_short_candidates(sh_ctxs, [], {}, 50, set(), min_vol_usd=bot.SHADOW_OLD_VOL_MIN_USD)
check("그림자 후보 선정: 실전 롱 후보에서 $1.5M 제외", "S_VOL_LONG" not in sh_lc_live and "S_UNDER_1M" not in sh_lc_live, str(sh_lc_live))
check("그림자 후보 선정: 이전 $1M 하한 롱 후보에는 $1.5M 포함 · $1M 미만 제외", "S_VOL_LONG" in sh_lc_old and "S_UNDER_1M" not in sh_lc_old, str(sh_lc_old))
check("그림자 후보 선정: 이전 $1M 하한 숏 후보에는 $1.5M 포함 · 실전에는 제외", "S_VOL_SHORT" in sh_sc_old and "S_VOL_SHORT" not in sh_sc_live, f"{sh_sc_old} / {sh_sc_live}")

# run_scan 소스: [SHADOW_OLD] JSON 한 줄 출력 · 실전 알림 대상(alerts)과 분리
check("그림자 로그 출력: run_scan이 [SHADOW_OLD] + JSON을 stdout에 출력",
      'print("[SHADOW_OLD] " + json.dumps(payload, ensure_ascii=False), flush=True)' in src)
check("그림자 분리: evaluate_shadow_old 결과는 shadow_old_hits에만 쌓고 alerts에는 넣지 않는다",
      "shadow_old_hits.append(payload)" in src and "alerts.append(payload)" not in src)

# ============================================================
# 6) 상관노출 지표 (BTC·ETH 1H 상관계수 · 실현 베타 · 동일 방향 노출 경고)
# ============================================================
import datetime as _dt


def _mk_1h_candles(closes, t0=1_700_000_000_000, step=3_600_000, t_shift=0):
    return [
        {"t": t0 + i * step - step + 1 + t_shift, "T": t0 + i * step + t_shift,
         "o": c, "h": c, "l": c, "c": c, "v": 1.0}
        for i, c in enumerate(closes)
    ]


def _closes_from_returns(rets, start=100.0):
    out = [start]
    for r in rets:
        out.append(out[-1] * (1.0 + r))
    return out


# 설정 상수
check("상관 상수: 최대 72봉 · 최소 24봉 · 노출 경고 3종 초과 · 24h",
      (bot.CORR_WINDOW_BARS, bot.CORR_MIN_BARS, bot.EXPOSURE_WARN_OVER, bot.EXPOSURE_WINDOW_HOURS) == (72, 24, 3, 24),
      str((bot.CORR_WINDOW_BARS, bot.CORR_MIN_BARS, bot.EXPOSURE_WARN_OVER, bot.EXPOSURE_WINDOW_HOURS)))

# 피어슨 r · 베타 기본 성질
check("피어슨 r: 완전 양의 상관 = 1.0", abs(bot.pearson_corr([1.0, 2.0, 3.0, 4.0], [2.0, 4.0, 6.0, 8.0]) - 1.0) < 1e-12)
check("피어슨 r: 완전 음의 상관 = -1.0", abs(bot.pearson_corr([1.0, 2.0, 3.0, 4.0], [-2.0, -4.0, -6.0, -8.0]) + 1.0) < 1e-12)
check("피어슨 r: 분산 0이면 None", bot.pearson_corr([1.0, 1.0, 1.0], [1.0, 2.0, 3.0]) is None and bot.pearson_corr([1.0, 2.0, 3.0], [5.0, 5.0, 5.0]) is None)
check("실현 베타: cov/var(BTC) — 코인 수익률이 BTC의 2배면 β=2.0", abs(bot.realized_beta([2.0, 4.0, 6.0, 8.0], [1.0, 2.0, 3.0, 4.0]) - 2.0) < 1e-12)
check("실현 베타: BTC 분산 0이면 None", bot.realized_beta([1.0, 2.0, 3.0], [5.0, 5.0, 5.0]) is None)

# 합성 1H 캔들: 코인 = BTC 수익률 ×2(양의 완전 상관·β=2), ETH = -BTC 수익률(음의 완전 상관)
_btc_rets = [((i * 37) % 11 - 5) / 100.0 for i in range(40)]
_btc_c = _mk_1h_candles(_closes_from_returns(_btc_rets, 100.0))
_coin_c = _mk_1h_candles(_closes_from_returns([2.0 * r for r in _btc_rets], 50.0))
_eth_c = _mk_1h_candles(_closes_from_returns([-r for r in _btc_rets], 200.0))

_arc, _arb = bot.aligned_1h_returns(_coin_c, _btc_c)
check("수익률 정렬: 1H 확정 캔들 마감시각(T) 기준 최근 최대 72개 수익률",
      len(_arc) == 40 and len(_arb) == 40 and abs(_arc[0] - 2.0 * _btc_rets[0]) < 1e-12,
      f"{len(_arc)} {_arc[:2]}")

_cb = bot.compute_corr_beta("COIN", _coin_c, _btc_c, _eth_c)
check("compute_corr_beta: BTC r=1.0 · ETH r=-1.0 · β=2.0",
      _cb["btc_corr_1h"] is not None and abs(_cb["btc_corr_1h"] - 1.0) < 1e-9
      and _cb["eth_corr_1h"] is not None and abs(_cb["eth_corr_1h"] + 1.0) < 1e-9
      and _cb["btc_beta_1h"] is not None and abs(_cb["btc_beta_1h"] - 2.0) < 1e-9, str(_cb))

# BTC 자기 자신은 r=1.0 · β=1.0 고정, ETH 상관은 계산
_cb_btc = bot.compute_corr_beta("BTC", _btc_c, _btc_c, _eth_c)
check("compute_corr_beta: BTC 자기 자신 r=1.0 · β=1.0 · ETH r=-1.0",
      _cb_btc["btc_corr_1h"] == 1.0 and _cb_btc["btc_beta_1h"] == 1.0
      and _cb_btc["eth_corr_1h"] is not None and abs(_cb_btc["eth_corr_1h"] + 1.0) < 1e-9, str(_cb_btc))
# ETH 자기 자신은 r=1.0 고정, BTC 상관·베타는 계산
_cb_eth = bot.compute_corr_beta("ETH", _eth_c, _btc_c, _eth_c)
check("compute_corr_beta: ETH 자기 자신 r=1.0 · BTC r=-1.0 · β=-1.0",
      _cb_eth["eth_corr_1h"] == 1.0 and _cb_eth["btc_corr_1h"] is not None and abs(_cb_eth["btc_corr_1h"] + 1.0) < 1e-9
      and _cb_eth["btc_beta_1h"] is not None and abs(_cb_eth["btc_beta_1h"] + 1.0) < 1e-9, str(_cb_eth))

# 공통 길이 24봉 경계: 24개 수익률(25개 종가)은 계산, 23개(24개 종가)는 None
_c25 = _mk_1h_candles(_closes_from_returns(_btc_rets[:24], 50.0))
_c24 = _mk_1h_candles(_closes_from_returns(_btc_rets[:23], 50.0))
_b25 = _mk_1h_candles(_closes_from_returns(_btc_rets[:24], 100.0))
_b24 = _mk_1h_candles(_closes_from_returns(_btc_rets[:23], 100.0))
_cb25 = bot.compute_corr_beta("COIN", _c25, _b25, _b25)
_cb24 = bot.compute_corr_beta("COIN", _c24, _b24, _b24)
check("공통 24수익률 경계: 24개면 계산", _cb25["btc_corr_1h"] is not None and _cb25["btc_beta_1h"] is not None, str(_cb25))
check("공통 24수익률 미만: 23개면 None", _cb24["btc_corr_1h"] is None and _cb24["eth_corr_1h"] is None and _cb24["btc_beta_1h"] is None, str(_cb24))

# 분산 0 처리
_flat = _mk_1h_candles([100.0] * 30)
_cb_flat_bench = bot.compute_corr_beta("COIN", _coin_c, _flat, _flat)
check("BTC 분산 0: 상관·베타 모두 None", _cb_flat_bench["btc_corr_1h"] is None and _cb_flat_bench["btc_beta_1h"] is None, str(_cb_flat_bench))
_cb_flat_coin = bot.compute_corr_beta("COIN", _mk_1h_candles([50.0] * 30), _btc_c, _eth_c)
check("코인 분산 0: 상관은 None · 베타는 0.0", _cb_flat_coin["btc_corr_1h"] is None and _cb_flat_coin["btc_beta_1h"] == 0.0, str(_cb_flat_coin))

# 최대 72봉 윈도우: 앞 27개는 역상관, 뒤 72개는 완전 양상관 → 최근 72개만 써서 r=1.0
_w_rets = [((i * 37) % 11 - 5) / 100.0 for i in range(99)]
_w_coin_rets = [-2.0 * r for r in _w_rets[:27]] + [2.0 * r for r in _w_rets[27:]]
_w_btc = _mk_1h_candles(_closes_from_returns(_w_rets, 100.0))
_w_coin = _mk_1h_candles(_closes_from_returns(_w_coin_rets, 50.0))
_wr, _wb = bot.aligned_1h_returns(_w_coin, _w_btc)
_wcb = bot.compute_corr_beta("COIN", _w_coin, _w_btc, _w_btc)
check("최대 72봉 윈도우: 수익률 72개만 사용", len(_wr) == 72, str(len(_wr)))
check("최대 72봉 윈도우: 최근 72봉 완전 양상관이면 r=1.0", _wcb["btc_corr_1h"] is not None and abs(_wcb["btc_corr_1h"] - 1.0) < 1e-9, str(_wcb))
check("최대 72봉 윈도우: 전체(99개)로 계산하면 r<0.5 (윈도우 적용 확인)",
      bot.pearson_corr(_w_coin_rets, _w_rets) is not None and bot.pearson_corr(_w_coin_rets, _w_rets) < 0.5,
      str(bot.pearson_corr(_w_coin_rets, _w_rets)))

# 마감시각(T)이 다른 캔들은 맞추지 않음
_shifted = _mk_1h_candles(_closes_from_returns(_btc_rets, 50.0), t_shift=500)
_sr, _sb = bot.aligned_1h_returns(_shifted, _btc_c)
check("정렬: 마감시각(T)이 겹치지 않으면 수익률 쌍 없음", _sr == [] and _sb == [], f"{len(_sr)}")
_extra = _coin_c + _mk_1h_candles(_closes_from_returns(_btc_rets, 50.0), t0=1_800_000_000_000)
_er, _eb = bot.aligned_1h_returns(_extra, _btc_c)
check("정렬: 겹치지 않는 추가 캔들은 무시하고 공통 마감시각만 사용", len(_er) == 40, str(len(_er)))

# 상관 강도 라벨 · 한 줄 표시
check("상관 강도 라벨: 강동조/동조/중립/역상관/강역상관/데이터 부족",
      bot.corr_strength_label(0.82) == "강동조" and bot.corr_strength_label(0.4) == "동조"
      and bot.corr_strength_label(0.0) == "중립" and bot.corr_strength_label(-0.4) == "역상관"
      and bot.corr_strength_label(-0.8) == "강역상관" and bot.corr_strength_label(None) == "데이터 부족")

_lbl_long = bot.format_corr_beta_line(0.82, 0.76, 1.35, "long")
check("상관 한 줄(롱): 예시 문구 정확 일치",
      _lbl_long == "BTC r=0.82 (강동조) | ETH r=0.76 | β=1.35 (BTC -5% 시 약 -6.8%)", _lbl_long)
_lbl_short = bot.format_corr_beta_line(0.55, 0.30, 1.20, "short")
check("상관 한 줄(숏): BTC +5% 시 예상 역행 +X%",
      _lbl_short == "BTC r=0.55 (동조) | ETH r=0.30 | β=1.20 (BTC +5% 시 약 +6.0%)", _lbl_short)
_lbl_b0 = bot.format_corr_beta_line(0.10, 0.05, -0.25, "long")
check("상관 한 줄(β<=0 롱): 독립/역행 안내 · 음수/양수 혼동 없음",
      "β=-0.25" in _lbl_b0 and "독립/역행" in _lbl_b0 and "약 -" not in _lbl_b0, _lbl_b0)
_lbl_b0s = bot.format_corr_beta_line(0.10, 0.05, 0.0, "short")
check("상관 한 줄(β<=0 숏): 독립/역행 안내 · BTC +5% 방향 표시",
      "β=0.00" in _lbl_b0s and "독립/역행" in _lbl_b0s and "BTC +5%" in _lbl_b0s and "약 +" not in _lbl_b0s, _lbl_b0s)
_lbl_none = bot.format_corr_beta_line(None, None, None, "long")
check("상관 한 줄: 값 없으면 '-'·데이터 부족",
      "BTC r=- (데이터 부족)" in _lbl_none and "ETH r=-" in _lbl_none and "β=- (데이터 부족)" in _lbl_none, _lbl_none)

# 동일 방향 노출도 집계 (기존 state.json last_notified_coins 구조)
_now = 1_800_000_000.0
_iso_2h_ago = _dt.datetime.fromtimestamp(_now - 7200, tz=_dt.timezone(_dt.timedelta(hours=9))).isoformat(timespec="seconds")
_exp_state = {"last_notified_coins": {
    "LONG:AAA": {"ticker": "AAA", "direction": "long", "epoch": _now - 3600},
    "LONG:BBB": {"ticker": "BBB", "direction": "long", "epoch": _now - 5 * 3600},
    "LONG:CCC": {"ticker": "CCC", "direction": "long", "epoch": _now - 25 * 3600},   # 24h 밖
    "SHORT:DDD": {"ticker": "DDD", "direction": "short", "epoch": _now - 600},
    "EEE": {"notified_at": _iso_2h_ago},   # 레거시 티커 단독 키(방향 없음) = 롱 · epoch 없이 notified_at만
}}
check("노출 집계: 최근 24h 롱 3종(24h 밖 제외·레거시 키 롱 포함)",
      bot.count_same_direction_24h(_exp_state, "long", _now) == 3, str(bot.count_same_direction_24h(_exp_state, "long", _now)))
check("노출 집계: 최근 24h 숏 1종", bot.count_same_direction_24h(_exp_state, "short", _now) == 1)
check("노출 집계: 이번 배치 발송 예정 종목 포함 · 중복 티커는 1종",
      bot.count_same_direction_24h(_exp_state, "long", _now, ["BBB", "FFF"]) == 4
      and bot.count_same_direction_24h(_exp_state, "long", _now, ["AAA"]) == 3)
check("노출 집계: state 비어 있으면 배치 종목 수만큼",
      bot.count_same_direction_24h({}, "long", _now, ["A", "B", "C", "D"]) == 4)
check("노출 경고 문구: 3종은 없음 · 4종부터 경고",
      bot.exposure_warning_text(3) is None and bot.exposure_warning_text(2) is None
      and bot.exposure_warning_text(4) == "⚠️ 동일 방향 노출 주의 (최근 24h 4종)"
      and bot.exposure_warning_text(None) is None)

# 텔레그램 메시지·AI 프롬프트 반영
corr_alert = finish_alert(eval_long())
corr_alert.update({"btc_corr_1h": 0.82, "eth_corr_1h": 0.76, "btc_beta_1h": 1.35})
msg_corr = bot.build_alert_message(corr_alert, "BTC $94,000.00 (-3.00%)")
check("메시지: 🔗 상관노출 한 줄 포함",
      "🔗 상관노출: BTC r=0.82 (강동조) | ETH r=0.76 | β=1.35 (BTC -5% 시 약 -6.8%)" in msg_corr,
      [ln for ln in msg_corr.splitlines() if "상관" in ln])
msg_corr4 = bot.build_alert_message(corr_alert, "BTC $94,000.00 (-3.00%)", same_dir_24h=4)
check("메시지: 동일 방향 3종목 초과 시 경고 1줄",
      "⚠️ 동일 방향 노출 주의 (최근 24h 4종)" in msg_corr4)
msg_corr3 = bot.build_alert_message(corr_alert, "BTC $94,000.00 (-3.00%)", same_dir_24h=3)
check("메시지: 동일 방향 3종목 이하이면 경고 없음", "동일 방향 노출 주의" not in msg_corr3)
check("메시지: 상관 필드 없는 기존 알림은 상관 줄 없음(하위 호환)", "상관노출" not in msg_long and "동일 방향 노출" not in msg_long)
prompt_corr = bot.build_ai_prompt(corr_alert)
check("AI 프롬프트: 상관노출 한 줄 포함",
      "상관노출: BTC r=0.82 (강동조) | ETH r=0.76 | β=1.35 (BTC -5% 시 약 -6.8%)" in prompt_corr)

# 숏 알림 메시지: 방향에 맞춘 β 표시
short_corr = finish_alert(eval_short())
short_corr.update({"btc_corr_1h": 0.55, "eth_corr_1h": None, "btc_beta_1h": 1.20})
msg_short_corr = bot.build_alert_message(short_corr, "BTC $94,000.00 (-3.00%)", same_dir_24h=5)
check("숏 메시지: BTC +5% 시 약 +X% 표시 · 노출 경고 병기",
      "β=1.20 (BTC +5% 시 약 +6.0%)" in msg_short_corr and "⚠️ 동일 방향 노출 주의 (최근 24h 5종)" in msg_short_corr)

# 경고는 경고만 — 필터/판정/차단에 쓰지 않음
import inspect as _inspect
_eval_src = _inspect.getsource(bot.evaluate_candidate) + _inspect.getsource(bot.evaluate_shadow_old)
check("노출 경고는 차단 없음: evaluate_candidate·evaluate_shadow_old에 노출 집계 미사용",
      "count_same_direction_24h" not in _eval_src and "exposure_warning" not in _eval_src and "compute_corr_beta" not in _eval_src)
check("노출 경고: 경고가 붙어도 alert 상태·차단 사유 변화 없음",
      bot.evaluate_candidate("TESTLONG", "A", make_ctx(mark=116.0, chg24=5.0), long_tfs(), None, set(), BASE_CFG, direction="long")["status"] == "alert")

# run_scan 배선 확인 (소스)
check("run_scan: BTC·ETH 벤치마크 캔들 보장", 'for bench in ("BTC", "ETH"):' in src)
check("run_scan: 알림 후보에 compute_corr_beta 적용(캔들 재사용)", "res.update(compute_corr_beta(" in src and "btc_1h_candles = (candles.get(\"BTC\") or {}).get(\"1h\") or []" in src and "eth_1h_candles = (candles.get(\"ETH\") or {}).get(\"1h\") or []" in src)
check("run_scan: 동일 방향 24h 노출 집계 · 메시지에 same_dir_24h 전달",
      'count_same_direction_24h(state, "long", now_epoch, pending_long)' in src
      and 'count_same_direction_24h(state, "short", now_epoch, pending_short)' in src
      and "same_dir_24h=same_dir_24h," in src)
check("run_scan: 상관노출 로그 출력(실작동 검증용)", 'f"[상관노출] {a[\'tag\']} {a[\'ticker\']}: "' in src)

# ============================================================
# 7) HTF EMA200 동조 필터 (1H 확정 종가 vs EMA200 · 추가 API 호출 없음)
# ============================================================
# analyze_tf: 200봉 이상이면 ema200 계산, 미만이면 None
_s200 = _synth_candles(200)
_tf200 = bot.analyze_tf(_s200)
_exp_ema200 = bot.ema_series([c["c"] for c in _s200], 200)[-1]
check("analyze_tf: 200봉이면 ema200 = EMA(200) 마지막 값",
      _tf200 is not None and _tf200.get("ema200") is not None and abs(_tf200["ema200"] - _exp_ema200) < 1e-9,
      str(_tf200 and _tf200.get("ema200")))
check("analyze_tf: 199봉이면 ema200 = None",
      bot.analyze_tf(_synth_candles(199)).get("ema200") is None)
check("analyze_tf: 120봉이면 ema200 = None (ema50은 계산)",
      tf120.get("ema200") is None and tf120.get("ema50") is not None)
_tf260 = bot.analyze_tf(_synth_candles(260))
check("analyze_tf: 260봉이면 ema200·bars·ema50 모두 존재",
      _tf260.get("ema200") is not None and _tf260.get("bars") == 260 and _tf260.get("ema50") is not None)

# 롱: 1H 종가 < EMA200 이면 차단 / ≥ 이면 통과
_tfs = long_tfs()
_tfs["1h"]["ema200"] = 120.0   # close 116 < 120
_r = eval_long(tfs=_tfs)
check("EMA200 롱: 1H 종가 < EMA200이면 차단 '1H EMA200 아래 역추세'",
      _r["status"] != "alert" and _r.get("reject") == "1H EMA200 아래 역추세", str(_r.get("reject")))
_rb = eval_long(tfs=_tfs, track="B")
check("EMA200 롱: 트랙 B도 1H 종가 < EMA200이면 차단",
      _rb["status"] != "alert" and _rb.get("reject") == "1H EMA200 아래 역추세", str(_rb.get("reject")))
_tfs = long_tfs()
_tfs["1h"]["ema200"] = 110.0   # close 116 > 110
_r = eval_long(tfs=_tfs)
check("EMA200 롱: 1H 종가 > EMA200이면 통과", _r["status"] == "alert", str(_r.get("reject")))
_tfs = long_tfs()
_tfs["1h"]["ema200"] = 116.0   # close == EMA200 경계
_r = eval_long(tfs=_tfs)
check("EMA200 롱: 1H 종가 == EMA200 경계는 통과", _r["status"] == "alert", str(_r.get("reject")))
_tfs = long_tfs()
_tfs["1h"]["ema200"] = None
_r = eval_long(tfs=_tfs)
check("EMA200 롱: ema200=None(200봉 미만)은 차단하지 않음", _r["status"] == "alert", str(_r.get("reject")))
check("EMA200 롱: ema200 키 없는 구형 dict도 통과(하위 호환)",
      "ema200" not in long_tfs()["1h"] and eval_long()["status"] == "alert")

# 숏: 1H 종가 > EMA200 이면 차단 / ≤ 이면 통과
_tfs = short_tfs()
_tfs["1h"]["ema200"] = 70.0    # close 80 > 70
_r = eval_short(tfs=_tfs)
check("EMA200 숏: 1H 종가 > EMA200이면 차단 '1H EMA200 위 역추세'",
      _r["status"] != "alert" and _r.get("reject") == "1H EMA200 위 역추세", str(_r.get("reject")))
_ra = eval_short(tfs=_tfs, track="A")
check("EMA200 숏: 트랙 A도 1H 종가 > EMA200이면 차단",
      _ra["status"] != "alert" and _ra.get("reject") == "1H EMA200 위 역추세", str(_ra.get("reject")))
_tfs = short_tfs()
_tfs["1h"]["ema200"] = 90.0    # close 80 < 90
_r = eval_short(tfs=_tfs)
check("EMA200 숏: 1H 종가 < EMA200이면 통과", _r["status"] == "alert", str(_r.get("reject")))
_tfs = short_tfs()
_tfs["1h"]["ema200"] = 80.0    # close == EMA200 경계
_r = eval_short(tfs=_tfs)
check("EMA200 숏: 1H 종가 == EMA200 경계는 통과", _r["status"] == "alert", str(_r.get("reject")))
_tfs = short_tfs()
_tfs["1h"]["ema200"] = None
_r = eval_short(tfs=_tfs)
check("EMA200 숏: ema200=None(200봉 미만)은 차단하지 않음", _r["status"] == "alert", str(_r.get("reject")))
check("EMA200 숏: ema200 키 없는 구형 dict도 통과(하위 호환)",
      "ema200" not in short_tfs()["1h"] and eval_short()["status"] == "alert")

# 1H EMA200 미존재(200봉 미만) 고정 줄 없음 · 존재하면 위/아래 표기
check("HTF EMA200 줄: ema200 없으면 None", bot.format_htf_ema200_line(long_tfs()["1h"]) is None
      and bot.format_htf_ema200_line(None) is None)
check("HTF EMA200 줄: 종가 ≥ EMA200이면 '위'",
      bot.format_htf_ema200_line({**long_tfs()["1h"], "ema200": 110.0}).startswith("HTF 동조 (1H EMA200 위)"))
check("HTF EMA200 줄: 종가 < EMA200이면 '아래'",
      bot.format_htf_ema200_line({**short_tfs()["1h"], "ema200": 90.0}).startswith("HTF 동조 (1H EMA200 아래)"))

# 텔레그램 메시지 · AI 프롬프트 반영
_tfs = long_tfs()
_tfs["1h"]["ema200"] = 110.0
_ema_alert = finish_alert(eval_long(tfs=_tfs))
_msg = bot.build_alert_message(_ema_alert, "BTC $94,000.00 (-3.00%)")
check("메시지: HTF 동조 (1H EMA200 위) 줄 포함",
      "HTF 동조 (1H EMA200 위)" in _msg and "EMA200 $110" in _msg,
      [ln for ln in _msg.splitlines() if "EMA200" in ln])
_prompt = bot.build_ai_prompt(_ema_alert)
check("AI 프롬프트: HTF 동조 (1H EMA200 위) 줄 포함", "HTF 동조 (1H EMA200 위)" in _prompt)
_ts = short_tfs()
_ts["1h"]["ema200"] = 90.0
_ema_short_alert = finish_alert(eval_short(tfs=_ts))
_msg_s = bot.build_alert_message(_ema_short_alert, "BTC $94,000.00 (-3.00%)")
check("숏 메시지: HTF 동조 (1H EMA200 아래) 줄 포함", "HTF 동조 (1H EMA200 아래)" in _msg_s,
      [ln for ln in _msg_s.splitlines() if "EMA200" in ln])
check("메시지: ema200 없는 기존 알림에는 HTF 동조 줄 없음(하위 호환)", "HTF 동조" not in msg_long)
check("AI 프롬프트: ema200 없는 기존 알림에는 HTF 동조 줄 없음(하위 호환)",
      "HTF 동조" not in bot.build_ai_prompt(long_a))

# A/B 그림자(#3·#5)와 분리: EMA200 차단 사유는 그림자 재판정 대상이 아니다
_tfs = long_tfs()
_tfs["1h"]["ema200"] = 120.0
_live_ema = eval_long(tfs=_tfs)
_sh_ema = bot.evaluate_shadow_old("TESTSHADOWEMA", "A", make_ctx(mark=116.0, chg24=5.0), _tfs, None, set(),
                                  BASE_CFG, "long", None, live_res=_live_ema)
check("EMA200 차단은 그림자(#3·#5) 통과로 잡히지 않음", _live_ema.get("reject") == "1H EMA200 아래 역추세" and _sh_ema is None, str(_sh_ema))

# run_scan 제외 건수 집계·요약 로그 배선
check("run_scan: 1H EMA200 역추세 제외 건수(ema200_cut) 집계",
      'ema200_cut = sum(' in src and 'if "1H EMA200" in (r.get("reject") or "") and "역추세" in (r.get("reject") or "")' in src)
check("run_scan: EMA200 집계 요약 로그 상시 출력",
      'f"1H EMA200 동조 필터 제외: {ema200_cut}건 "' in src
      and '1H EMA200 역추세 제외 {ema200_cut}건' in src)
check("run_scan: state 요약에 ema200_cut·롱/숏 건수 저장",
      '"ema200_cut": ema200_cut,' in src and '"ema200_cut_long": ema200_cut_long,' in src and '"ema200_cut_short": ema200_cut_short,' in src)
check("run_scan: 제외 사유 카운트(reject_counter)에 EMA200 사유가 그대로 누적",
      'reject_counter[reason] += 1' in src and 'reason = res.get("reject") or "기타"' in src)

print()
if failures:
    print(f"❌ 실패 {len(failures)}건: " + ", ".join(failures))
    sys.exit(1)
print("✅ 모든 단위 테스트 통과")
