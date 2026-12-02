# 个人数据面板

一个自包含的单文件 HTML 看板：数据、样式、脚本全部内联，双击即用，离线可跑，不依赖 CDN、字体库或后端。

- 构建：Python 标准库，无第三方依赖
- 数据：本地脚本每日抓取，构建时写入页面
- 发布：GitHub Actions 定时重建并提交

## 快速开始

```bash
make build     # 生成 platform/anker-platform.html
make test      # 数据校验 + 无头浏览器自检
make check     # 产物是否与源码一致
make pub       # 生成发布版 docs/index.html
make serve     # 本地起服务，手机同网可访问
```

## 结构

```
platform/   外壳、逻辑、构建产物（产物勿手改）
src/        抓取、指标计算、打包
config/     规则与配置
docs/       发布快照
scripts/    构建与自检脚本
```

## 约定

改动前先读 `AGENTS.md`（硬约束、改动姿势、禁止事项）。

## 数据

每日定时抓取并重建；页面打开后会做一次轻量实时刷新，失败时静默回退到内联快照。页脚显示数据截至日与最近一次更新的时间。
