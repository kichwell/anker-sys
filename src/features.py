"""特征层：技术指标、状态分类、筹码/成交量分布。全部纯 Python 实现，只依赖标准库。"""
import math
from typing import Dict, List, Optional


# ---------- 基础指标 ----------

def sma(values: List[float], i: int, n: int) -> Optional[float]:
    if i + 1 < n:
        return None
    return sum(values[i - n + 1:i + 1]) / n


def wilder(values: List[float], n: int) -> List[Optional[float]]:
    """Wilder 平滑（ATR / RSI 通用）。前 n 个为 None。"""
    out: List[Optional[float]] = [None] * len(values)
    if len(values) < n:
        return out
    seed = sum(values[:n]) / n
    out[n - 1] = seed
    for i in range(n, len(values)):
        out[i] = (out[i - 1] * (n - 1) + values[i]) / n
    return out


def true_ranges(bars: List[Dict]) -> List[float]:
    trs = [bars[0]["high"] - bars[0]["low"]]
    for i in range(1, len(bars)):
        b, p = bars[i], bars[i - 1]
        trs.append(max(b["high"] - b["low"], abs(b["high"] - p["close"]), abs(b["low"] - p["close"])))
    return trs


def rsi(closes: List[float], n: int = 14) -> List[Optional[float]]:
    gains, losses = [0.0], [0.0]
    for i in range(1, len(closes)):
        d = closes[i] - closes[i - 1]
        gains.append(max(d, 0.0))
        losses.append(max(-d, 0.0))
    avg_g = wilder(gains, n)
    avg_l = wilder(losses, n)
    out: List[Optional[float]] = [None] * len(closes)
    for i in range(len(closes)):
        if avg_g[i] is None:
            continue
        if avg_l[i] == 0:
            out[i] = 100.0
        else:
            rs = avg_g[i] / avg_l[i]
            out[i] = 100 - 100 / (1 + rs)
    return out


def volume_profile(bars: List[Dict], lookback: int = 250, bins: int = 40) -> Dict:
    """用成交量分布近似筹码分布：价格密集区 = 真实供需区。"""
    window = bars[-lookback:]
    if len(window) < 20:
        return {"zones": [], "above_ratio": None}
    lo = min(b["low"] for b in window)
    hi = max(b["high"] for b in window)
    if hi <= lo:
        return {"zones": [], "above_ratio": None}
    step = (hi - lo) / bins
    acc = [0.0] * bins
    total = 0.0
    for b in window:
        tp = (b["high"] + b["low"] + b["close"]) / 3.0
        idx = min(int((tp - lo) / step), bins - 1)
        acc[idx] += b["volume"]
        total += b["volume"]
    # 找局部峰值，再向两侧扩展到半峰宽，得到有意义的成交密集区
    mean_bin = total / bins if bins else 0
    peaks = [i for i in range(1, bins - 1) if acc[i] >= acc[i - 1] and acc[i] >= acc[i + 1] and acc[i] > mean_bin]
    peaks.sort(key=lambda i: acc[i], reverse=True)
    chosen: List[int] = []
    for i in peaks:
        if all(abs(i - j) >= 3 for j in chosen):
            chosen.append(i)
        if len(chosen) == 3:
            break
    zones_raw = []
    for i in chosen:
        half = acc[i] * 0.5
        l = i
        while l - 1 >= 0 and acc[l - 1] >= half:
            l -= 1
        r = i
        while r + 1 < bins and acc[r + 1] >= half:
            r += 1
        zones_raw.append((l, r, sum(acc[l:r + 1]) / total if total else 0))
    zones_raw.sort(key=lambda z: z[2], reverse=True)
    final = []
    for l, r, share in zones_raw:  # 去重叠，保留占比更大的区间
        if any(not (r < a or l > b) for a, b, _ in final):
            continue
        final.append((l, r, share))
    zones = [{"low": round(lo + l * step, 2), "high": round(lo + (r + 1) * step, 2),
              "vol_share": share} for l, r, share in final]
    close = bars[-1]["close"]
    above = sum(v for k, v in enumerate(acc) if lo + (k + 0.5) * step > close)
    return {"zones": zones[:3], "above_ratio": above / total if total else None}


# ---------- 状态分类 ----------

def classify_state(rec: Dict, cfg: Dict) -> str:
    p = cfg["state"]["params"]
    c, ma20, ma60 = rec["close"], rec["ma20"], rec["ma60"]
    if ma20 is None or ma60 is None or rec["rsi14"] is None:
        return "数据不足"
    dd = rec["dd60"]
    slope = rec.get("slope20")
    slope = 0.0 if slope is None else slope
    if rec["rsi14"] <= p["oversold_rsi"] or (dd <= p["oversold_dd"] and c < ma20):
        return "超跌"
    if c < ma60 and dd <= p["breakdown_dd"]:
        return "破位下行"
    if c > ma20 > ma60 and slope >= p["trend_slope_min"] and dd > -0.10:
        return "趋势上行"
    if c > ma60 and p["pullback_dd_min"] <= dd <= p["pullback_dd_max"]:
        return "趋势内回调"
    if dd > p["high_range_dd"]:
        return "高位震荡"
    return "区间震荡"


