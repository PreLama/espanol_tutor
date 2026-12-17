@echo off
rem ASCII only: cmd.exe reads this file in the OEM code page
set "ESPANOL_REPO=__REPO__"
set "ESPANOL_REF=__REF__"
set "ESPANOL_AISLAR=__AISLAR__"
set "ESPANOL_CARPETA=%~dp0."
rem one line: the update rewrites this file, cmd must not read further from it
powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://raw.githubusercontent.com/__REPO__/__REF__/instalar.ps1 | iex" & pause & exit /b
