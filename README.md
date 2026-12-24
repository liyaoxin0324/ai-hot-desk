# AI 热点助手（AI Hot Desk）

一款开箱即用的 **Windows 本地桌面软件**：自动聚合 **124 个 AI 资讯 RSS 源** 和你关注的 **微信公众号**，调用 **DeepSeek API** 进行相关性打分、精选和中文摘要，并支持一键生成每日 AI 热点日报。

纯本地运行、数据存本地 SQLite，不依赖服务器、Docker 或虚拟机；运行仅依赖 Python 标准库（tkinter 界面），不装 Python 也能直接下载 exe 使用。

![软件界面截图](docs/screenshot.png)

## 功能亮点

- **Windows 原生桌面窗口**：全新美化卡片式布局、斑马纹热点表格、右侧 AI 摘要详情卡片，双击 exe 直接使用，不是网页。
- **双通道信息采集**：内置 124 个优质 AI RSS 源 + 微信公众号采集（基于微信读书接口）。
- **微信扫码一键授权**：软件内直接弹出二维码，微信扫码确认后自动登录并保存 Cookie（自带续期与校验），无需再去浏览器按 F12 复制。
- **扫码后勾选添加**：扫码后自动列出书架里你关注的全部公众号，支持搜索过滤、全选未添加，按需勾选导入。
- **粘贴文章链接免登录添加**：粘贴任意公众号文章链接即可自动解析 `__biz` 反推公众号 ID 与名称，**无需 Cookie、无需先关注**，支持批量添加。
- **详细中文摘要与完整标题**：DeepSeek 生成 120–180 字深度摘要（核心事件 + 关键数据 + 行业影响）；标题不截断，鼠标悬停弹出摘要预览，支持关键词搜索与排序。
- **精简美观的每日日报**：Top 10 必读 + 更多精选速览，链接可直接点击（不裸贴长网址），内置带格式的 Markdown 阅读窗口。
- **后台持续采集与隐私安全**：支持最小化到任务栏定时采集；API Key 和 Cookie 只保存在本机 `config.json` 中。

## 快速上手（方式一：直接下载 exe，推荐普通用户）

