.PHONY: build pub pub-safe test serve check clean ingest fetch

build:            ## 生成私人版 HTML（含真实持仓，勿上传）
	python3 -m src.cli build

pub:              ## 生成 docs/index.html（含真实持仓，用户已授权公开）
	python3 -m src.cli build --docs
	@echo "✓ docs/index.html 已更新"

pub-safe:         ## 生成持仓清零的公开版（不想公开持仓时用这个）
	python3 -m src.cli build --public

test:             ## 数据校验 + 9 条浏览器断言 + 零外部依赖
	./scripts/selftest.sh

serve:            ## 本地起服务，手机同 WiFi 可访问
	python3 -m src.cli serve --port 8765

check:            ## 校验 docs/index.html 是否与源码同步
	python3 -m src.cli build --docs --check

update:           ## 一条命令：抓 A/H 行情 + 汇率 + 新闻 + 重建（收盘后跑）
	python3 -m src.cli fetch
	python3 -m src.finance
	python3 -m src.cli news
	python3 -m src.cli build
	python3 -m src.cli build --docs
	@echo "✓ 已重建，git push 后线上生效"

fetch:            ## 抓港股 00668 行情与汇率（联网）
	python3 -m src.cli fetch

ingest:           ## 从 data/raw/*.csv 重建数据库
	python3 -m src.cli ingest --from-raw

clean:
	rm -rf platform/.serve platform/anker-platform*.html platform/data.json
	find . -name __pycache__ -type d -prune -exec rm -rf {} +

help:
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-8s\033[0m %s\n", $$1, $$2}'
