@echo off
chcp 65001 > nul
title 통영예선 안전점검 서버
cd /d "%~dp0"
echo ============================================
echo  통영예선 안전점검 관리 시스템
echo  선원용:  http://localhost:5000
echo  관리자:  http://localhost:5000/admin
echo ============================================
python server.py
pause
