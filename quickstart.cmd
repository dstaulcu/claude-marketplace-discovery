@echo off
setlocal
if "%CONDA_EXE%"=="" set CONDA_EXE=C:\ProgramData\miniconda3\Scripts\conda.exe
set PYTHONNOUSERSITE=1

"%CONDA_EXE%" env create -f environment.yml -n mpdiscover || "%CONDA_EXE%" env update -f environment.yml -n mpdiscover
if errorlevel 1 exit /b 1

set PREFIX_FILE=%TEMP%\mpdiscover_prefix.txt
"%CONDA_EXE%" run -n mpdiscover python -c "import sys; print(sys.prefix)" > "%PREFIX_FILE%"
set /p ENV_PREFIX=<"%PREFIX_FILE%"
del "%PREFIX_FILE%" 2>nul
set EXE=%ENV_PREFIX%\Scripts\cc-marketplace-discover.exe

if not exist "%EXE%" (
  echo Environment created, but the executable was not found at: %EXE%
  exit /b 1
)

echo.
echo Environment ready: %ENV_PREFIX%
echo Executable:        %EXE%
echo.
echo Try:  "%EXE%" discover --help
