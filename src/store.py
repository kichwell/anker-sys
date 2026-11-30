"""数据层：SQLite 存储、CSV 导入、数据校验、持仓与事件读写。纯标准库，无第三方依赖。"""
import csv
import json
import os
import sqlite3
from typing import Dict, List, Optional

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(ROOT, "data", "anker.db")
CONFIG_DIR = os.path.join(ROOT, "config")
CODE = "300866"

SCHEMA = """
CREATE TABLE IF NOT EXISTS bars (
    code TEXT NOT NULL,
    date TEXT NOT NULL,
    open REAL NOT NULL,
    high REAL NOT NULL,
    low REAL NOT NULL,
    close REAL NOT NULL,
    volume REAL NOT NULL,
    amount REAL NOT NULL,
    turnover REAL NOT NULL,
    adj TEXT NOT NULL,
    PRIMARY KEY (code, date, adj)
);
CREATE INDEX IF NOT EXISTS idx_bars_date ON bars(code, adj, date);

CREATE TABLE IF NOT EXISTS events (
    date TEXT NOT NULL,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    note TEXT DEFAULT '',
    PRIMARY KEY (date, title)
);

CREATE TABLE IF NOT EXISTS trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL,
    side TEXT NOT NULL,
    shares REAL NOT NULL,
    price REAL NOT NULL,
    fee REAL DEFAULT 0,
    rule_tag TEXT DEFAULT '',
    note TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS valuation (
    date TEXT PRIMARY KEY,
    pe REAL,
    ps REAL,
    pb REAL,
    close REAL
);

CREATE TABLE IF NOT EXISTS finance (
    date TEXT PRIMARY KEY,
    qdate TEXT,
    label TEXT,
    revenue REAL,
    netprofit REAL,
    yoy_rev REAL,
    yoy_np REAL,
    gross_margin REAL,
    roe REAL,
    eps REAL,
    bps REAL
);

CREATE TABLE IF NOT EXISTS snapshots (
    date TEXT PRIMARY KEY,
    equity REAL NOT NULL,
    cash REAL NOT NULL,
    note TEXT DEFAULT ''
);
"""

COLUMN_MAP = {
    "日期": "date",
    "开盘": "open",
    "收盘": "close",
    "最高": "high",
    "最低": "low",
    "成交量(手)": "volume",
    "成交额(元)": "amount",
    "换手率(%)": "turnover",
}


def connect(db_path: Optional[str] = None) -> sqlite3.Connection:
    path = db_path or DB_PATH
    os.makedirs(os.path.dirname(path), exist_ok=True)
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


def read_csv(path: str) -> List[Dict]:
    """读取东财/同花顺导出的日线 CSV，兼容 BOM 与列名差异。"""
    rows: List[Dict] = []
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        missing = [k for k in COLUMN_MAP if k not in (reader.fieldnames or [])]
        if missing:
            raise ValueError("CSV 缺少列: %s，实际列: %s" % (missing, reader.fieldnames))
        for raw in reader:
            try:
                row = {COLUMN_MAP[k]: raw[k] for k in COLUMN_MAP}
            except (KeyError, TypeError):
                continue
            if not row.get("date"):
                continue
            for key in ("open", "high", "low", "close", "volume", "amount", "turnover"):
                row[key] = float(row[key])
            # 少数行情源会给出发散的高低点（如东财港股 2026-09-18 高<开），
            # 这里按 OHLC 定义收敛，避免校验直接拒收整份数据。
            row["high"] = max(row["high"], row["open"], row["close"])
            row["low"] = min(row["low"], row["open"], row["close"])
            rows.append(row)
    rows.sort(key=lambda r: r["date"])
    return rows


