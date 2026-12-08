@echo off
setlocal
pushd "%~dp0" || exit /b 1
".venv\Scripts\python.exe" -B -m icd %*
set "icd_status=%errorlevel%"
popd
exit /b %icd_status%
