# AI 热点助手（AI Hot Desk）

一款开箱即用的 **Windows 本地桌面软件**：自动聚合 **124 个 AI 资讯 RSS 源** 和你关注的 **微信公众号**，调用 **DeepSeek API** 进行相关性打分、精选和中文摘要，并支持一键生成每日 AI 热点日报。

纯本地运行、数据存本地 SQLite，不依赖服务器、Docker 或虚拟机；运行仅依赖 Python 标准库（tkinter 界面），不装 Python 也能直接下载 exe 使用。

![软件界面截图](docs/screenshot.png)

## 功能亮点

- **Windows 原生桌面窗口**：双击 exe 直接弹出当前热点列表，不是网页，也无需打开浏览器。
- **双通道信息采集**：内置 124 个优质 AI RSS 源 + 微信公众号采集（基于微信读书接口）。
- **AI 精选与中文摘要**：DeepSeek 自动判断是否为 AI/大模型/机器人/算力相关，打 0–10 分并生成 80 字内中文摘要。
- **三种视图筛选**：精选热点（AI 筛选）/ 仅公众号文章 / 全部文章；双击任意条目直接打开原文。
- **公众号可视化管理**：支持按名称匹配添加、从微信读书书架一键同步、手填 `MP_WXS_` ID 兜底、一键删除。
- **每日 AI 日报**：自动生成 Markdown 格式日报并保存在本地，可软件内直接查看。
- **后台持续采集**：关闭窗口时可选择最小化到任务栏继续定时采集，下次打开直接看结果。
- **隐私安全**：API Key 和 Cookie 只保存在你自己电脑本地的 `config.json` 中，不会上传到任何第三方服务器。

## 快速上手（方式一：直接下载 exe，推荐普通用户）

1. 前往 [Releases 页面](https://github.com/liyaoxin0324/ai-hot-desk/releases/latest) 下载 `AIHotDesk-v1.0.0-win64.exe`（GitHub 附件仅支持英文文件名，下载后也可自行改名为 `AI热点助手.exe`）。
2. 放到任意目录（建议单独建个文件夹，如 `D:\AIHotDesk\`），双击运行。
3. 首次启动会提示配置，点击顶部 **「API Key 设置」**：
   - 填入你的 DeepSeek API Key（申请地址：<https://platform.deepseek.com>）；
   - 模型默认 `deepseek-chat`（如果你的账号支持 `deepseek-flash` 等型号也可自行修改）；
   - Base URL 默认 `https://api.deepseek.com/v1`，也兼容其他 OpenAI 格式的接口。
4. 点 **「立即采集并分析」**，稍等片刻即可看到精选 AI 热点。

> 提示：如果 Windows SmartScreen 弹出「Windows 已保护你的电脑」，这是因为个人开源程序未购买代码签名证书。确认是从本仓库 Releases 下载后，点击「更多信息」→「仍要运行」即可。

## 公众号订阅设置（可选）

AI 热点助手通过**微信读书**接口抓取公众号文章（每个公众号默认增量抓取最新一篇），因此需要先配置微信读书 Cookie：

### 1. 获取并填入微信读书 Cookie
1. 电脑浏览器打开 <https://weread.qq.com> 并扫码登录。
2. 按 `F12` 打开开发者工具 → 切到 **Network（网络）** 面板 → 刷新页面。
3. 随便点击一个请求，在 **Headers → Request Headers** 中找到 `Cookie:`，复制冒号后面的**整串内容**。
4. 回到本软件，点击顶部 **「更新Cookie」**，粘贴后保存。

### 2. 添加公众号
微信读书网页接口不支持按名称全局搜索公众号 ID，推荐以下方式：

- **方式 A（按名称添加）**：先在手机「微信读书」App（或网页版）里搜索并关注目标公众号 → 回到软件点 **「添加公众号」**，输入名称点「按名称添加」自动匹配。
- **方式 B（书架一键同步）**：在微信读书里关注多个公众号后，直接点 **「从书架同步」**，一键把书架里所有 `MP_WXS_` 公众号导入软件。
- **方式 C（手动填 ID）**：如果你已经知道 `MP_WXS_` 开头的 ID，在「添加公众号」窗口底部直接填写即可。

### 常见边界与注意事项
- **Cookie 会过期**：如果日志里出现公众号采集失败或鉴权错误，重新执行上面的「更新Cookie」步骤即可。
- **只抓最新一篇**：当前公众号模式采用 cover 增量接口，每个号每次取最新一篇，适合追踪新动态；历史旧文不会批量回溯。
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

[MIT](LICENSE)