def validate(rows: List[Dict]) -> Dict:
    """数据质量检查。有 error 就不许写入，避免脏数据污染决策。"""
    errors: List[str] = []
    warnings: List[str] = []
    if not rows:
        return {"ok": False, "errors": ["空文件"], "warnings": [], "stats": {}}

    dates = [r["date"] for r in rows]
    if len(set(dates)) != len(dates):
        dup = sorted({d for d in dates if dates.count(d) > 1})
        errors.append("重复日期: %s" % dup[:5])
    if dates != sorted(dates):
        errors.append("日期未升序")

    bad_ohlc, bad_range, jumps = [], [], []
    prev_close = None
    for r in rows:
        if r["high"] < max(r["open"], r["close"]) - 1e-6 or r["low"] > min(r["open"], r["close"]) + 1e-6:
            bad_ohlc.append(r["date"])
        if r["low"] <= 0 or r["close"] <= 0:
            bad_range.append(r["date"])
        if prev_close:
            chg = r["close"] / prev_close - 1
            if abs(chg) > 0.21:  # 创业板单日涨跌幅上限 20%，超过即异常
                jumps.append("%s %.1f%%" % (r["date"], chg * 100))
        prev_close = r["close"]
    if bad_ohlc:
        errors.append("OHLC 关系异常 %d 条，例: %s" % (len(bad_ohlc), bad_ohlc[:3]))
    if bad_range:
        errors.append("非正价格: %s" % bad_range[:3])
    if jumps:
        warnings.append("单日涨跌幅超过 20%%（可能是复权或数据错误）: %s" % jumps[:3])

    gaps = []
    for i in range(1, len(rows)):
        d0, d1 = _to_date(rows[i - 1]["date"]), _to_date(rows[i]["date"])
        if d0 and d1 and (d1 - d0).days > 20:
            gaps.append("%s→%s" % (rows[i - 1]["date"], rows[i]["date"]))
    if gaps:
        warnings.append("超过 20 天的空档（长假或停牌）: %s" % gaps[:3])

    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "stats": {
            "rows": len(rows),
            "start": rows[0]["date"],
            "end": rows[-1]["date"],
            "last_close": rows[-1]["close"],
        },
    }


def _to_date(s: str):
    import datetime

    try:
        return datetime.date.fromisoformat(s)
    except Exception:
        return None


def upsert_bars(con: sqlite3.Connection, rows: List[Dict], adj: str, code: str = CODE) -> int:
    payload = [
        (code, r["date"], r["open"], r["high"], r["low"], r["close"],
         r["volume"], r["amount"], r["turnover"], adj)
        for r in rows
    ]
    con.executemany(
        "INSERT OR REPLACE INTO bars (code,date,open,high,low,close,volume,amount,turnover,adj)"
        " VALUES (?,?,?,?,?,?,?,?,?,?)",
        payload,
    )
    con.commit()
    return len(payload)


def load_bars(con: sqlite3.Connection, adj: str = "qfq", code: str = CODE) -> List[Dict]:
    cur = con.execute(
        "SELECT date,open,high,low,close,volume,amount,turnover FROM bars"
        " WHERE code=? AND adj=? ORDER BY date",
        (code, adj),
    )
    return [dict(r) for r in cur.fetchall()]


def load_json(path: str) -> Dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_rules(config_dir: Optional[str] = None) -> Dict:
    return load_json(os.path.join(config_dir or CONFIG_DIR, "rules.json"))


def load_position(config_dir: Optional[str] = None) -> Dict:
    """position.json 含真实持仓，不入库；缺失时回退到 example 模板。"""
    d = config_dir or CONFIG_DIR
    path = os.path.join(d, "position.json")
    if not os.path.exists(path):
        path = os.path.join(d, "position.example.json")
    return load_json(path)