1. 前往 [Releases 页面](https://github.com/liyaoxin0324/ai-hot-desk/releases/latest) 下载最新版 `AIHotDesk-v1.1.0-win64.exe`（下载后也可改名为 `AI热点助手.exe`）。
2. 放到任意目录（建议单独建个文件夹，如 `D:\AIHotDesk\`），双击运行。
3. 首次启动点右上角 **「API Key 设置」**，填入 DeepSeek API Key（申请地址：<https://platform.deepseek.com>），模型默认 `deepseek-chat`。
4. 点 **「立即采集并分析」**，稍等片刻即可看到精选 AI 热点。

> 提示：如果 Windows SmartScreen 弹出「Windows 已保护你的电脑」，这是因为个人开源程序未购买代码签名证书。确认是从本仓库 Releases 下载后，点击「更多信息」→「仍要运行」即可。

## 公众号订阅设置（三种添加方式）

点击主界面 **「添加公众号」** 会打开「公众号中心」，内置 4 个页签：

### 方式一：微信扫码·勾选公众号（推荐）

![扫码授权与勾选公众号界面](docs/screenshot-mp-dialog.png)

1. 在第一个页签左侧出现二维码后，用手机 **微信「扫一扫」** 扫码，并在手机上点击「确认登录」。
2. 软件会自动获取并验证微信读书 Cookie（内置 renewal 续期机制，避免短令牌登录超时），同时自动拉取书架里的公众号列表。
3. 右侧列表显示书架里所有公众号（已添加的标灰，未添加的默认勾选），支持按名称筛选。点击条目勾选/取消，最后点 **「添加勾选的公众号」**。
- 说明：这里扫码登录的是**微信读书**，同步的是你在微信读书里关注的公众号。如果你懒得先关注某个号，直接用方式二。

### 方式二：粘贴文章链接（免登录 · 免 Cookie · 免关注）
1. 切到第二个页签「粘贴文章链接」。
2. 在微信里打开想添加的公众号任意一篇文章 → 右上角「···」→「复制链接」→ 粘贴到软件里（一次可粘贴多条，直接粘贴带文字的分享内容也行）。
3. 点 **「解析并添加」**，软件从链接中解析 `__biz` 并 base64 解码得到公众号数字 ID（`MP_WXS_` 后缀），同时抓取公众号真实名称添加。实测 `__biz` 解码结果与 `MP_WXS_` ID 一一对应。

### 方式三：名称匹配书架 / 手动 ID
- 第三个页签保留原有的「按名称匹配书架」与「手动输入 MP_WXS_ ID」兜底方式。
- 第四个页签「已添加公众号管理」支持查看当前订阅、批量删除和一键全量导入书架。

### Cookie 过期了怎么办？
点主界面「更新Cookie」→「打开微信扫码登录（自动获取 Cookie）」，微信扫一下即可自动刷新，不用再手动复制。也可以在「添加公众号」页签里扫码。纯浏览 RSS 文章不需要微信读书 Cookie。

### 常见边界
- **公众号增量模式**：每个公众号每次取最新一篇，适合追踪新动态，历史旧文不批量回溯。
- **正文与 Cookie**：部分接口校验 Cookie 有效性；若正文没取到，软件仍会保存文章标题与原文链接，双击可去浏览器阅读原文。
- **频率控制**：默认每 30 分钟自动采集一轮（可在「API Key 设置」中调整，最小 5 分钟）。

## 数据与文件位置

所有运行数据都放在 **exe 同级目录**（源码运行时放在 `desktop_app.py` 同级目录；也可通过环境变量 `AIHOT_DESK_HOME` 自定义）：

```
config.json          # 你的 API Key、Cookie、公众号列表等（已被 .gitignore 忽略）
sources.json         # 可选：放在 exe 同级可覆盖内置的 124 个 RSS 源
data/
  desk.db            # SQLite 数据库（文章、精选、公众号列表）
  run.log            # 运行日志
  reports/           # 每日 Markdown 日报
```

## 方式二：从源码运行 / 参与开发

环境要求：Windows + Python 3.10+（安装时勾选 `tcl/tk and IDLE`，官方安装包默认自带）。**运行不需要任何 pip 第三方依赖**。

```bash
git clone https://github.com/liyaoxin0324/ai-hot-desk.git
cd ai-hot-desk
python desktop_app.py
# 或双击 run.bat
```

也可以复制 `config.example.json` 为 `config.json` 后手动编辑配置。

### 自行打包 exe

```bash
pip install -r requirements-build.txt
# 或直接双击 build_exe.bat
python -m PyInstaller --noconfirm --clean --windowed --onefile ^
  --name "AI热点助手" --icon "app.ico" ^
  --add-data "sources.json;." --add-data "app.ico;." desktop_app.py
```

## 项目结构

- `desktop_app.py`：tkinter 原生界面、按钮交互、定时调度（含 API Key 设置、Cookie 设置、公众号管理弹窗）。
- `desk_core.py`：RSS 解析、微信读书公众号抓取与书架同步、DeepSeek 打分摘要、SQLite 存储、日报生成。
- `sources.json`：内置的 124 个 RSS/Atom 信息源列表（欢迎 PR 推荐更多优质源！）。
- `build_exe.bat`：一键打包脚本。

## Roadmap / 欢迎共建的方向

以下是目前还没做、非常欢迎大家提建议或直接 PR 的方向：

- [ ] 系统托盘图标（最小化到托盘而非仅任务栏）
- [ ] 开机自启动开关
- [ ] 更多公众号搜索方式（如扫码授权微信公众平台的搜索通道）
- [ ] 关键词订阅 / 自定义关注领域（不只限于 AI）
- [ ] 跨平台支持（macOS / Linux）
- [ ] 本地大模型（Ollama 等）免 API Key 筛选选项
- [ ] 公众号历史文章回溯抓取

## 反馈与贡献

- 遇到 Bug、有优化建议或想要新功能：欢迎到 [Issues](https://github.com/liyaoxin0324/ai-hot-desk/issues) 提单！
- 想直接改代码：请阅读 [CONTRIBUTING.md](CONTRIBUTING.md)，Fork 后提 PR。
- 提 Issue 或贴日志时，**请务必先抹掉日志或截图中的 API Key 与 Cookie**。

## License

本项目主体采用 [MIT](LICENSE) 开源许可证。

内嵌的二维码生成库 `qrcodegen.py` 来自 Project Nayuki（MIT License），版权与许可声明见 [THIRD_PARTY_NOTICES](THIRD_PARTY_NOTICES)。
