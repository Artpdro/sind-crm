@echo off
setlocal EnableExtensions
cd /d "%~dp0backend"
title Tavares de Melo - Copia de seguranca

rem ---- 1) Python 3.12 ou mais novo ----
set "PY="
for %%V in (3.13 3.12 3.14) do (
  if not defined PY ( py -%%V -c "import sys" >nul 2>&1 && set "PY=py -%%V" )
)
if not defined PY ( python -c "import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)" >nul 2>&1 && set "PY=python" )
if not defined PY (
  echo.
  echo  [ERRO] Python 3.12 ou mais novo nao foi encontrado neste computador.
  echo.
  echo  Instale em https://www.python.org/downloads/windows/
  echo  e MARQUE a opcao "Add python.exe to PATH" na primeira tela do instalador.
  echo  Depois abra este arquivo de novo.
  echo.
  pause
  exit /b 1
)

rem ---- 2) Ambiente proprio do sistema (criado so na primeira vez) ----
if not exist ".venv-win\Scripts\python.exe" (
  echo Preparando o sistema pela primeira vez. Isso leva alguns minutos e precisa de internet...
  %PY% -m venv .venv-win || goto :falhou
)
set "VPY=%CD%\.venv-win\Scripts\python.exe"
fc /b requirements.txt ".venv-win\requisitos-instalados.txt" >nul 2>&1
if errorlevel 1 (
  echo Instalando/atualizando os componentes do sistema...
  "%VPY%" -m pip install --disable-pip-version-check -q --upgrade pip
  "%VPY%" -m pip install --disable-pip-version-check -q -r requirements.txt || goto :falhou
  copy /y requirements.txt ".venv-win\requisitos-instalados.txt" >nul
)
set PYTHONUTF8=1
set PYTHONDONTWRITEBYTECODE=1
chcp 65001 >nul

"%VPY%" -m scripts.backup --manter 14
echo.
echo  Copia de seguranca feita na pasta backend\backups.
echo  Guarde uma copia FORA deste computador (HD externo, pendrive ou nuvem privada).
pause
exit /b 0

:falhou
echo.
echo  [ERRO] Nao foi possivel preparar o sistema. Verifique a internet e tente de novo.
echo  Se continuar, envie uma foto desta janela para o suporte.
pause
exit /b 1
