#!/usr/bin/env bash
# 构建：从 data/raw 的 CSV 重建数据库，产出私人版与公开版，并同步到 docs/
set -euo pipefail
cd "$(dirname "$0")/.."

python3 -m src.cli ingest --from-raw
python3 -m src.cli verify
python3 -m src.cli build
python3 -m src.cli build --public
mkdir -p docs
cp platform/anker-platform-public.html docs/index.html
echo "✓ docs/index.html 已更新（公开版）"
