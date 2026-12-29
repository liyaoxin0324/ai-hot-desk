#!/usr/bin/env bash
# Linux 打包：生成单文件可执行程序（依赖 python3 + pip install -r requirements-build.txt）
set -e
cd "$(dirname "$0")"
echo "安装打包依赖…"
python3 -m pip install -r requirements-build.txt
echo "开始打包（Linux）…"
python3 -m PyInstaller --noconfirm --clean --windowed --onefile \
  --name "AI热点助手" \
  --add-data "sources.json:." \
  --add-data "app.ico:." \
  desktop_app.py
echo "完成：dist/AI热点助手"
echo "提示：需系统安装 python3-tk（sudo apt install python3-tk）；"
echo "      若提示缺少图标渲染，可改用 --windowed 之外的终端模式或安装 libgtk-3。"
echo "数据目录：~/.config/ai-hot-desk"
