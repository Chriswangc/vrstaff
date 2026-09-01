@echo off
setlocal EnableDelayedExpansion
REM ============================================================
REM VRstaff launcher (Windows entry). The real logic lives in
REM start.sh and requires Git Bash (comes with "Git for Windows").
REM
REM Usage: double-click this file, or run from cmd:
REM   start.bat            (same as: start)
REM   start.bat stop
REM   start.bat status
REM   start.bat logs backend
REM   start.bat seed
REM
REM NOTE: this file must stay pure ASCII. Do NOT add Chinese
REM comments here -- cmd.exe parses .bat with the ANSI/GBK code
REM page and UTF-8 Chinese bytes will break the parser.
REM ============================================================

REM Show UTF-8 output from start.sh correctly in the console
chcp 65001 >nul

REM ---- Locate Git Bash (avoid WSL's System32\bash.exe) ----
set "BASH_EXE="

if exist "%ProgramFiles%\Git\bin\bash.exe" set "BASH_EXE=%ProgramFiles%\Git\bin\bash.exe"

if not defined BASH_EXE if exist "%ProgramFiles(x86)%\Git\bin\bash.exe" set "BASH_EXE=%ProgramFiles(x86)%\Git\bin\bash.exe"

if not defined BASH_EXE if exist "%LOCALAPPDATA%\Programs\Git\bin\bash.exe" set "BASH_EXE=%LOCALAPPDATA%\Programs\Git\bin\bash.exe"

if not defined BASH_EXE (
    for /f "delims=" %%i in ('where bash 2^>nul') do (
        echo %%i | findstr /i /c:"system32" >nul || set "BASH_EXE=%%i"
    )
)

if not defined BASH_EXE (
    echo [ERROR] Git Bash not found.
    echo.
    echo Please install "Git for Windows" first:
    echo   https://git-scm.com/download/win
    echo.
    echo Note: WSL bash ^(C:\Windows\System32\bash.exe^) is NOT supported,
    echo because it cannot run scripts from Windows paths like D:\...
    echo.
    pause
    exit /b 1
)

echo [INFO] Using Git Bash: %BASH_EXE%
echo.

REM "%~dp0start.sh" = full path of start.sh next to this .bat
"%BASH_EXE%" "%~dp0start.sh" %*

REM Keep the window open so errors are readable when double-clicked
echo.
pause