@echo off
rem Launcher for rig_layer_tool.
rem   rig_layer_tool.bat          start Maya 2027 and open the layer dialog
rem   rig_layer_tool.bat test     run the offline validation (no Maya needed)
rem   rig_layer_tool.bat help     usage
rem Branches use labels on purpose: %ERRORLEVEL% inside an if block is expanded
rem before the block runs and would report the wrong exit code.
rem CRLF line endings are required, otherwise goto cannot find labels late in the file.
setlocal
set "TOOL_DIR=%~dp0"
if "%TOOL_DIR:~-1%"=="\" set "TOOL_DIR=%TOOL_DIR:~0,-1%"
set "RIG_LAYER_TOOL_DIR=%TOOL_DIR%"

if /I "%~1"=="help" goto help
if /I "%~1"=="test" goto test
if not "%~1"=="" goto unknown
goto launch

:help
echo rig_layer_tool.bat          start Maya 2027 and open the layer dialog
echo rig_layer_tool.bat test     run the offline validation, no Maya needed
echo rig_layer_tool.bat help     this text
echo Set MAYA_EXE if Maya 2027 is not in the default folder.
exit /b 0

:test
where python >nul 2>&1
if errorlevel 1 goto nopython
python "%TOOL_DIR%\run.py" selftest
exit /b %ERRORLEVEL%

:nopython
echo python was not found on PATH.
exit /b 1

:unknown
echo unknown argument: %~1
call "%~f0" help
exit /b 2

:launch
rem Only Maya 2027 is auto detected. Set MAYA_EXE for any other version.
if not defined MAYA_EXE if exist "%ProgramFiles%\Autodesk\Maya2027\bin\maya.exe" set "MAYA_EXE=%ProgramFiles%\Autodesk\Maya2027\bin\maya.exe"
if not defined MAYA_EXE goto nomaya
start "" "%MAYA_EXE%" -script "%TOOL_DIR%\launch.mel"
exit /b 0

:nomaya
echo Maya 2027 was not found at "%ProgramFiles%\Autodesk\Maya2027\bin\maya.exe".
echo Set MAYA_EXE to the full path of maya.exe, for example:
echo   set MAYA_EXE=C:\Program Files\Autodesk\Maya2027\bin\maya.exe
exit /b 1
