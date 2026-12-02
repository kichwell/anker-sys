# AGENTS.md — 给 AI 编码工具的项目契约

> 任何 AI（Claude Code / Cursor / Codex / Copilot 等）在本仓库做修改前，必须先读完本文件。
> 本文件描述的是**硬约束**，不是建议。违反其中任何一条，产物即视为损坏。

---

## 1. 这是什么

安克创新（300866）A 股 + 港股通的**单人交易纪律工具**。核心产物是一个**自包含单文件 HTML**：
双击即用、不联网、无 CDN、无后端。所有行情、引擎、界面都内联在一个文件里。

它**不做预测**。它唯一的职责是：在用户不想卖的那天，用规则逼他卖一点。

---

## 2. 不可破坏的不变量

改完代码后逐条自检，任何一条不满足就是失败：

| # | 不变量 | 怎么验证 |
|---|---|---|
| 1 | 产物是**单个** HTML，静态零外部资源，离线可用 | `./scripts/selftest.sh` 第 3 步 |
| 2 | JS 引擎与 Python 参考实现**逐日一致**（1518/1518） | `?selftest` 的第一条断言 |
| 3 | 自检全部断言通过，`document.title` 为 `SELFTEST fails=0` | `./scripts/selftest.sh` |
| 4 | 数据校验通过 | `python3 -m src.cli verify` |
| 5 | `platform/anker-platform.html` 由构建生成，**不可手改** | `python3 -m src.cli build --check` |
| 6 | `config/position.json` 不入库；`docs/index.html` 是主人明确授权公开的持仓快照 | `git check-ignore config/position.json` 必须命中 |

### 实时层（唯一允许的外部调用）

页面打开时会注入两个 `<script>`（JSONP），失败必须静默降级为内嵌快照，**不得白屏、不得阻塞渲染**：

| 用途 | 端点 | 降级 |
|---|---|---|
| A/H 行情 + 汇率 | `qt.gtimg.cn/q=sz300866,hk00668,whHKDCNY` | 用内嵌收盘数据 |
| 新闻检索 | `search-api-web.eastmoney.com/search/jsonp` | 用 `data/news.json` 快照 |
| 估值（构建时） | `datacenter-web.eastmoney.com` PE/PS 日频 | 用 `data/raw/anker_300866_valuation.csv` |
| 当天分时（卡片） | `web.ifzq.gtimg.cn/appstock/app/minute/query` | 显示「暂时取不到」 |
| 历史分时（双击） | `push2his.eastmoney.com/.../kline/get?klt=5` | 退化为「日线上下文」视图 |

铁律：**价格实时，指标不实时**。状态分类、均线、ATR 一律基于最后一个收盘日；只有估值、权重、触发价用实时价。
盘中拿一根未收盘的 K 线去重算 ATR 和状态，会把噪声当信号——这是设计上明确拒绝的。

**第 2 条是整套架构的支点**：Python 的 `src/features.py` 是指标的参考实现，构建时把它的状态/ATR/RSI 写进 `data.json` 的 `ref`；JS 在页面加载时用自己的实现重算并逐日比对。只改一边，页面右上角立刻变红。

---

## 3. 文件地图

```
platform/
  template.html   # 外壳 + 全部 CSS。占位符 /*__DATA__*/ 和 /*__APP__*/
  app.js          # 全部逻辑：指标 → 状态 → 决策 → 渲染。约 1200 行
  data.json       # 构建产物：行情 + 参考特征 + 研究结论（勿手改）
  logo.svg        # Anker wordmark（内联进 HTML，构建时替换 <!--__LOGO__-->)
  anker-platform.html          # 私人版产物（gitignore，含真实持仓）
  anker-platform-public.html   # 清零版产物（make pub-safe）

src/
  store.py        # SQLite、CSV 读取、5 项数据校验、配置加载
  features.py     # ★ 指标参考实现（SMA / Wilder ATR / RSI / 状态分类）
  research.py     # 状态前瞻收益、zigzag 波段识别、阶梯回放
  build.py        # 打包：读 DB → 算 ref → 注入模板
  cli.py          # fetch / ingest / verify / research / build / serve
  fetch.py        # 抓 A/H 日线、汇率、估值（联网，构建不依赖）
  finance.py      # 抓历史财报（39 期）

config/
  rules.json      # 规则契约（含 version + changelog）
  position.published.json  # 授权公开的持仓快照，CI 构建 docs 用
  position.example.json  # 空模板（入库）
  position.json   # 真实持仓（gitignore）

config/trades.csv # 真实成交明细（gitignore，只进私有版构建）
docs/index.html   # GitHub Pages 发布快照（含真实持仓，主人已授权公开）
scripts/          # build.sh / selftest.sh
```