STATE_BIAS = {
    # 状态 -> (是否允许加仓, 是否要求减仓, 一句话解释)
    "趋势上行": (False, False, "趋势健康但位置不低，不追高，只持有"),
    "趋势内回调": (True, False, "趋势未破的回调，是唯一值得加仓的位置"),
    "高位震荡": (False, False, "区间上沿，持有不动，等方向"),
    "区间震荡": (False, False, "无趋势，不新增，靠时间止损淘汰"),
    "破位下行": (False, True, "已跌破 60 日线且回撤超 15%，底仓不动，波段仓只在硬止损触发时离场"),
    "超跌": (True, False, "情绪极端，可用现金分批接，但只做反弹不做趋势"),
    "数据不足": (False, False, "数据不够，不做判断"),
}


# ---------- 主计算 ----------

def compute(bars: List[Dict], cfg: Dict, profile_lookback: int = 250) -> List[Dict]:
    closes = [b["close"] for b in bars]
    atr_series = wilder(true_ranges(bars), 14)
    rsi_series = rsi(closes, 14)
    out: List[Dict] = []

    for i, b in enumerate(bars):
        rec = dict(b)
        rec["ma5"] = sma(closes, i, 5)
        rec["ma20"] = sma(closes, i, 20)
        rec["ma60"] = sma(closes, i, 60)
        rec["ma120"] = sma(closes, i, 120)
        rec["atr14"] = atr_series[i]
        rec["atr_pct"] = (atr_series[i] / b["close"]) if atr_series[i] else None
        rec["rsi14"] = rsi_series[i]

        window60 = bars[max(0, i - 59):i + 1]
        rec["high60"] = max(x["high"] for x in window60)
        rec["low60"] = min(x["low"] for x in window60)
        rec["dd60"] = b["close"] / rec["high60"] - 1
        window250 = bars[max(0, i - 249):i + 1]
        rec["high250"] = max(x["high"] for x in window250)
        rec["dd250"] = b["close"] / rec["high250"] - 1

        if rec["ma20"]:
            rec["dist_ma20"] = b["close"] / rec["ma20"] - 1
            k = cfg["state"]["params"]["trend_slope_days"]
            if i - k >= 0:
                past = sma(closes, i - k, 20)
                rec["slope20"] = (rec["ma20"] / past - 1) if past else None
            else:
                rec["slope20"] = None
        else:
            rec["dist_ma20"] = None
            rec["slope20"] = None

        if rec["ma60"]:
            rec["dist_ma60"] = b["close"] / rec["ma60"] - 1
        else:
            rec["dist_ma60"] = None

        # 换手率历史分位（衡量情绪/关注度）
        turns = sorted(x["turnover"] for x in window250)
        rec["turnover_pct_rank"] = (
            sum(1 for t in turns if t <= b["turnover"]) / len(turns) if turns else None
        )
        # 20 日年化波动
        if i >= 20:
            rets = [math.log(closes[j] / closes[j - 1]) for j in range(i - 19, i + 1)]
            m = sum(rets) / len(rets)
            var = sum((r - m) ** 2 for r in rets) / (len(rets) - 1)
            rec["vol20_ann"] = math.sqrt(var) * math.sqrt(244)
        else:
            rec["vol20_ann"] = None

        rec["state"] = classify_state(rec, cfg)
        out.append(rec)

    # 筹码分布只对最后一根算，避免全量 O(n^2)
    if out:
        out[-1]["profile"] = volume_profile(bars[-profile_lookback:], profile_lookback)
    return out


def trailing_stop_pct(rec: Dict, cfg: Dict) -> float:
    """移动止损幅度：固定比例与 ATR 倍数取大，避免被日内噪声打掉。"""
    t = cfg["swing"]["trail"]
    atr_pct = rec.get("atr_pct") or 0.0
    return max(t["pct_min"], t["atr_mult"] * atr_pct)


def hard_stop_pct(rec: Dict, cfg: Dict) -> float:
    """建仓止损：同样按波动率定标。1.7 倍 ATR 会被噪声打掉，2 倍是下限。"""
    s = cfg["swing"]
    atr_pct = rec.get("atr_pct") or 0.0
    return max(s["hard_stop_pct"], s.get("hard_stop_atr_mult", 2.0) * atr_pct)
