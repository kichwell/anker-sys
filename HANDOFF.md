# 交接说明

**要交接的是仓库，不是网页。**

网页（https://kichwell.github.io/anker-sys/）是构建产物，一个 200KB 的静态快照——能看、能用，但改不了。
源码、规则、测试、数据管道都在仓库里：https://github.com/kichwell/anker-sys

---

## 一、看对象决定给什么

| 对方要做什么 | 给他什么 |
|---|---|
| 只是看/用 | 网页链接就够了 |
| 看代码、提意见 | 仓库链接（Public，直接可读） |
| 改代码 / 升级功能 | 仓库 + 写权限 + 一句话交接语 |
| 接手长期维护 | 仓库 + 写权限 + `config/position.json`（可选） |

---

## 二、对方拿到后的五步

```bash
# 1. 克隆
git clone https://github.com/kichwell/anker-sys.git
cd anker-sys

# 2. 先读契约（这一步不能跳）
cat AGENTS.md

# 3. 确认基线是绿的
make test          # 需要 python3 + Chrome

# 4. 本地跑起来看
make serve         # http://127.0.0.1:8765/

# 5. 改完的标准动作
make test && make pub
git add -A && git commit -m "..." && git push
```

第 3 步是硬门槛。**测试不绿就不要往下改**，否则是在错误基线上叠加。

---

## 三、不在仓库里的东西（必须单独给）

| 东西 | 为什么不在 | 怎么办 |
|---|---|---|
| `config/position.json` | 真实持仓，gitignore | 需要真实持仓才给，否则用仓库里的 `position.published.json`（已公开快照） |
| GitHub 写权限 | 账号相关 | 加 Collaborator |
| 发布凭证 | 只存在原作者机器 `.secrets/` | 对方用自己的 `gh auth login` |

不发 `position.json` 也能跑：`build` 会自动回退到 `position.published.json`，只是持仓是固定快照。

---

## 四、交接话术（直接复制）

> 仓库：https://github.com/kichwell/anker-sys
>
> 先读根目录 `AGENTS.md`，那是硬约束（不变量、禁止事项、改动姿势）。
> 然后跑 `make test`，确认基线全绿再动手。
> 改完必须 `make test` 通过 + `git push`，CI 会自动再验一遍。
>
> 线上产物：https://kichwell.github.io/anker-sys/

---

## 五、验收清单

对方说"改好了"，查这三条：

```bash
make test      # 全部断言通过
make check     # docs/index.html 与源码一致
git status     # 没有未提交或误改的产物
```

再去 https://github.com/kichwell/anker-sys/actions 看最新一次是否为绿色。

**绿就是改好了，红就是没改好。** 这条不依赖任何人的自觉。

---

## 六、最容易出事的三个地方

1. **手改 `platform/anker-platform.html`** —— 下次构建会被覆盖，`make check` 会失败
2. **把 `config/position.json` 提交进 git** —— 真实持仓会进公开仓库
3. **改了 `src/features.py` 却没同步 `platform/app.js`** —— 引擎一致性断言会立刻变红（这是故意的）

---

## 七、当前状态（2026-11-30）

- 页面：决策 / 行情 / 规则 / 研究 / 新闻 / 财报
- 数据：A 股 1518 根日线、港股 105 根、估值 1518 天、财报 39 期、新闻快照
- 自动更新：工作日 16:05 全量 + 每小时新闻（GitHub Actions）
- CI：每次 push 跑全部断言 + 产物一致性检查
- 已知缺口：财报静默期未实现、熔断需 30 天快照
