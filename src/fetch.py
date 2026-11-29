"""抓取 H 股行情与汇率。仅在更新数据时手动运行，运行时不依赖网络。

    python3 -m src.cli fetch

数据源：
  行情  https://push2his.eastmoney.com  （东财港股日线，前复权）
  汇率  https://open.er-api.com         （USD 交叉：HKD/CNY = CNY/USD ÷ HKD/USD）
"""
import json
import os
import urllib.request
from typing import Dict, List, Optional, Tuple

from . import store

A_CODE = "300866"
HK_CODE = "00668"
UA = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)",
    "Referer": "https://quote.eastmoney.com/",
}


def _get(url: str, timeout: int = 20) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def fetch_a_kline(beg: str = "20200801", end: str = "20500101") -> Tuple[List[Dict], Dict]:
    url = (
        "https://push2his.eastmoney.com/api/qt/stock/kline/get"
        "?secid=0.%s&fields1=f1,f2,f3,f4,f5,f6"
        "&fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61"
        "&klt=101&fqt=1&beg=%s&end=%s" % (A_CODE, beg, end)
    )
    payload = json.loads(_get(url))
    data = payload.get("data") or {}
    rows = []
    for line in data.get("klines", []):
        p = line.split(",")
        rows.append({
            "date": p[0], "open": float(p[1]), "close": float(p[2]),
            "high": float(p[3]), "low": float(p[4]), "volume": float(p[5]),
            "amount": float(p[6]), "turnover": float(p[10]),
        })
    return rows, {"code": data.get("code"), "name": data.get("name")}


def consistency(new_rows: List[Dict], old_rows: List[Dict]) -> Tuple[int, int, float]:
    """对比新旧重叠区间：返回 (重叠天数, 不一致天数, 最大绝对差)。"""
    old = {r["date"]: r["close"] for r in old_rows}
    overlap = diff = 0
    worst = 0.0
    for r in new_rows:
        c = old.get(r["date"])
        if c is None:
            continue
        overlap += 1
        d = abs(c - r["close"])
        worst = max(worst, d)
        if d > 0.02:
            diff += 1
    return overlap, diff, worst


def fetch_hk_kline(beg: str = "20260701", end: str = "20500101") -> Tuple[List[Dict], Dict]:
    url = (
        "https://push2his.eastmoney.com/api/qt/stock/kline/get"
        "?secid=116.%s&fields1=f1,f2,f3,f4,f5,f6"
        "&fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61"
        "&klt=101&fqt=1&beg=%s&end=%s" % (HK_CODE, beg, end)
    )
    payload = json.loads(_get(url))
    data = payload.get("data") or {}
    rows = []
    for line in data.get("klines", []):
        p = line.split(",")
        rows.append({
            "date": p[0],
            "open": float(p[1]),
            "close": float(p[2]),
            "high": float(p[3]),
            "low": float(p[4]),
            "volume": float(p[5]),
            "amount": float(p[6]),
            "turnover": float(p[10]),
        })
    meta = {"code": data.get("code"), "name": data.get("name"), "source": "eastmoney"}
    return rows, meta


def fetch_valuation(code: str = "300866") -> List[Dict]:
    """东财估值明细：日频 PE_TTM / PS_TTM / PB_MRQ。"""
    rows, page = [], 1
    while True:
        url = ("https://datacenter-web.eastmoney.com/api/data/v1/get"
               "?reportName=RPT_VALUEANALYSIS_DET&columns=SECURITY_CODE,TRADE_DATE,PE_TTM,PS_TTM,PB_MRQ,CLOSE_PRICE"
               "&filter=(SECURITY_CODE%%3D%%22%s%%22)&pageNumber=%d&pageSize=500"
               "&sortColumns=TRADE_DATE&sortTypes=1" % (code, page))
        d = json.loads(_get(url).decode("utf-8", "ignore"))
        data = (d.get("result") or {}).get("data") or []
        if not data:
            break
        for it in data:
            rows.append({
                "date": (it.get("TRADE_DATE") or "")[:10],
                "pe": it.get("PE_TTM"),
                "ps": it.get("PS_TTM"),
                "pb": it.get("PB_MRQ"),
                "close": it.get("CLOSE_PRICE"),
            })
        if page >= (d.get("result") or {}).get("pages", 1):
            break
        page += 1
    rows.sort(key=lambda r: r["date"])
    return rows