---

## 4. 常用命令

```bash
make build        # 生成私人版 HTML
make pub          # 生成 docs/index.html（含真实持仓）
make pub-safe     # 生成持仓清零版
make update       # 抓 A/H 行情 + 汇率 + 新闻 + 重建（收盘后一条命令）
make fetch        # 只抓行情与汇率（联网）
make test         # 数据校验 + 无头浏览器 10 条断言
make serve        # 起本地服务，手机同 WiFi 可访问
make check        # docs/index.html 是否与源码同步
```

---

## 5. 改东西的正确姿势

### 改规则阈值
只改 `config/rules.json`，然后 `make build`。
**不要**在 `app.js` 里硬编码 12%、22%、8% 这类数字——它们必须从 `S.rules` 读。
改完在 `rules.json._meta.changelog` 最前面加一条，并升 `version`（语义化：改阈值 = patch，改结构 = minor）。

### 改指标算法（高风险）
1. 先改 `src/features.py`
2. 再改 `platform/app.js` 里同名函数，**逐行同构**（同样的种子、同样的 `>=` / `>`）
3. `make build && make test`，第 2 条不变量必须仍然 1518/1518

如果只改 JS，ref 由 Python 生成，parity 会立刻爆红——这是设计好的。

### 加一条新规则
1. `config/rules.json` 加字段（含 `_doc`）
2. `app.js` 的 `decide()` 里实现，**加进 `actions` 并给 `pr` 优先级**
3. `app.js` 的 `?selftest` 块里加一条断言，覆盖触发与不触发两种情况
4. `README.md` 的规则表同步
5. 升 version + changelog

### 加一个页面
1. `template.html` 加 `<div class="pane" id="pane-xxx">` 和 tab 按钮
2. `app.js` 加 `renderXxx()`，挂进 `renderAll()`，在 `switchTab` 里按需重绘
3. `S.tab` 的 hash 路由会自动生效（`#xxx`）

### 改数据 schema
同时改三处，否则静默崩：`build.py` 的 payload、`app.js` 的读取、`data.json` 的消费点。
`data.json` 顶层：`meta / bars / hbars / ref / defaults / research`。`bars` 和 `hbars` 都是列式数组 `{d,o,h,l,c,v,t,a}`，其中 `a` 为本币成交额，缺失时为 `null`；港股 00668 仅 2026-07-02 起。

---

## 6. 禁止事项

1. 禁止手改 `platform/anker-platform.html`（下次 build 会被覆盖，而且 `--check` 会失败）
2. 禁止把 `config/position.json` 提交进 git，或把它打进公开版
3. 禁止引入任何外部依赖：CDN、字体、图表库、npm 包。这个文件必须离线可用
4. 禁止在 JS 里写死规则数字（必须走 `S.rules`）
5. 禁止为了让测试变绿而放宽断言。断言是产品的一部分
6. 禁止删除 `?selftest` 块
7. 禁止在 `decide()` 里返回多个"并列首选"。`primary` 必须唯一，靠 `pr` 排序

---

## 7. 隐私

`anker-platform.html`（私人版）内嵌真实持仓，**不得上传公网**。

`docs/index.html` 是**主人明确授权公开**的发布快照，含真实持仓（`make pub` 生成）。
如果哪天不打算公开了，跑 `make pub-safe` 换成清零版，再提交一次。

除主人明确授权外，任何 AI 不得把 `config/position.json` 提交进 git。

---

## 8. 自动更新（GitHub Actions）

`.github/workflows/auto-update.yml` 每交易日 16:05 CST 全量更新、每小时刷新新闻，构建后自检并自动提交。
CI 里没有 `config/position.json`（被 gitignore），因此 `build --docs` 会回退到 `config/position.published.json`。
**更新持仓时两个文件都要改**，否则线上会停在旧持仓。

---

## 9. 当前已知缺口（别假装它们不存在）

- 熔断需要 30 天账户快照，目前只有压力测试

改这些之前先确认需求，不要"顺手补全"。
