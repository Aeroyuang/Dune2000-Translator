@echo off
chcp 65001 >nul
title Dune 2000 Translator
cd /d "%~dp0"
"C:\Users\ASUS\AppData\Local\Programs\Python\Python312\python.exe" translator.py
pause
