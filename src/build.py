"""构建脚本：把行情、参考特征、研究结论和前端资源打包成一个自包含 HTML。

两个产物：
  platform/anker-platform.html         私人版，内嵌真实持仓，禁止发布
  platform/anker-platform-public.html  公开版，持仓清零，可上传公网

所有功能都在单个 HTML 里：无 CDN、无网络请求、无服务器依赖。
"""
import csv
import json
import os
from math import fsum
from typing import Dict, List, Optional

from . import features, news as newser, research, store

ROOT = store.ROOT
PLATFORM = os.path.join(ROOT, "platform")
OUT_PRIVATE = os.path.join(PLATFORM, "anker-platform.html")
OUT_PUBLIC = os.path.join(PLATFORM, "anker-platform-public.html")
DOCS = os.path.join(ROOT, "docs", "index.html")
DATA_JSON = os.path.join(PLATFORM, "data.json")


def _compact(bars: List[Dict], price_digits: int = 2) -> Dict:
    return {
        "d": [b["date"] for b in bars],
        "o": [round(b["open"], price_digits) for b in bars],
        "h": [round(b["high"], price_digits) for b in bars],
        "l": [round(b["low"], price_digits) for b in bars],
        "c": [round(b["close"], price_digits) for b in bars],
        "v": [int(b["volume"]) for b in bars],
        "t": [round(b["turnover"], 3) for b in bars],
        # 部分备用行情源用 0 表示未提供成交额，不能当成零成交。
        "a": [round(b["amount"], 2) if b["amount"] > 0 else None for b in bars],
    }


def _public_position(position: Dict) -> Dict:
    """公开版：清零股数与成本，保留汇率与 H 价假设，避免泄露真实仓位。"""
    p = json.loads(json.dumps(position))
    p["cash"] = 0
    p["opened"] = None
    for lot in p.get("lots", []):
        lot["shares"] = 0
        lot["cost"] = 0
    p.setdefault("_meta", {})["status"] = "DEMO"
    p["_meta"]["note"] = "公开演示版：持仓已清零。真实持仓只在本地 position.json 中。"
    return p


