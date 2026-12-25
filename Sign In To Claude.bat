@echo off
cd /d "%~dp0"
python -c "import advisor; advisor.sign_in()"
if errorlevel 1 pause
