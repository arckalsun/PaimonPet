@echo off
cd /d "%~dp0..\third_party"

echo Cloning PyQt-Fluent-Widgets...
git clone -b PySide6 --single-branch https://github.com/zhiyiYo/PyQt-Fluent-Widgets.git

echo Cloning Live2D-v2-Lua...
git clone https://github.com/EasyLive2D/Live2D-v2-Lua.git

echo Done!
