@echo off
chcp 65001 >nul
set "PATH=D:\Tools\ffmpeg\bin;%PATH%"
cd /d D:\Projects\Whisper-WebUI
echo 正在启动 Whisper-WebUI...
echo 启动完成后，请在浏览器打开：http://localhost:7860
call start-webui.bat
pause