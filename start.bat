@echo off
REM VRstaff 一键启动（Windows 入口，实际逻辑在 start.sh，需要 Git Bash）
REM 用法: 双击本文件 或 start.bat [stop|status|logs backend|seed]
bash "%~dp0start.sh" %*
pause