@echo off
setlocal enabledelayedexpansion
title Multi-Exchange Options Data Collector
color 0A

:MENU
cls
echo.
echo ╔══════════════════════════════════════════════════════════════╗
echo ║            Multi-Exchange Options Data Collector             ║
echo ╠══════════════════════════════════════════════════════════════╣
echo ║  MCX Commodities:                                            ║
echo ║    [1]  CRUDEOIL                                             ║
echo ║    [2]  NATURALGAS                                           ║
echo ║    [3]  GOLD                                                 ║
echo ║    [4]  SILVER                                               ║
echo ╠══════════════════════════════════════════════════════════════╣
echo ║  NSE Index Options:                                          ║
echo ║    [5]  NIFTY                                                ║
echo ║    [6]  BANKNIFTY                                            ║
echo ║    [7]  FINNIFTY                                             ║
echo ║    [8]  MIDCPNIFTY                                           ║
echo ╠══════════════════════════════════════════════════════════════╣
echo ║  BSE Index Options:                                          ║
echo ║    [9]  SENSEX                                               ║
echo ║    [10] BANKEX                                               ║
echo ╠══════════════════════════════════════════════════════════════╣
echo ║  Batch Operations:                                           ║
echo ║    [11] All MCX Commodities                                  ║
echo ║    [12] All NSE Indices                                      ║
echo ║    [13] All BSE Indices                                      ║
echo ║    [14] ALL Underlyings                                      ║
echo ╠══════════════════════════════════════════════════════════════╣
echo ║    [15] Custom Days (default: 7)                             ║
echo ║    [0]  Exit                                                 ║
echo ╚══════════════════════════════════════════════════════════════╝
echo.

set "DAYS=7"
set /p CHOICE="Enter your choice [0-15]: "

if "%CHOICE%"=="0" goto EXIT
if "%CHOICE%"=="1" set "CMD=crude" & goto COLLECT
if "%CHOICE%"=="2" set "CMD=gas" & goto COLLECT
if "%CHOICE%"=="3" set "CMD=gold" & goto COLLECT
if "%CHOICE%"=="4" set "CMD=silver" & goto COLLECT
if "%CHOICE%"=="5" set "CMD=nifty" & goto COLLECT
if "%CHOICE%"=="6" set "CMD=banknifty" & goto COLLECT
if "%CHOICE%"=="7" set "CMD=finnifty" & goto COLLECT
if "%CHOICE%"=="8" set "CMD=midcap" & goto COLLECT
if "%CHOICE%"=="9" set "CMD=sensex" & goto COLLECT
if "%CHOICE%"=="10" set "CMD=bankex" & goto COLLECT
if "%CHOICE%"=="11" goto COLLECT_MCX
if "%CHOICE%"=="12" goto COLLECT_NSE
if "%CHOICE%"=="13" goto COLLECT_BSE
if "%CHOICE%"=="14" set "CMD=all" & goto COLLECT
if "%CHOICE%"=="15" goto SET_DAYS

echo Invalid choice. Please try again.
timeout /t 2 >nul
goto MENU

:SET_DAYS
echo.
set /p DAYS="Enter number of days to collect (default 7): "
if "%DAYS%"=="" set "DAYS=7"
echo Days set to: %DAYS%
timeout /t 1 >nul
goto MENU

:COLLECT
echo.
echo ══════════════════════════════════════════════════════════════
echo   Collecting data for: %CMD% (Last %DAYS% days)
echo ══════════════════════════════════════════════════════════════
echo.
cd /d "%~dp0..\backend\src\data"
python run_collector.py --days %DAYS% %CMD%
goto DONE

:COLLECT_MCX
echo.
echo ══════════════════════════════════════════════════════════════
echo   Collecting ALL MCX Commodities (Last %DAYS% days)
echo ══════════════════════════════════════════════════════════════
echo.
cd /d "%~dp0..\backend\src\data"
for %%U in (crude gas gold silver) do (
    echo.
    echo --- Collecting %%U ---
    python run_collector.py --days %DAYS% %%U
)
goto DONE

:COLLECT_NSE
echo.
echo ══════════════════════════════════════════════════════════════
echo   Collecting ALL NSE Indices (Last %DAYS% days)
echo ══════════════════════════════════════════════════════════════
echo.
cd /d "%~dp0..\backend\src\data"
for %%U in (nifty banknifty finnifty midcap) do (
    echo.
    echo --- Collecting %%U ---
    python run_collector.py --days %DAYS% %%U
)
goto DONE

:COLLECT_BSE
echo.
echo ══════════════════════════════════════════════════════════════
echo   Collecting ALL BSE Indices (Last %DAYS% days)
echo ══════════════════════════════════════════════════════════════
echo.
cd /d "%~dp0..\backend\src\data"
for %%U in (sensex bankex) do (
    echo.
    echo --- Collecting %%U ---
    python run_collector.py --days %DAYS% %%U
)
goto DONE

:DONE
echo.
echo ══════════════════════════════════════════════════════════════
echo   Data collection completed!
echo ══════════════════════════════════════════════════════════════
echo.
set /p CONTINUE="Press Enter to return to menu or type 'exit' to quit: "
if /i "%CONTINUE%"=="exit" goto EXIT
goto MENU

:EXIT
echo.
echo Goodbye!
timeout /t 1 >nul
exit /b 0
