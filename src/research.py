"""研究层：不做"预测"，只做三件可验证的事 —— 状态的前瞻收益分布、历史波段复盘、阶梯止盈 vs 死拿。"""
import statistics
from typing import Dict, List, Optional

from .features import hard_stop_pct, trailing_stop_pct


# ---------- 1. 状态 → 未来收益分布 ----------

def state_forward(bars: List[Dict], horizon: int = 20) -> List[Dict]:
    groups: Dict[str, List[float]] = {}
    for i, b in enumerate(bars):
        if i + horizon >= len(bars):
            continue
        st = b.get("state")
        if not st or st == "数据不足":
            continue
        r = bars[i + horizon]["close"] / b["close"] - 1
        groups.setdefault(st, []).append(r)
    out = []
    for st, rs in groups.items():
        rs_sorted = sorted(rs)
        out.append({
            "state": st, "n": len(rs),
            "mean": statistics.mean(rs),
            "median": statistics.median(rs),
            "hit": sum(1 for r in rs if r > 0) / len(rs),
            "p25": rs_sorted[int(len(rs) * 0.25)],
            "p75": rs_sorted[int(len(rs) * 0.75)],
            "best": max(rs), "worst": min(rs),
        })
    out.sort(key=lambda x: x["mean"], reverse=True)
    return out


# ---------- 2. 历史 +20% 波段：如果不卖，后来怎么样了 ----------

def zigzag(bars: List[Dict], reversal: float = 0.12) -> List[Dict]:
    """简易 zigzag 拐点，用于识别历史主升段。"""
    pivots: List[Dict] = []
    if not bars:
        return pivots
    direction = 0
    ext_i, ext_p = 0, bars[0]["close"]
    for i, b in enumerate(bars):
        c = b["close"]
        if direction >= 0:
            if c > ext_p:
                ext_i, ext_p, direction = i, c, 1
            elif c < ext_p * (1 - reversal):
                pivots.append({"type": "H", "i": ext_i, "date": bars[ext_i]["date"], "price": ext_p})
                ext_i, ext_p, direction = i, c, -1
        else:
            if c < ext_p:
                ext_i, ext_p, direction = i, c, -1
            elif c > ext_p * (1 + reversal):
                pivots.append({"type": "L", "i": ext_i, "date": bars[ext_i]["date"], "price": ext_p})
                ext_i, ext_p, direction = i, c, 1
    pivots.append({"type": "H" if direction >= 0 else "L", "i": ext_i,
                   "date": bars[ext_i]["date"], "price": ext_p})
    return pivots


def swing_episodes(bars: List[Dict], min_gain: float = 0.20, reversal: float = 0.12,
                   after: int = 40) -> List[Dict]:
    piv = zigzag(bars, reversal)
    out = []
    for a, b in zip(piv, piv[1:]):
        if a["type"] != "L" or b["type"] != "H":
            continue
        gain = b["price"] / a["price"] - 1
        if gain < min_gain:
            continue
        j0, j1 = a["i"], b["i"]
        post = bars[j1 + 1: j1 + 1 + after]
        if not post:
            continue
        mdd = 0.0
        peak = b["price"]
        for x in post:
            peak = max(peak, x["high"])
            mdd = min(mdd, x["close"] / peak - 1)
        out.append({
            "start": a["date"], "end": b["date"], "days": j1 - j0,
            "gain": gain, "entry": a["price"], "peak": b["price"],
            "after_20d": post[min(20, len(post) - 1)]["close"] / b["price"] - 1,
            "after_40d": post[-1]["close"] / b["price"] - 1,
            "mdd_after": mdd,
        })
    return out


# ---------- 3. 阶梯止盈 vs 死拿 ----------

def entry_signals(bars: List[Dict], below_days: int = 5) -> List[int]:
    """回调转强：连续 >=5 日在 MA20 下方后重新站上，且 MA60 向上。"""
    sig = []
    for i, b in enumerate(bars):
        if i < 65 or not b.get("ma20") or not b.get("ma60"):
            continue
        prev = bars[i - 1]
        if prev.get("ma20") is None:
            continue
        crossed = prev["close"] <= prev["ma20"] and b["close"] > b["ma20"]
        if not crossed:
            continue
        below = all(bars[k]["close"] <= (bars[k].get("ma20") or 0) for k in range(i - below_days, i))
        ma60_up = bars[i].get("dist_ma60") is not None and b["ma60"] > bars[i - 10]["ma60"] if bars[i - 10].get("ma60") else False
        if below and ma60_up and b["close"] > b["ma60"]:
            sig.append(i)
    return sig


