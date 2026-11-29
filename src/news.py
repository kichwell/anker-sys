"""新闻与公告抓取（构建时使用；页面运行时用同样的接口走 JSONP 实时刷新）。

来源：
  资讯  东方财富搜索（关键词检索，第三方聚合，非官方口径）
  公告  东方财富公告接口（交易所披露的镜像）

只存事实：时间、标题、来源、链接。不做情绪打分，不做"利好/利空"判断。
"""
import json
import os
import re
import urllib.parse
import urllib.request
from typing import Dict, List

from . import store

UA = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)",
    "Referer": "https://so.eastmoney.com/",
}
TAG_RULES = [
    ("财报", ["业绩", "财报", "中报", "年报", "季报", "营收", "净利", "预告", "扣非"]),
    ("关税", ["关税", "301", "贸易", "制裁", "出口管制"]),
    ("产品", ["发布", "新品", "众筹", "CES", "首销", "开售", "产品"]),
    ("资金", ["减持", "增持", "回购", "解禁", "大宗", "股东", "募资"]),
    ("机构", ["调研", "评级", "目标价", "研报", "买入", "覆盖"]),
    ("经营", ["成立", "收购", "投资", "产能", "扩张", "收缩", "合作", "订单"]),
    ("股价", ["涨停", "跌停", "涨超", "跌超", "创新高", "创新低"]),
]


def _get(url: str, timeout: int = 20) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def tag_of(text: str) -> str:
    for name, keys in TAG_RULES:
        if any(k in text for k in keys):
            return name
    return "其他"


KEYWORDS = ("安克", "300866", "00668", "Anker")


def relevant(text: str) -> bool:
    return any(k in text for k in KEYWORDS)


def fetch_news(keyword: str = "安克创新", size: int = 100) -> List[Dict]:
    param = {
        "uid": "", "keyword": keyword, "type": ["cmsArticleWebOld"],
        "client": "web", "clientType": "web", "clientVersion": "curr",
        "param": {"cmsArticleWebOld": {
            "searchScope": "default", "sort": "default", "pageIndex": 1,
            "pageSize": size, "preTag": "", "postTag": "",
        }},
    }
    url = ("https://search-api-web.eastmoney.com/search/jsonp?cb=cb&param="
           + urllib.parse.quote(json.dumps(param, ensure_ascii=False)))
    raw = _get(url).decode("utf-8", "ignore").strip()
    m = re.match(r"^cb\((.*)\)$", raw, re.S)
    if not m:
        return []
    data = json.loads(m.group(1))
    items = (data.get("result") or {}).get("cmsArticleWebOld") or []
    out = []
    for it in items:
        title = re.sub(r"<[^>]+>", "", it.get("title", "")).strip()
        body = re.sub(r"<[^>]+>", "", it.get("content", "")).strip()
        if not title or not relevant(title):
            continue
        out.append({
            "date": it.get("date", ""),
            "title": title,
            "source": it.get("mediaName", ""),
            "url": it.get("url", ""),
            "summary": body[:120],
            "tag": tag_of(title),
            "kind": "news",
        })
    return out


def fetch_announcements(code: str = "300866", size: int = 20) -> List[Dict]:
    url = ("https://np-anotice-stock.eastmoney.com/api/security/ann"
           "?sr=-1&page_size=%d&page_index=1&ann_type=A&client_source=web&stock_list=%s"
           % (size, code))
    data = json.loads(_get(url).decode("utf-8", "ignore"))
    out = []
    for it in ((data.get("data") or {}).get("list") or []):
        title = (it.get("title") or "").strip()
        if not title:
            continue
        cols = it.get("columns") or [{}]
        out.append({
            "date": (it.get("notice_date") or "")[:10],
            "title": title,
            "source": "公告 · " + (cols[0].get("column_name") or ""),
            "url": "https://data.eastmoney.com/notices/detail/%s/%s.html" % (code, it.get("art_code", "")),
            "summary": "",
            "tag": "公告",
            "kind": "ann",
        })
    return out


def main() -> int:
    news = fetch_news()
    anns = fetch_announcements()
    seen, uniq = set(), []
    for it in anns + news:
        if it["title"] in seen:
            continue
        seen.add(it["title"])
        uniq.append(it)
    items = sorted(uniq, key=lambda x: x["date"], reverse=True)
    path = os.path.join(store.ROOT, "data", "news.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"fetched_at": __import__("datetime").datetime.now().strftime("%Y-%m-%d %H:%M"),
                   "items": items}, f, ensure_ascii=False, indent=1)
    print("公告 %d 条 ｜ 资讯 %d 条 → data/news.json" % (len(anns), len(news)))
    for it in items[:5]:
        print("  %s [%s] %s" % (it["date"], it["tag"], it["title"][:42]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
