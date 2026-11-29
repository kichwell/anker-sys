# Claude Code

先读 [AGENTS.md](AGENTS.md)。那里写着本项目的硬约束、文件地图、改动姿势和禁止事项。

三条最关键的：
1. 不要手改 `platform/anker-platform.html`（构建产物）
2. 任何改动后必须 `make test` 全绿，第 2 条不变量（1518/1518 引擎一致）不能破
3. 不要提交 `config/position.json`
