"""命令行入口。

    python3 -m src.cli ingest [--from-raw | --qfq <csv> --raw <csv>]
    python3 -m src.cli verify
    python3 -m src.cli research
    python3 -m src.cli build [--public] [--check]
    python3 -m src.cli serve [--port 8765] [--public]
"""
import argparse
import os
import shutil
import sys
from typing import List, Optional

from . import build as builder
from . import fetch as fetcher
from . import news as newser
from . import features, research, store


def cmd_ingest(args) -> int:
    con = store.connect()
    raw_dir = os.path.join(store.ROOT, "data", "raw")
    os.makedirs(raw_dir, exist_ok=True)

    pairs = []
    if args.from_raw or (not args.qfq and not args.raw):
        pairs = [(os.path.join(raw_dir, "anker_300866_daily_qfq.csv"), "qfq", "300866"),
                 (os.path.join(raw_dir, "anker_300866_daily_raw.csv"), "raw", "300866"),
                 (os.path.join(raw_dir, "anker_00668_daily_hk.csv"), "hk", "00668"),
                 (os.path.join(raw_dir, "cyb_399006_daily.csv"), "idx", "399006")]
    else:
        pairs = [(args.qfq, "qfq", "300866"), (args.raw, "raw", "300866")]

    ok = True
    for path, adj, code in pairs:
        if not path:
            continue
        if not os.path.exists(path):
            if adj in ("hk", "idx"):
                print("· 跳过%s（%s 不存在，可先跑 fetch）" % ("港股" if adj == "hk" else "创业板指", os.path.basename(path)))
                continue
            print("✗ 找不到 %s" % path)
            ok = False
            continue
        rows = store.read_csv(path)
        v = store.validate(rows)
        print("[%s] %s" % (adj, os.path.basename(path)))
        print("  行数 %d ｜ %s → %s ｜ 最新收盘 %.2f" % (
            v["stats"].get("rows", 0), v["stats"].get("start"), v["stats"].get("end"),
            v["stats"].get("last_close", 0)))
        for w in v["warnings"]:
            print("  ⚠ %s" % w)
        for e in v["errors"]:
            print("  ✗ %s" % e)
            ok = False
        if not v["ok"]:
            continue
        n = store.upsert_bars(con, rows, adj, code=code)
        dst = path if args.from_raw else os.path.join(raw_dir, "anker_300866_daily_%s.csv" % adj)
        if os.path.abspath(path) != os.path.abspath(dst):
            shutil.copyfile(path, dst)
        print("  ✓ 写入 %d 条 → data/raw/%s" % (n, os.path.basename(dst)))
    fin_csv = os.path.join(raw_dir, "anker_300866_finance.csv")
    if (args.from_raw or not args.qfq) and os.path.exists(fin_csv):
        frows = store.read_finance_csv(fin_csv)
        if frows:
            print("[finance] %d 期" % store.upsert_finance(con, frows))

    val_csv = os.path.join(raw_dir, "anker_300866_valuation.csv")
    if (args.from_raw or not args.qfq) and os.path.exists(val_csv):
        vrows = store.read_valuation_csv(val_csv)
        if vrows:
            print("[valuation] %d 条" % store.upsert_valuation(con, vrows))

    ev_csv = os.path.join(store.ROOT, "data", "events.csv")
    if (args.from_raw or not args.qfq) and os.path.exists(ev_csv):
        erows = store.read_events_csv(ev_csv)
        if erows:
            print("[events] %d 条" % store.upsert_events(con, erows))

    return 0 if ok else 1


def cmd_verify(args) -> int:
    con = store.connect()
    rows = store.load_bars(con, adj="qfq")
    if not rows:
        print("无数据，请先 ingest")
        return 1
    v = store.validate([dict(r) for r in rows])
    print("%d 条 ｜ %s → %s ｜ 最新 %.2f" % (
        len(rows), rows[0]["date"], rows[-1]["date"], rows[-1]["close"]))
    print("校验: %s" % ("通过" if v["ok"] else "失败"))
    for w in v["warnings"]:
        print("  ⚠ %s" % w)
    for e in v["errors"]:
        print("  ✗ %s" % e)
    return 0 if v["ok"] else 1


