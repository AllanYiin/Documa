@echo off
setlocal
set "ELECTRON_RUN_AS_NODE=1"
"%~dp0LingXi Lexicon Studio.exe" "%~dp0resources\app\desktop\batch.mjs" migrate-emotions %*
exit /b %ERRORLEVEL%
