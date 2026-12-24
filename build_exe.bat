@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在安装打包依赖...
python -m pip install -r requirements-build.txt
echo 正在打包单文件 exe...
python -m PyInstaller --noconfirm --clean --windowed --onefile ^
  --name "AI热点助手" ^
  --icon "app.ico" ^
  --add-data "sources.json;." ^
  --add-data "app.ico;." ^
  "desktop_app.py"
echo.
echo 打包完成：dist\AI热点助手.exe
pause
