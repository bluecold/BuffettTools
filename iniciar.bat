@echo off
setlocal
title Buffett Lens
cd /d "%~dp0"
set "PORT=8010"
if not "%~1"=="" set "PORT=%~1"

set "PY="
py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 && set "PY=python"
if not defined PY (
  echo No se ha encontrado Python 3.10 o superior.
  echo Instalalo desde https://www.python.org/downloads/ y marca "Add python.exe to PATH".
  pause
  exit /b 1
)

echo Iniciando Buffett Lens... Para detenerlo, cierra esta ventana o pulsa Ctrl+C.
%PY% app.py --port %PORT% --open
if errorlevel 1 pause
