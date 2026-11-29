"""抓取历史财报（东财业绩报表接口），落库并写原始 CSV。"""
import json
import os
import urllib.request
from typing import Dict, List

from . import store

UA = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)",
    "Referer": "https://data.eastmoney.com/",
}


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read()


def fetch_reports(code: str = "300866") -> List[Dict]:
    rows, page = [], 1
    while True:
        url = ("https://datacenter-web.eastmoney.com/api/data/v1/get"
               "?reportName=RPT_LICO_FN_CPD&columns=ALL"
               "&filter=(SECURITY_CODE%%3D%%22%s%%22)&pageNumber=%d&pageSize=100"
               "&sortColumns=REPORTDATE&sortTypes=1" % (code, page))
        d = json.loads(_get(url).decode("utf-8", "ignore"))
        data = (d.get("result") or {}).get("data") or []
        if not data:
            break
        for it in data:
            rows.append({
                "date": (it.get("REPORTDATE") or "")[:10],
                "qdate": it.get("QDATE"),
                "label": it.get("DATEMMDD") or "",
                "revenue": it.get("TOTAL_OPERATE_INCOME"),
                "netprofit": it.get("PARENT_NETPROFIT"),
                "yoy_rev": it.get("YSTZ"),
                "yoy_np": it.get("SJLTZ"),
                "gross_margin": it.get("XSMLL"),
                "roe": it.get("WEIGHTAVG_ROE"),
                "eps": it.get("BASIC_EPS"),
                "bps": it.get("BPS"),
            })
        if page >= (d.get("result") or {}).get("pages", 1):
            break
        page += 1
    # 去重（同一报告期可能多次披露）
    uniq = {}
    for r in rows:
        uniq[r["date"]] = r
    return [uniq[k] for k in sorted(uniq)]


def write_csv(rows: List[Dict], path: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8-sig") as f:
        f.write("报告期,季度,类型,营业收入,归母净利润,营收同比,净利同比,毛利率,ROE,EPS,BPS\n")
        for r in rows:
            f.write("%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s\n" % (
                r["date"], r["qdate"], r["label"],
                r["revenue"], r["netprofit"], r["yoy_rev"], r["yoy_np"],
                r["gross_margin"], r["roe"], r["eps"], r["bps"]))


def main() -> int:
    rows = fetch_reports()
    if not rows:
        print("✗ 未取到财报数据")
        return 1
    con = store.connect()
    n = store.upsert_finance(con, rows)
    write_csv(rows, os.path.join(store.ROOT, "data", "raw", "anker_300866_finance.csv"))
    print("财报 %d 期 ｜ %s → %s" % (n, rows[0]["date"], rows[-1]["date"]))
    for r in rows[-4:]:
        print("  %s %s ｜ 营收 %.1f 亿 ｜ 归母 %.2f 亿 ｜ 毛利率 %.1f%% ｜ ROE %.1f%%" % (
            r["date"], r["label"],
            (r["revenue"] or 0) / 1e8, (r["netprofit"] or 0) / 1e8,
            r["gross_margin"] or 0, r["roe"] or 0))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
