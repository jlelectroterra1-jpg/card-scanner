@echo off
cd /d "%~dp0"
title Card Scanner web app
python webapp.py
if errorlevel 1 pause