def cmd_research(args) -> int:
    con = store.connect()
    bars = store.load_bars(con, adj="qfq")
    rules = store.load_rules()
    feat = features.compute(bars, rules)

    print("A. 状态 → 未来 20 日收益分布")
    print("%-10s %4s %8s %8s %7s" % ("状态", "n", "均值", "中位", "胜率"))
    for r in research.state_forward(feat, 20):
        print("%-10s %4d %+7.1f%% %+7.1f%% %6.0f%%" % (
            r["state"], r["n"], r["mean"] * 100, r["median"] * 100, r["hit"] * 100))

    eps = research.swing_episodes(feat, 0.20, 0.12, 40)
    print("\nB. 历史 +20%% 波段：%d 段 ｜ 顶后 20 日 %+.1f%% ｜ 40 日 %+.1f%% ｜ 40 日最大回撤 %.1f%%" % (
        len(eps), sum(e["after_20d"] for e in eps) / len(eps) * 100,
        sum(e["after_40d"] for e in eps) / len(eps) * 100,
        sum(e["mdd_after"] for e in eps) / len(eps) * 100))

    rp = research.ladder_replay(feat, rules, horizon=60)
    print("\nC. 阶梯止盈 vs 死拿（%d 次）" % rp["n"])
    print("  阶梯: 均值 %+.1f%% ｜ 中位 %+.1f%% ｜ 最差 %+.1f%%" % (
        rp["ladder_mean"] * 100, rp["ladder_median"] * 100, rp["ladder_min"] * 100))
    print("  死拿: 均值 %+.1f%% ｜ 中位 %+.1f%% ｜ 最差 %+.1f%%" % (
        rp["hold_mean"] * 100, rp["hold_median"] * 100, rp["hold_min"] * 100))
    return 0


def cmd_fetch(args) -> int:
    return fetcher.main()


def cmd_news(args) -> int:
    return newser.main()


def cmd_build(args) -> int:
    builder.build(public=args.public, check=args.check, docs=args.docs)
    return 0


def cmd_serve(args) -> int:
    import functools
    import http.server
    import socket
    import socketserver

    out = builder.build(public=args.public)
    serve_dir = os.path.join(store.ROOT, "platform", ".serve")
    os.makedirs(serve_dir, exist_ok=True)
    shutil.copyfile(out, os.path.join(serve_dir, "index.html"))

    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=serve_dir)

    class Reuse(socketserver.TCPServer):
        allow_reuse_address = True

    def lan_ip():
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            return ip
        except Exception:
            return "127.0.0.1"

    with Reuse(("0.0.0.0", args.port), handler) as httpd:
        ip = lan_ip()
        print("服务已启动（Ctrl-C 停止）", flush=True)
        print("  本机  http://127.0.0.1:%d/" % args.port, flush=True)
        print("  局域网 http://%s:%d/   ← 手机同一 WiFi 可直接打开" % (ip, args.port), flush=True)
        print("  当前为%s版，仅同一 WiFi 内可见；切勿做端口转发（见 deploy.md）" % ("公开" if args.public else "私人（含持仓）"))
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\n已停止")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="anker-sys", description="安克创新 A+H 交易纪律平台")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("ingest", help="导入 CSV")
    p.add_argument("--qfq", default=None)
    p.add_argument("--raw", default=None)
    p.add_argument("--from-raw", action="store_true", help="直接读 data/raw/ 下的文件")
    p.set_defaults(func=cmd_ingest)

    p = sub.add_parser("verify", help="数据校验")
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("research", help="研究结论")
    p.set_defaults(func=cmd_research)

    p = sub.add_parser("fetch", help="抓取港股行情与汇率")
    p.set_defaults(func=cmd_fetch)

    p = sub.add_parser("news", help="抓取新闻与公告")
    p.set_defaults(func=cmd_news)

    p = sub.add_parser("build", help="生成单文件 HTML")
    p.add_argument("--public", action="store_true", help="清零版（持仓脱敏）")
    p.add_argument("--docs", action="store_true", help="生成 docs/index.html 发布版")
    p.add_argument("--check", action="store_true", help="只校验产物是否最新")
    p.set_defaults(func=cmd_build)

    p = sub.add_parser("serve", help="构建并在本机起一个静态服务")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--public", action="store_true")
    p.set_defaults(func=cmd_serve)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