def _simulate(bars: List[Dict], i: int, cfg: Dict, horizon: int = 60) -> Dict:
    entry = bars[i]["close"]
    stop_pct = trailing_stop_pct(bars[i], cfg)
    hard = entry * (1 - hard_stop_pct(bars[i], cfg))
    levels = [dict(lv) for lv in cfg["swing"]["ladder"]]
    for lv in levels:
        lv["price"] = entry * (1 + lv["gain_pct"])
        lv["done"] = False
    pos, realized, peak = 1.0, 0.0, entry
    max_gain = 0.0
    reason = "到期"
    end_i = min(i + horizon, len(bars) - 1)
    for j in range(i + 1, end_i + 1):
        b = bars[j]
        peak = max(peak, b["high"])
        max_gain = max(max_gain, b["high"] / entry - 1)
        for lv in levels:
            if not lv["done"] and b["high"] >= lv["price"]:
                frac = min(lv["sell_fraction"], pos)
                realized += frac * (lv["price"] / entry - 1)
                pos -= frac
                lv["done"] = True
        if pos <= 1e-9:
            reason = "阶梯全兑现"
            break
        trail = peak * (1 - stop_pct)
        if b["close"] <= trail:
            realized += pos * (b["close"] / entry - 1)
            pos = 0.0
            reason = "移动止损"
            break
        if b["close"] <= hard:
            realized += pos * (b["close"] / entry - 1)
            pos = 0.0
            reason = "硬止损"
            break
    if pos > 1e-9:
        realized += pos * (bars[end_i]["close"] / entry - 1)
    hold = bars[end_i]["close"] / entry - 1
    return {"entry_date": bars[i]["date"], "entry": entry, "exit_date": bars[end_i]["date"],
            "ladder": realized, "hold": hold, "max_gain": max_gain,
            "capture": (realized / max_gain) if max_gain > 0.03 else None,
            "round_trip": 1 if (max_gain >= 0.10 and realized <= 0) else 0,
            "round_trip_hold": 1 if (max_gain >= 0.10 and hold <= 0) else 0,
            "reason": reason}


def ladder_replay(bars: List[Dict], cfg: Dict, horizon: int = 60) -> Dict:
    sigs = entry_signals(bars)
    trades = []
    last_j = -1
    for i in sigs:
        if i <= last_j:  # 不重叠
            continue
        trades.append(_simulate(bars, i, cfg, horizon))
        last_j = i + horizon // 2
    if not trades:
        return {"n": 0, "trades": []}
    lad = [t["ladder"] for t in trades]
    hold = [t["hold"] for t in trades]
    caps = [t["capture"] for t in trades if t["capture"] is not None]
    return {
        "n": len(trades),
        "horizon": horizon,
        "ladder_mean": statistics.mean(lad),
        "hold_mean": statistics.mean(hold),
        "ladder_median": statistics.median(lad),
        "hold_median": statistics.median(hold),
        "ladder_win": sum(1 for x in lad if x > 0) / len(lad),
        "hold_win": sum(1 for x in hold if x > 0) / len(hold),
        "avg_max_gain": statistics.mean([t["max_gain"] for t in trades]),
        "avg_capture": statistics.mean(caps) if caps else None,
        "round_trip_ladder": sum(t["round_trip"] for t in trades) / len(trades),
        "round_trip_hold": sum(t["round_trip_hold"] for t in trades) / len(trades),
        "ladder_min": min(lad), "hold_min": min(hold),
        "trades": trades,
    }


def regime_forward(bars: List[Dict], idx_closes: List[Optional[float]], cfg: Dict,
                   horizon: int = 20) -> Dict:
    """检验'大盘急涨 + 个股放量'历史样本的真实后市表现，用于回答牛市放量时该卖还是该等。"""
    rg = cfg.get("regime") or {}
    surge_days = int(rg.get("index_surge_days", 5))
    surge_pct = float(rg.get("index_surge_pct", 0.05))
    vol_days = int(rg.get("vol_ma_days", 20))
    vol_ratio_min = float(rg.get("stock_vol_ratio_min", 1.5))

    if not bars or len(idx_closes) != len(bars):
        return {"n": 0}
    vols = [b["volume"] for b in bars]
    events = []
    start = max(vol_days, surge_days)
    for i in range(start, len(bars) - horizon):
        ic0, ic1 = idx_closes[i - surge_days], idx_closes[i]
        if not ic0 or not ic1:
            continue
        idx_ret = ic1 / ic0 - 1
        avg_v = sum(vols[i - vol_days:i]) / vol_days
        vr = vols[i] / avg_v if avg_v > 0 else 0
        chg = bars[i]["close"] / bars[i - 1]["close"] - 1
        if idx_ret >= surge_pct and vr >= vol_ratio_min and chg > 0:
            r5 = bars[i + 5]["close"] / bars[i]["close"] - 1 if i + 5 < len(bars) else None
            r10 = bars[i + 10]["close"] / bars[i]["close"] - 1 if i + 10 < len(bars) else None
            r20 = bars[i + horizon]["close"] / bars[i]["close"] - 1
            mdd10 = min(bars[j]["low"] / bars[i]["close"] - 1 for j in range(i + 1, min(i + 11, len(bars))))
            events.append({
                "date": bars[i]["date"],
                "state": bars[i].get("state", ""),
                "idx_ret": idx_ret,
                "vol_ratio": vr,
                "chg": chg,
                "r5": r5,
                "r10": r10,
                "r20": r20,
                "mdd10": mdd10,
            })
    if not events:
        return {"n": 0, "events": []}
    r5s = [e["r5"] for e in events if e["r5"] is not None]
    r20s = [e["r20"] for e in events]
    mdds = [e["mdd10"] for e in events]
    return {
        "n": len(events),
        "r5_mean": statistics.mean(r5s) if r5s else 0,
        "r5_win": (sum(1 for x in r5s if x > 0) / len(r5s)) if r5s else 0,
        "r20_mean": statistics.mean(r20s),
        "r20_median": statistics.median(r20s),
        "r20_win": sum(1 for x in r20s if x > 0) / len(r20s),
        "mdd10_mean": statistics.mean(mdds),
        "events": events[-8:],
    }
