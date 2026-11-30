"""抓取 A/H 行情、创业板指、估值、事件日历与汇率。仅在更新数据时手动运行，运行时不依赖网络。

    python3 -m src.cli fetch

数据源：
  行情/指数  https://push2his.eastmoney.com（失败时回退 web.ifzq.gtimg.cn）
  估值/事件  https://datacenter-web.eastmoney.com
  汇率       https://open.er-api.com（USD 交叉：HKD/CNY = CNY/USD ÷ HKD/USD）
"""
import csv
import json
import os
import urllib.request
from typing import Dict, List, Optional, Tuple

from . import store

A_CODE = "300866"
HK_CODE = "00668"
IDX_CODE = "399006"
UA = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)",
    "Referer": "https://quote.eastmoney.com/",
}


def _get(url: str, timeout: int = 20) -> bytes:
    headers = dict(UA)
    if "gtimg.cn" in url:
        headers["Referer"] = "https://gu.qq.com/"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _fetch_tx_kline(tx_code: str, beg_date: str = "2020-08-01", end_date: str = "2050-12-31",
                    prefer_qfq: bool = True) -> List[Dict]:
    """腾讯日线接口兜底（按年份分段避免单次条数上限）。"""
    y0 = int(beg_date[:4])
    y1 = min(int(end_date[:4]), 2050)
    # 最多按 3 年分段，避免单次请求被截断
    spans = []
    cur = y0
    while cur <= y1:
        nxt = min(cur + 2, y1)
        b = beg_date if cur == y0 else "%d-01-01" % cur
        e = end_date if nxt == y1 else "%d-12-31" % nxt
        spans.append((b, e))
        cur = nxt + 1
    by_date: Dict[str, Dict] = {}
    for b, e in spans:
        url = ("https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
               "?param=%s,day,%s,%s,2000,qfq" % (tx_code, b, e))
        d = json.loads(_get(url).decode("utf-8", "ignore"))
        node = (d.get("data") or {}).get(tx_code) or {}
        arr = (node.get("qfqday") if prefer_qfq else None) or node.get("day") or []
        for p in arr:
            if len(p) < 6:
                continue
            by_date[p[0]] = {
                "date": p[0],
                "open": float(p[1]),
                "close": float(p[2]),
                "high": float(p[3]),
                "low": float(p[4]),
                "volume": float(p[5]),
                "amount": 0.0,
                "turnover": 0.0,
            }
    return [by_date[k] for k in sorted(by_date)]


def fetch_a_kline(beg: str = "20200801", end: str = "20500101") -> Tuple[List[Dict], Dict]:
    url = (
        "https://push2his.eastmoney.com/api/qt/stock/kline/get"
        "?secid=0.%s&fields1=f1,f2,f3,f4,f5,f6"
        "&fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61"
        "&klt=101&fqt=1&beg=%s&end=%s" % (A_CODE, beg, end)
    )
    try:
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
        if rows:
            return rows, {"code": data.get("code"), "name": data.get("name"), "source": "eastmoney"}
    except Exception:
        pass
    try:
        rows = _fetch_tx_kline("sz" + A_CODE, "%s-%s-%s" % (beg[:4], beg[4:6], beg[6:8]), prefer_qfq=True)
        if rows:
            return rows, {"code": A_CODE, "name": "安克创新", "source": "tencent"}
    except Exception:
        pass
    # 新浪历史日线兜底（无复权差异仅用于近期增量）
    url_sina = ("https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
                "CN_MarketData.getKLineData?symbol=sz%s&scale=240&ma=no&datalen=200" % A_CODE)
    arr = json.loads(_get(url_sina).decode("utf-8", "ignore"))
    rows = [{
        "date": r["day"], "open": float(r["open"]), "close": float(r["close"]),
        "high": float(r["high"]), "low": float(r["low"]),
        "volume": float(r["volume"]) / 100.0, "amount": 0.0, "turnover": 0.0,
    } for r in arr]
    return rows, {"code": A_CODE, "name": "安克创新", "source": "sina"}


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
    try:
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
        if rows:
            return rows, {"code": data.get("code"), "name": data.get("name"), "source": "eastmoney"}
    except Exception:
        pass
    try:
        rows = _fetch_tx_kline("hk" + HK_CODE, "%s-%s-%s" % (beg[:4], beg[4:6], beg[6:8]), prefer_qfq=False)
        if rows:
            return rows, {"code": HK_CODE, "name": "安克创新", "source": "tencent"}
    except Exception:
        pass
    return [], {"code": HK_CODE, "name": "安克创新", "source": "none"}


