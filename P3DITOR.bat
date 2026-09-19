@echo off
rem P3DITOR - vozidlovy rezim: spusti lokalni server a otevre editor v prohlizeci.
rem   P3DITOR.bat                      prazdny editor, model otevres tlacitkem "Otevrit .p3d"
rem   P3DITOR.bat cesta\k\modelu.p3d   rovnou s modelem
rem Claude editor ovlada pres: py p3ditor_ctl.py help
cd /d "%~dp0"
py mlod_edit.py serve %*
pause
