@echo off
REM ============================================================
REM  BUILD SCRIPT - Aashirwad Printer Defaulter
REM  Made by Akshay
REM  Packages printer_manager.py into a standalone .exe
REM ============================================================
REM
REM  Prerequisites:
REM    - Python 3.9+ installed and on PATH
REM    - Run this script from the project directory
REM
REM  Output:
REM    dist\AashirwadPrinterDefaulter\AashirwadPrinterDefaulter.exe
REM    (copy config.ini next to the .exe before distributing)
REM
REM ============================================================

echo.
echo ============================================================
echo   Aashirwad Printer Defaulter - Build Script
echo   Made by Akshay
echo ============================================================
echo.

REM -- Step 1: Install dependencies --------------------------------
echo [1/3] Installing dependencies...
pip install -r requirements.txt
if %ERRORLEVEL% NEQ 0 (
    echo ERROR: pip install failed. Ensure Python and pip are on PATH.
    pause
    exit /b 1
)
echo.

REM -- Step 2: Run PyInstaller -------------------------------------
echo [2/3] Building .exe with PyInstaller...
pyinstaller ^
    --name AashirwadPrinterDefaulter ^
    --onedir ^
    --console ^
    --noconfirm ^
    --clean ^
    --hidden-import=win32print ^
    --hidden-import=win32api ^
    --hidden-import=pywintypes ^
    printer_manager.py

if %ERRORLEVEL% NEQ 0 (
    echo ERROR: PyInstaller build failed.
    pause
    exit /b 1
)
echo.

REM -- Step 3: Copy config.ini alongside the .exe -----------------
echo [3/3] Copying config.ini to output directory...
copy /Y config.ini dist\AashirwadPrinterDefaulter\config.ini
copy /Y remove_startup.bat dist\AashirwadPrinterDefaulter\remove_startup.bat
echo.

echo ============================================================
echo   BUILD COMPLETE
echo ============================================================
echo.
echo   Output directory: dist\AashirwadPrinterDefaulter\
echo   Executable:       dist\AashirwadPrinterDefaulter\AashirwadPrinterDefaulter.exe
echo   Config file:      dist\AashirwadPrinterDefaulter\config.ini
echo   Removal tool:     dist\AashirwadPrinterDefaulter\remove_startup.bat
echo.
echo   To distribute:
echo     1. Copy the entire dist\AashirwadPrinterDefaulter\ folder
echo     2. Edit config.ini with the target printer name
echo     3. Double-click AashirwadPrinterDefaulter.exe to run
echo.
echo   NOTE: If you prefer a single .exe file, replace
echo         --onedir with --onefile in this script.
echo         (Startup will be slower but distribution is easier.)
echo ============================================================
echo.
pause
