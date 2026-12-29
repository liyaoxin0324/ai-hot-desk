#!/usr/bin/env bash
# macOS 打包：生成单文件可执行程序（依赖 python3 + pip install -r requirements-build.txt）
set -e
cd "$(dirname "$0")"
echo "安装打包依赖…"
python3 -m pip install -r requirements-build.txt
echo "开始打包（macOS）…"
python3 -m PyInstaller --noconfirm --clean --windowed --onefile \
  --name "AI热点助手" \
  --add-data "sources.json:." \
  --add-data "app.ico:." \
  desktop_app.py
echo "完成：dist/AI热点助手"
echo "提示：首次运行会提示未公证，可在「系统设置 → 隐私与安全性」中点「仍要打开」。"
echo "数据目录：~/Library/Application Support/AI热点助手"