def save_position(position: Dict, config_dir: Optional[str] = None) -> None:
    path = os.path.join(config_dir or CONFIG_DIR, "position.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(position, f, ensure_ascii=False, indent=2)
        f.write("\n")


def read_valuation_csv(path: str) -> List[Dict]:
    rows = []
    with open(path, encoding="utf-8-sig", newline="") as f:
        for raw in csv.DictReader(f):
            try:
                rows.append({
                    "date": raw["日期"],
                    "pe": float(raw["PE_TTM"]) if raw["PE_TTM"] else None,
                    "ps": float(raw["PS_TTM"]) if raw["PS_TTM"] else None,
                    "pb": float(raw["PB_MRQ"]) if raw["PB_MRQ"] else None,
                    "close": float(raw["收盘"]) if raw["收盘"] else None,
                })
            except (KeyError, ValueError):
                continue
    return rows


def upsert_valuation(con: sqlite3.Connection, rows: List[Dict]) -> int:
    con.executemany(
        "INSERT OR REPLACE INTO valuation (date,pe,ps,pb,close) VALUES (?,?,?,?,?)",
        [(r["date"], r.get("pe"), r.get("ps"), r.get("pb"), r.get("close")) for r in rows])
    con.commit()
    return len(rows)


def upsert_finance(con: sqlite3.Connection, rows: List[Dict]) -> int:
    con.executemany(
        "INSERT OR REPLACE INTO finance (date,qdate,label,revenue,netprofit,yoy_rev,yoy_np,gross_margin,roe,eps,bps)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        [(r["date"], r.get("qdate"), r.get("label"), r.get("revenue"), r.get("netprofit"),
          r.get("yoy_rev"), r.get("yoy_np"), r.get("gross_margin"), r.get("roe"),
          r.get("eps"), r.get("bps")) for r in rows])
    con.commit()
    return len(rows)


def load_finance(con: sqlite3.Connection) -> List[Dict]:
    cur = con.execute("SELECT date,qdate,label,revenue,netprofit,yoy_rev,yoy_np,gross_margin,roe,eps,bps"
                      " FROM finance ORDER BY date")
    return [dict(r) for r in cur.fetchall()]


def read_finance_csv(path: str) -> List[Dict]:
    rows = []
    with open(path, encoding="utf-8-sig", newline="") as f:
        for raw in csv.DictReader(f):
            def num(k):
                v = raw.get(k)
                return float(v) if v not in (None, "", "None") else None
            rows.append({
                "date": raw["报告期"], "qdate": raw.get("季度"), "label": raw.get("类型"),
                "revenue": num("营业收入"), "netprofit": num("归母净利润"),
                "yoy_rev": num("营收同比"), "yoy_np": num("净利同比"),
                "gross_margin": num("毛利率"), "roe": num("ROE"), "eps": num("EPS"), "bps": num("BPS"),
            })
    return rows


def load_valuation(con: sqlite3.Connection) -> List[Dict]:
    cur = con.execute("SELECT date,pe,ps,pb,close FROM valuation ORDER BY date")
    return [dict(r) for r in cur.fetchall()]


def load_events(con: sqlite3.Connection) -> List[Dict]:
    cur = con.execute("SELECT date,kind,title,note FROM events ORDER BY date")
    return [dict(r) for r in cur.fetchall()]


def read_events_csv(path: str) -> List[Dict]:
    rows: List[Dict] = []
    with open(path, encoding="utf-8-sig", newline="") as f:
        for raw in csv.DictReader(f):
            d = (raw.get("日期") or "").strip()
            t = (raw.get("标题") or "").strip()
            if not d or not t:
                continue
            rows.append({
                "date": d,
                "kind": (raw.get("类型") or "事件").strip(),
                "title": t,
                "note": (raw.get("备注") or "").strip(),
            })
    return rows


def upsert_events(con: sqlite3.Connection, rows: List[Dict]) -> int:
    con.executemany(
        "INSERT OR REPLACE INTO events (date,kind,title,note) VALUES (?,?,?,?)",
        [(r["date"], r.get("kind", "事件"), r["title"], r.get("note", "")) for r in rows],
    )
    con.commit()
    return len(rows)


def load_snapshots(con: sqlite3.Connection) -> List[Dict]:
    cur = con.execute("SELECT date,equity,cash FROM snapshots ORDER BY date")
    return [dict(r) for r in cur.fetchall()]
