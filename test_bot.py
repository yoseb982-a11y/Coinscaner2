#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Coinscaner2 bot.py 단위 테스트 (네트워크 호출 없음).

검증 항목
- 대장 BTC 추세 필터: BTC 하락장 알트 롱 차단 / BTC 완전 약세일 때만 알트 숏 허용(혼조·강세 차단) / BTC 자체 시그널 예외
- 롱 고점 과열 상한: 1H RSI > 70, 4H RSI > 72, 15m RSI > 72, 1H EMA20 이격 > 6%(트랙 B) / 5%(트랙 A) 차단
- 단기 과열·과매도·음수 펀딩비 컷: 롱 15m RSI > 72, 숏 15m·1H RSI < 38, 숏 일간 펀딩비 <= -0.05%
- 저유동성 휩쏘 컷: Hyperliquid 선물 24h 거래대금 $3M 미만 롱·숏 모두 제외 + 유동성 3단계 유지
- 텔레그램 메시지 포맷·로그 감지 패턴([텔레그램 전송 완료], [🟢 롱], [🔴 숏]) 보존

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

print()
if failures:
    print(f"❌ 실패 {len(failures)}건: " + ", ".join(failures))
    sys.exit(1)
print("✅ 모든 단위 테스트 통과")
