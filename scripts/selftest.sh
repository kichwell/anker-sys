#!/usr/bin/env bash
# 全量自检：构建 → 数据校验 → 零外部依赖 → 无头浏览器 9 条断言
# 任何 AI 工具改完代码都应跑这个：./scripts/selftest.sh
set -euo pipefail
cd "$(dirname "$0")/.."

echo "== 1/4 构建 =="
python3 -m src.cli build >/dev/null
echo "ok"

echo "== 2/4 数据校验 =="
python3 -m src.cli verify | tail -2

echo "== 3/4 零外部依赖 =="
if grep -qE '<script[^>]+src="https?://|<link[^>]+href="https?://|url\(https?://' platform/anker-platform.html; then
  echo "✗ 产物静态引用了外部资源，违反不变量 #1"
  exit 1
fi
echo "ok（静态无外部资源；实时层仅运行时按需注入）"

echo "== 4/4 浏览器断言 =="
CHROME="${CHROME_BIN:-}"
if [ -z "$CHROME" ]; then
  for c in \
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
    "$(command -v google-chrome || true)" \
    "$(command -v chromium || true)" \
    "$(command -v chromium-browser || true)"; do
    if [ -n "$c" ] && [ -x "$c" ]; then CHROME="$c"; break; fi
  done
fi
if [ -z "$CHROME" ]; then
  echo "✗ 找不到 Chrome，请设置 CHROME_BIN"
  exit 2
fi

PROFILE="$(mktemp -d)"
DUMP="$(mktemp)"
trap 'rm -rf "$PROFILE" "$DUMP"' EXIT

"$CHROME" --headless=new --disable-gpu --no-sandbox --user-data-dir="$PROFILE" \
  --dump-dom --virtual-time-budget=4000 \
  "file://$PWD/platform/anker-platform.html?selftest" >"$DUMP" 2>/dev/null || true

python3 - "$DUMP" <<'PY'
import html
import re
import sys

doc = open(sys.argv[1], encoding="utf-8").read()
ms = re.findall(r'<pre id="selftest"[^>]*>(.*?)</pre>', doc, re.S)
m = ms[-1] if ms else None
if not m:
    print("✗ 没拿到自检输出（页面可能报错）")
    sys.exit(1)
text = html.unescape(m).strip()
print(text)
fails = [line for line in text.splitlines() if line.startswith("FAIL")]
if fails:
    print("\n✗ %d 条断言失败" % len(fails))
    sys.exit(1)
t = re.search(r"<title>(.*?)</title>", doc)
title = t.group(1) if t else ""
if "fails=0" not in title:
    print("✗ title 异常: %s" % title)
    sys.exit(1)
print("\n✓ 全部通过 (%s)" % title)
PY