def fetch_idx_kline(beg: str = "20200801", end: str = "20500101") -> Tuple[List[Dict], Dict]:
    """抓取创业板指（399006）日线，用于 40 日时间止损与市场环境滤网。"""
    url = (
        "https://push2his.eastmoney.com/api/qt/stock/kline/get"
        "?secid=0.%s&fields1=f1,f2,f3,f4,f5,f6"
        "&fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61"
        "&klt=101&fqt=1&beg=%s&end=%s" % (IDX_CODE, beg, end)
    )
    try:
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
        if rows:
            return rows, {"code": data.get("code"), "name": data.get("name"), "source": "eastmoney"}
    except Exception:
        pass
    try:
        rows = _fetch_tx_kline("sz" + IDX_CODE, "%s-%s-%s" % (beg[:4], beg[4:6], beg[6:8]), prefer_qfq=False)
        if rows:
            return rows, {"code": IDX_CODE, "name": "创业板指", "source": "tencent"}
    except Exception:
        pass
    url_sina = ("https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
                "CN_MarketData.getKLineData?symbol=sz%s&scale=240&ma=no&datalen=200" % IDX_CODE)
    arr = json.loads(_get(url_sina).decode("utf-8", "ignore"))
    rows = [{
        "date": r["day"], "open": float(r["open"]), "close": float(r["close"]),
        "high": float(r["high"]), "low": float(r["low"]),
        "volume": float(r["volume"]), "amount": 0.0, "turnover": 0.0,
    } for r in arr]
    return rows, {"code": IDX_CODE, "name": "创业板指", "source": "sina"}