def _load_trades():
    path = os.path.join(ROOT, "config", "trades.csv")
    if not os.path.exists(path):
        return []
    out = []
    with open(path, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            try:
                out.append({
                    "d": r["日期"], "t": r["时间"], "side": r["方向"],
                    "sh": int(r["股数"]), "px": float(r["成交价"]),
                    "mk": (r.get("市场") or "A").strip(),
                })
            except (KeyError, ValueError):
                continue
    return out


def build(public: bool = False, check: bool = False, docs: bool = False) -> str:
    con = store.connect()
    bars = store.load_bars(con, adj="qfq")
    if not bars:
        raise SystemExit("数据库为空，先跑 ingest")

    hbars = store.load_bars(con, adj="hk", code="00668")
    ibars = store.load_bars(con, adj="idx", code="399006")
    rules = store.load_rules()
    # docs 一律用"已授权公开"的快照，保证本机与 CI 构建字节一致；
    # 其他产物用本地 position.json（不存在时同样回退）。
    published = os.path.join(store.CONFIG_DIR, "position.published.json")
    local = os.path.join(store.CONFIG_DIR, "position.json")
    if docs or not os.path.exists(local):
        position = store.load_json(published)
    else:
        position = store.load_position()
    if public and not docs:
        position = _public_position(position)

    # 先按输出精度圆整，使 Python 参考特征与 JS 读取的压缩行情完全同源（避免边界浮点/四舍五入差异）
    compact_bars = _compact(bars)
    bars_for_feat = [
        {
            "date": compact_bars["d"][i],
            "open": compact_bars["o"][i],
            "high": compact_bars["h"][i],
            "low": compact_bars["l"][i],
            "close": compact_bars["c"][i],
            "volume": compact_bars["v"][i],
            "turnover": compact_bars["t"][i],
        }
        for i in range(len(bars))
    ]
    feat = features.compute(bars_for_feat, rules)
    states = rules["state"]["states"]
    idx = {s: i for i, s in enumerate(states)}
    ref = {
        "state": [idx.get(f["state"], -1) for f in feat],
        "atr": [round(f["atr14"], 3) if f["atr14"] else None for f in feat],
        "rsi": [round(f["rsi14"], 2) if f["rsi14"] else None for f in feat],
    }

    fin = store.load_finance(con)
    val = store.load_valuation(con)
    events = store.load_events(con)
    # 按 A 股交易日对齐创业板指收盘价，缺失则前向填充（保证长度与 bars 一致，零额外复杂度）
    idx_map = {b["date"]: b["close"] for b in ibars}
    idx_aligned: List[Optional[float]] = []
    last_idx = None
    for b in bars:
        if b["date"] in idx_map:
            last_idx = idx_map[b["date"]]
        idx_aligned.append(last_idx)

    news_path = os.path.join(ROOT, "data", "news.json")
    news = {"fetched_at": None, "items": []}
    if os.path.exists(news_path):
        with open(news_path, encoding="utf-8") as f:
            news = json.load(f)

    eps = research.swing_episodes(feat, min_gain=0.20, reversal=0.12, after=40)
    rp = research.ladder_replay(feat, rules, horizon=60)
    regime_stats = research.regime_forward(feat, idx_aligned, rules, horizon=20)
    payload = {
        "meta": {
            "code": "300866",
            "name": "安克创新",
            "start": bars[0]["date"],
            "end": bars[-1]["date"],
            "n": len(bars),
            "version": rules["_meta"]["version"],
            "public": public,
            "h_code": "00668",
            "h_start": hbars[0]["date"] if hbars else None,
            "h_end": hbars[-1]["date"] if hbars else None,
            "idx_code": "399006",
            "idx_name": rules.get("benchmark", {}).get("name", "创业板指"),
        },
        "bars": compact_bars,
        "hbars": _compact(hbars, price_digits=3),
        "idx": {
            "code": "399006",
            "c": [round(x, 2) if x is not None else None for x in idx_aligned],
        },
        "events": events,
        "ref": ref,
        "trades": ([] if (public or docs) else _load_trades()),
        "fin": [{"d": f["date"], "q": f["qdate"], "l": f["label"], "rev": f["revenue"], "np": f["netprofit"],
                 "yr": f["yoy_rev"], "yn": f["yoy_np"], "gm": f["gross_margin"], "roe": f["roe"],
                 "eps": f["eps"], "bps": f["bps"]} for f in fin],
        "val": {
            "d": [v["date"] for v in val],
            "pe": [round(v["pe"], 2) if v["pe"] else None for v in val],
            "ps": [round(v["ps"], 3) if v["ps"] else None for v in val],
        },
        "news": news,
        "defaults": {"rules": rules, "position": position, "newsTags": newser.TAG_RULES},
        "research": {
            "stateForward": research.state_forward(feat, horizon=20),
            "episodes": eps,
            "episodeSummary": {
                "n": len(eps),
                "avg_gain": (fsum(e["gain"] for e in eps) / len(eps)) if eps else 0,
                "avg_days": (fsum(e["days"] for e in eps) / len(eps)) if eps else 0,
                "after20": (fsum(e["after_20d"] for e in eps) / len(eps)) if eps else 0,
                "after40": (fsum(e["after_40d"] for e in eps) / len(eps)) if eps else 0,
                "avg_mdd": (fsum(e["mdd_after"] for e in eps) / len(eps)) if eps else 0,
            },
            "replay": {k: v for k, v in rp.items() if k != "trades"},
            "replayTrades": rp.get("trades", [])[-12:],
            "regimeStats": regime_stats,
        },
    }

    with open(os.path.join(PLATFORM, "template.html"), encoding="utf-8") as f:
        tpl = f.read()
    with open(os.path.join(PLATFORM, "app.js"), encoding="utf-8") as f:
        app = f.read()

    logo_path = os.path.join(PLATFORM, "logo.svg")
    logo = ""
    if os.path.exists(logo_path):
        with open(logo_path, encoding="utf-8") as f:
            logo = f.read().strip()
    tpl = tpl.replace("<!--__LOGO__-->", logo)

    blob = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    blob = blob.replace("</", "<\\/")
    html = tpl.replace("/*__DATA__*/", blob).replace("/*__APP__*/", app)

    out = DOCS if docs else (OUT_PUBLIC if public else OUT_PRIVATE)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    if check:
        if not os.path.exists(out):
            print("✗ %s 不存在，需要 build" % os.path.relpath(out, ROOT))
            raise SystemExit(1)
        with open(out, encoding="utf-8") as f:
            old = f.read()
        if old != html:
            print("✗ %s 与源码不一致，需要重新 build" % os.path.relpath(out, ROOT))
            raise SystemExit(1)
        print("✓ %s 与源码一致" % os.path.relpath(out, ROOT))
        return out

    with open(out, "w", encoding="utf-8") as f:
        f.write(html)
    if not public:
        with open(DATA_JSON, "w", encoding="utf-8") as f:
            f.write(blob)

    print("已生成 %s%s" % (os.path.relpath(out, ROOT),
                           "（发布版，含真实持仓）" if docs else ("（清零版）" if public else "（私人版）")))
    print("  行情 %d 条 ｜ %s → %s" % (len(bars), bars[0]["date"], bars[-1]["date"]))
    print("  数据 %.0f KB ｜ 引擎 %.0f KB ｜ 合计 %.0f KB" % (
        len(blob) / 1024, len(app) / 1024, len(html) / 1024))
    print("  校验基准: %d 天状态 / ATR / RSI ｜ 港股 %d 根 %s 起" % (
        len(ref["state"]), len(hbars), hbars[0]["date"] if hbars else "—"))
    return out


if __name__ == "__main__":
    build()
