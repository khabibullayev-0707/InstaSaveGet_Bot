@echo off
rem Botni yoqadi. To'xtab qolsa, 10 soniyadan keyin qayta yoqadi.
title InstaSaveGet bot
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist data mkdir data

rem Bitta token bilan ikki nusxa ishlay olmaydi: qulf fayli ikkinchisini to'xtatadi
2>nul (call :run 9>data\bot.lock) || (
    echo Bot allaqachon yoqilgan. Bu oynani yopsangiz bo'ladi.
    pause
)
exit /b

:run
echo Bot ishlayapti. Bu oynani yopmang: yopilsa, bot to'xtaydi.
echo Yozuvlar data\bot.log faylida.
:loop
for %%F in (data\bot.log) do if %%~zF gtr 5000000 move /y data\bot.log data\bot.old.log >nul
.venv\Scripts\python.exe main.py >> data\bot.log 2>&1
echo %date% %time% Bot to'xtadi, 10 soniyadan keyin qayta yoqiladi...
ping -n 11 127.0.0.1 >nul
goto loop
