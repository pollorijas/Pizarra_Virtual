@echo off
rem Compila dist\PizarraVirtual.exe en Windows 10/11.
rem Requisitos: Python 3.10 - 3.13 de 64 bits (https://www.python.org/downloads/windows/).
setlocal
cd /d "%~dp0"

rem Se prefiere una version compatible con PySide6 6.8 (la mas nueva de 3.13 a 3.10)
set "PY="
for %%v in (3.13 3.12 3.11 3.10) do (
    if not defined PY py -%%v -c "" >nul 2>nul && set "PY=py -%%v"
)
if not defined PY set "PY=python"

if not exist ".venv\Scripts\python.exe" (
    echo Creando entorno virtual .venv con %PY% ...
    %PY% -m venv .venv || goto :error
)
call ".venv\Scripts\activate.bat" || goto :error
python -c "import struct, sys; sys.exit(0 if struct.calcsize('P') == 8 and (3, 10) <= sys.version_info[:2] <= (3, 13) else 1)"
if errorlevel 1 (
    echo El entorno .venv no usa Python 3.10 - 3.13 de 64 bits. Borra la carpeta .venv e instala esa version.
    goto :error
)

python -m pip install --upgrade pip || goto :error
pip install -r requirements.txt -r requirements-dev.txt || goto :error

pyinstaller --noconfirm --clean PizarraVirtual.spec || goto :error

rem Autodiagnostico del ejecutable (el mismo que en la compilacion automatica)
start "" /wait "dist\PizarraVirtual.exe" --selftest
if errorlevel 1 (
    echo El autodiagnostico del .exe fallo: revisa %LOCALAPPDATA%\PizarraVirtual\pizarra.log
    goto :error
)

for /f "usebackq delims=" %%v in (`python -c "import pizarra_virtual; print(pizarra_virtual.__version__)"`) do set "VER=%%v"

rem Manual de usuario (PDF) y paquete .zip con el ejecutable y el manual
set "QT_QPA_PLATFORM=offscreen"
python tools\build_manual.py --out "dist\Manual de usuario.pdf" || goto :error
set "QT_QPA_PLATFORM="
powershell -NoProfile -Command "Compress-Archive -Force -Path 'dist\PizarraVirtual.exe','dist\Manual de usuario.pdf' -DestinationPath 'dist\PizarraVirtual-v%VER%.zip'" || goto :error

echo.
echo Listo: %CD%\dist\PizarraVirtual-v%VER%.zip  (PizarraVirtual.exe + Manual de usuario.pdf)
exit /b 0

:error
echo.
echo Se produjo un error durante la compilacion.
exit /b 1