def fetch_fx() -> Dict:
    d = json.loads(_get("https://open.er-api.com/v6/latest/USD"))
    r = d["rates"]
    return {
        "HKDCNY": round(r["CNY"] / r["HKD"], 4),
        "USDCNY": round(r["CNY"], 4),
        "USDHKD": round(r["HKD"], 4),
        "as_of": d.get("time_last_update_utc", ""),
    }


def write_raw(rows: List[Dict], path: str) -> None:
    """存成与 A 股同格式的 CSV，便于人工核对与重建。"""
    header = "日期,开盘,收盘,最高,最低,成交量(手),成交额(元),振幅(%),涨跌幅(%),涨跌额(元),换手率(%)\n"
    prev = None
    lines = [header]
    for r in rows:
        r["high"] = max(r["high"], r["open"], r["close"])
        r["low"] = min(r["low"], r["open"], r["close"])
        chg = (r["close"] / prev - 1) * 100 if prev else 0.0
        amp = (r["high"] - r["low"]) / prev * 100 if prev else 0.0
        lines.append("%s,%.3f,%.3f,%.3f,%.3f,%.0f,%.2f,%.2f,%.2f,%.3f,%.2f\n" % (
            r["date"], r["open"], r["close"], r["high"], r["low"],
            r["volume"], r["amount"], amp, chg, r["close"] - (prev or r["close"]), r["turnover"]))
        prev = r["close"]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8-sig") as f:
        f.writelines(lines)


def main() -> int:
    con = store.connect()
    # A 股：与本地重叠区间做一致性校验，避免两套前复权基准拼接出跳空
    a_rows, a_meta = fetch_a_kline()
    old_a = store.load_bars(con, adj="qfq", code=A_CODE)
    if not a_rows:
        print("✗ 未取到 A 股数据")
        return 1
    overlap, diff, worst = consistency(a_rows, old_a)
    print("A 股 %s ｜ %d 根 ｜ %s → %s ｜ 最新 %.2f" % (
        a_meta.get("name"), len(a_rows), a_rows[0]["date"], a_rows[-1]["date"], a_rows[-1]["close"]))
    print("  重叠 %d 天 ｜ 不一致 %d 天 ｜ 最大差 %.4f" % (overlap, diff, worst))
    if overlap and diff / overlap > 0.01:
        print("  ✗ 与本地前复权基准差异过大，已跳过写入（避免拼出跳空）")
    else:
        store.upsert_bars(con, a_rows, adj="qfq", code=A_CODE)
        write_raw(a_rows, os.path.join(store.ROOT, "data", "raw", "anker_300866_daily_qfq.csv"))
        print("  ✓ A 股入库 %d 条，原始 CSV 已同步" % len(a_rows))

    rows, meta = fetch_hk_kline()
    if not rows:
        print("✗ 未取到港股数据")
        return 1
    print("港股 %s %s ｜ %d 根 ｜ %s → %s ｜ 最新 %.2f HKD" % (
        meta.get("code"), meta.get("name"), len(rows),
        rows[0]["date"], rows[-1]["date"], rows[-1]["close"]))

    n = store.upsert_bars(con, rows, adj="hk", code=HK_CODE)
    path = os.path.join(store.ROOT, "data", "raw", "anker_00668_daily_hk.csv")
    write_raw(rows, path)
    print("✓ 入库 %d 条 → data/raw/%s" % (n, os.path.basename(path)))

    val = fetch_valuation()
    if val:
        val_path = os.path.join(store.ROOT, "data", "raw", "anker_300866_valuation.csv")
        with open(val_path, "w", encoding="utf-8-sig") as f:
            f.write("日期,PE_TTM,PS_TTM,PB_MRQ,收盘\n")
            for r in val:
                f.write("%s,%s,%s,%s,%s\n" % (r["date"], r["pe"], r["ps"], r["pb"], r["close"]))
        n = store.upsert_valuation(con, val)
        print("估值 %d 条 ｜ %s → %s ｜ PE %.1f ｜ PS %.2f" % (
            n, val[0]["date"], val[-1]["date"], val[-1]["pe"] or 0, val[-1]["ps"] or 0))
    else:
        print("⚠ 未取到估值数据")

    fx = fetch_fx()
    print("汇率 HKD/CNY = %.4f ｜ USD/CNY = %.4f ｜ %s" % (
        fx["HKDCNY"], fx["USDCNY"], fx["as_of"]))

    pos = store.load_position()
    if abs(pos.get("fx", 0) - fx["HKDCNY"]) > 1e-6:
        print("⚠ 持仓里的汇率是 %s，市场参考价是 %s —— 请在【持仓】页确认后用真实结算汇率"
              % (pos.get("fx"), fx["HKDCNY"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
