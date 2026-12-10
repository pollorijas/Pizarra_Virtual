import os
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if sys.platform == "win32" and os.environ["QT_QPA_PLATFORM"].startswith("offscreen"):
    # Sin esto, Qt «offscreen» en Windows no encuentra ninguna fuente y el texto no se dibuja
    # (igual que en tools/build_manual.py): las pruebas usan las fuentes reales de Windows.
    os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication

    if sys.platform == "win32" and os.environ.get("PIZARRA_TOUCH") == "1":
        # Pantalla táctil virtual (la de los toques inyectados en las pruebas nativas): debe existir
        # antes de crear la aplicación para que Qt la detecte y entregue eventos táctiles. Se usa
        # solo en su propio paso de pruebas: con ella, el ratón simulado de las demás no llega igual.
        import ctypes
        import warnings
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        user32.InitializeTouchInjection.argtypes = [ctypes.c_uint32, wintypes.DWORD]
        user32.InitializeTouchInjection.restype = wintypes.BOOL
        if not user32.InitializeTouchInjection(10, 0x3):  # TOUCH_FEEDBACK_NONE
            warnings.warn(f"No se pudo crear la pantalla táctil virtual (error {ctypes.GetLastError()})")

    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    yield app


@pytest.fixture
def ctrl(qapp, tmp_path, monkeypatch):
    from PySide6.QtCore import QSettings

    from pizarra_virtual.app import Controller

    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "AppData" / "Local"))
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    # Las pruebas usan la barra avanzada (la básica se elige sola en pantallas bajas como la de
    # pruebas; tiene sus propias pruebas)
    settings.setValue("basic_toolbar", "false")
    c = Controller(qapp, settings=settings, enable_hotkeys=False, enable_tray=False)
    try:
        c.start()
        qapp.processEvents()
        yield c
    finally:  # aunque falle el arranque, no quedan ventanas abiertas para las pruebas siguientes
        c.shutdown()
        qapp.processEvents()


@pytest.fixture(autouse=True)
def _clean_clipboard():
    """Vacía el portapapeles al terminar cada prueba (si la prueba creó la aplicación Qt).

    Si al salir de Python queda en el portapapeles un QMimeData puesto con setMimeData, PySide
    se cierra con una violación de segmento (la aplicación nunca lo hace: solo lee el portapapeles).
    """
    yield
    from PySide6.QtGui import QGuiApplication

    if QGuiApplication.instance() is not None:
        QGuiApplication.clipboard().clear()


@pytest.fixture
def touch(qapp):
    """Pantalla táctil de prueba (para QTest.touchEvent)."""
    from PySide6.QtGui import QInputDevice
    from PySide6.QtTest import QTest

    return QTest.createTouchDevice(QInputDevice.DeviceType.TouchScreen)
