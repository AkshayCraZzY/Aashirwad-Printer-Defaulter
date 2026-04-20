@echo off
REM ============================================================
REM  Aashirwad Printer Defaulter - Remove Startup Script
REM  Made by Akshay
REM ============================================================
REM  Double-click this file to remove the logon persistence.
REM  After removal, the printer defaulter will NO longer run
REM  automatically when you log in.
REM
REM  You can re-enable it by running the main tool again.
REM ============================================================

echo.
echo ============================================================
echo   Removing startup persistence...
echo ============================================================
echo.

"%~dp0AashirwadPrinterDefaulter.exe" --remove-startup

pause
