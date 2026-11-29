# 发布指南

三个档位，按"多快能打开"排序。先看隐私红线。

---

## 0. 隐私红线

| 文件 | 含什么 | 能不能上传 |
|---|---|---|
| `platform/anker-platform.html` | 真实持仓（股数、成本、汇率） | **绝对不能**（本地用） |
| `platform/anker-platform-public.html` | 持仓清零 | 可以 |
| `docs/index.html` | **含真实持仓**，主人已明确授权公开 | 可以（按当前授权） |

> 2026-11-30 主人确认：持仓可以公开。因此 `make pub` 直接生成含真实持仓的 `docs/index.html`。
> 改主意时跑 `make pub-safe` 换回清零版即可。

`config/position.json` 已被 `.gitignore` 忽略，`git push` 不会带上它。
但**单文件 HTML 是自包含的**——你不能"只传代码不传数据"，所以在发布前必须先跑 `make pub`。

---

## 1. 局域网（0 分钟，现在就能用）

```bash
make serve
# 本机  http://127.0.0.1:8765/
# 局域网 http://192.168.x.x:8765/   ← 手机连同一个 WiFi 直接打开
```

服务的是**私人版**，只在你家/办公室 WiFi 内可见。
不要做路由器端口转发，那等于把持仓挂到公网。

缺点：电脑合盖就断，出门用不了。

---

## 2. GitHub Pages（推荐：发布 + AI 协作一次解决）

这是唯一能同时满足你两个诉求的方案：**仓库既是托管源，也是别的 AI 工具的工作目录**。

### 2.1 建仓库并推送

在 GitHub 上新建一个仓库（**Public 即可**，因为真实持仓没有入库；GitHub Pages 对私有仓库要付费）。

```bash
cd anker-sys
git remote add origin https://github.com/<你的用户名>/anker-sys.git
git branch -M main
git push -u origin main
```

### 2.2 打开 Pages

仓库 → Settings → Pages → Source 选 **Deploy from a branch** → Branch 选 `main`、目录选 **`/docs`** → Save。

约 1 分钟后访问：

```
https://<你的用户名>.github.io/anker-sys/
```

### 2.3 以后怎么更新

```bash
# 改完源码
make test          # 必须全绿
make pub           # 重新生成 docs/index.html
git add -A && git commit -m "调整止盈档位"
git push
```

Pages 会自动重建。**不要手改 `docs/index.html`**，它是构建产物。

---

## 3. Netlify Drop（最快，适合临时发给别人看）

1. 浏览器打开 https://app.netlify.com/drop
2. 把 `docs/` 文件夹整个拖进去
3. 立刻得到一个 `https://xxx.netlify.app` 地址

不用命令行，但每次更新都要重新拖一次，适合演示不适合长期维护。

---

## 4. 想让我代劳发布

我在这台机器上没有 `gh` CLI，也没有任何托管平台的凭证，所以**最后一步必须由你授权**。两个办法：

**A. 装 gh 并登录（推荐）**

```bash
brew install gh
gh auth login          # 按提示走浏览器授权
```

登录完告诉我一声，我就能建仓库、推代码、开 Pages，一条龙做完。

**B. 给我一个 fine-grained token**

在 GitHub → Settings → Developer settings → Personal access tokens → Fine-grained tokens 建一个，只勾选 `repo` 权限（或指定单个仓库的 Contents: Read and write）。
把它写进环境变量（不要贴在聊天里）：

```bash
export GITHUB_TOKEN=ghp_xxx
```

然后告诉我"用 GITHUB_TOKEN 发布"。

---

## 5. 交给别的 AI 工具

仓库根目录有 `AGENTS.md`（Claude Code 还有 `CLAUDE.md` 指路）。把仓库路径给它，第一句话应该是：

> 先读 AGENTS.md，然后跑 `make test`，确认基线是绿的再动手。

它能自己验证的三件事：

```bash
make test      # 9 条断言 + 数据校验 + 零外部依赖
make check     # 产物是否与源码同步
git status     # 有没有偷偷改构建产物
```

如果它改完说"好了"但 `make test` 是红的，那就是没改好。
