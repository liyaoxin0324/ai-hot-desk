# 参与贡献

欢迎各种形式的贡献：提 Bug、提功能建议、补充 RSS 源、改进 UI 或直接提交 PR！

## 提 Issue 建议包含的信息
1. 使用的版本（Release 版本号或 commit）与运行方式（exe / 源码）。
2. Windows 版本（如 Win10 / Win11）。
3. 复现步骤 + 软件底部日志区或数据目录 `data/run.log` 中的相关报错（**贴日志前请抹掉 Cookie 和 API Key**）。

## 本地开发
- 环境：Python 3.10+（Windows，自带 `tkinter`，无需安装第三方运行库）。
- 启动：`python desktop_app.py` 或双击 `run.bat`。
- 自定义数据目录（避免污染仓库目录）：
  ```bat
  set AIHOT_DESK_HOME=%TEMP%\aihot-dev
  python desktop_app.py
  ```
- 打包：`build_exe.bat` 或参考 `README.md` 中的 PyInstaller 命令。

## 提交 PR
1. Fork 本仓库并新建分支（如 `feat/xxx` 或 `fix/xxx`）。
2. 保持「仅标准库」或新增依赖前先在 Issue 中讨论。
3. 不要提交个人的 `config.json`、`data/`、Cookie 或任何 API Key。
4. 提交说明写清楚改动动机与测试方式。
