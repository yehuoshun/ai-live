@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo [ai-live] 启动本地服务并显示 API Token
node server.mjs
pause