def fetch_events(code: str = A_CODE) -> List[Dict]:
    """东财预约披露/实际披露财报日历，用于财报静默期规则。"""
    report_map = {"1": "一季报", "2": "中报", "3": "三季报", "4": "年报"}
    url = (
        "https://datacenter-web.eastmoney.com/api/data/v1/get"
        "?reportName=RPT_PUBLIC_BS_APPOIN"
        "&columns=SECURITY_CODE,REPORT_TYPE,REPORT_DATE,FIRST_APPOINT_DATE,ACTUAL_PUBLISH_DATE"
        "&filter=(SECURITY_CODE%%3D%%22%s%%22)&pageNumber=1&pageSize=40"
        "&sortColumns=REPORT_DATE&sortTypes=-1" % code
    )
    d = json.loads(_get(url).decode("utf-8", "ignore"))
    out: List[Dict] = []
    seen = set()
    for it in ((d.get("result") or {}).get("data") or []):
        pub = (it.get("ACTUAL_PUBLISH_DATE") or it.get("FIRST_APPOINT_DATE") or "")[:10]
        if not pub:
            continue
        rdate = (it.get("REPORT_DATE") or "")[:10]
        rtype = report_map.get(str(it.get("REPORT_TYPE") or ""), "财报")
        year = rdate[:4] if rdate else pub[:4]
        title = "%s %s" % (year, rtype)
        key = (pub, title)
        if key in seen:
            continue
        seen.add(key)
        note = "实际披露" if it.get("ACTUAL_PUBLISH_DATE") else "预约披露"
        out.append({"date": pub, "kind": "财报", "title": title, "note": note})
    out.sort(key=lambda x: x["date"])
    return out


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
    # 若走的是未复权兜底源（sina），只比对最近 30 天（在最近一次分红除权之后），避免拿历史除权前价格误判为跳空
    chk_rows = a_rows[-30:] if a_meta.get("source") == "sina" else a_rows
    overlap, diff, worst = consistency(chk_rows, old_a)
    print("A 股 %s ｜ %d 根 ｜ %s → %s ｜ 最新 %.2f (%s)" % (
        a_meta.get("name"), len(a_rows), a_rows[0]["date"], a_rows[-1]["date"],
        a_rows[-1]["close"], a_meta.get("source", "")))
    print("  重叠 %d 天 ｜ 不一致 %d 天 ｜ 最大差 %.4f" % (overlap, diff, worst))
    if overlap and diff / overlap > 0.01:
        print("  ✗ 与本地前复权基准差异过大，已跳过写入（避免拼出跳空）")
    else:
        # 仅增量合并新日期（保留本地已校对的历史精度与成交额/换手率）
        if old_a:
            old_dates = {r["date"] for r in old_a}
            new_only = [r for r in a_rows if r["date"] not in old_dates]
            a_rows = (old_a + new_only) if new_only else old_a
        store.upsert_bars(con, a_rows, adj="qfq", code=A_CODE)
        write_raw(a_rows, os.path.join(store.ROOT, "data", "raw", "anker_300866_daily_qfq.csv"))
        print("  ✓ A 股入库 %d 条，原始 CSV 已同步" % len(a_rows))

    rows, meta = fetch_hk_kline()
    old_hk = store.load_bars(con, adj="hk", code=HK_CODE)
    if not rows and not old_hk:
        print("✗ 未取到港股数据")
        return 1
    if not rows:
        print("⚠ 港股接口暂不可用，保留本地 %d 根历史" % len(old_hk))
        rows = old_hk
    elif old_hk:
        old_hk_dates = {r["date"] for r in old_hk}
        new_hk = [r for r in rows if r["date"] not in old_hk_dates]
        rows = (old_hk + new_hk) if new_hk else old_hk
    print("港股 %s %s ｜ %d 根 ｜ %s → %s ｜ 最新 %.2f HKD (%s)" % (
        meta.get("code"), meta.get("name"), len(rows),
        rows[0]["date"], rows[-1]["date"], rows[-1]["close"], meta.get("source", "")))

    n = store.upsert_bars(con, rows, adj="hk", code=HK_CODE)
    path = os.path.join(store.ROOT, "data", "raw", "anker_00668_daily_hk.csv")
    write_raw(rows, path)
    print("✓ 入库 %d 条 → data/raw/%s" % (n, os.path.basename(path)))

    # 创业板指 399006
    idx_rows, idx_meta = fetch_idx_kline()
    if idx_rows:
        old_idx = store.load_bars(con, adj="idx", code=IDX_CODE)
        if old_idx:
            merged_idx = {r["date"]: r for r in old_idx}
            for r in idx_rows:
                merged_idx[r["date"]] = r
            idx_rows = [merged_idx[d] for d in sorted(merged_idx)]
        store.upsert_bars(con, idx_rows, adj="idx", code=IDX_CODE)
        idx_path = os.path.join(store.ROOT, "data", "raw", "cyb_399006_daily.csv")
        write_raw(idx_rows, idx_path)
        print("创业板指 %s ｜ %d 根 ｜ %s → %s ｜ 最新 %.2f (%s)" % (
            IDX_CODE, len(idx_rows), idx_rows[0]["date"], idx_rows[-1]["date"],
            idx_rows[-1]["close"], idx_meta.get("source", "")))

    # 财报事件日历
    try:
        ev_rows = fetch_events()
        if ev_rows:
            ev_path = os.path.join(store.ROOT, "data", "events.csv")
            with open(ev_path, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f)
                w.writerow(["日期", "类型", "标题", "备注"])
                for r in ev_rows:
                    w.writerow([r["date"], r["kind"], r["title"], r["note"]])
            store.upsert_events(con, ev_rows)
            print("事件日历 %d 条 → data/events.csv" % len(ev_rows))
    except Exception as e:
        print("⚠ 未取到事件日历: %s" % e)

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
