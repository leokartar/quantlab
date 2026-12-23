@echo off
rem Opens the QuantLab manager. install.sh writes .ql_bash.cmd with the bash to use.
cd /d "%~dp0"
set "QL_BASH=%ProgramFiles%\Git\bin\bash.exe"
if exist ".ql_bash.cmd" call ".ql_bash.cmd"
if not exist "%QL_BASH%" (
  echo Bash was not found. Run install.sh again from Git Bash.
  pause
  exit /b 1
)
set CHERE_INVOKING=1
"%QL_BASH%" -l ql.sh manager
pause
