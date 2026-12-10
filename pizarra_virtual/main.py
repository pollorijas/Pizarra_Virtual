"""Punto de entrada de la aplicación."""
from __future__ import annotations

import logging
import os
import sys
import traceback

from . import APP_NAME, __version__

log = logging.getLogger("pizarra_virtual")


def _log_dir() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".cache")
    path = os.path.join(base, "PizarraVirtual")
    os.makedirs(path, exist_ok=True)
    return path


def setup_logging() -> str | None:
    """Registro en ``pizarra.log``. Se abre añadiendo al final: una segunda instancia (o el
    autodiagnóstico) no borra el registro de la que ya está abierta. La instancia que arranca de
    verdad lo vacía después con ``restart_log_file`` (así no crece sin fin)."""
    handlers: list[logging.Handler] = []
    path = None
    try:
        path = os.path.join(_log_dir(), "pizarra.log")
        handlers.append(logging.FileHandler(path, encoding="utf-8", mode="a"))
    except OSError:
        pass
    if sys.stderr is not None:  # en el .exe sin consola stderr es None
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    return path


MAX_ERROR_DIALOGS = 5  # errores distintos que se avisan con un cuadro; el resto, solo en el registro
_errors = {"open": False, "pending": False, "shown": set()}


def _show_error(text: str) -> None:
    """Cuadro de error siempre encima (la pizarra y la barra también lo están y lo taparían)."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QMessageBox

    _errors["open"] = True
    try:
        box = QMessageBox(QMessageBox.Icon.Critical, APP_NAME, text)
        box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        box.exec()
    finally:
        _errors["open"] = False


def _report_error(exc_type, exc, tb) -> None:
    log.critical("Error no controlado:\n%s", "".join(traceback.format_exception(exc_type, exc, tb)))
    # No retener las variables de los marcos del error (p. ej. un QPainter que quedó activo)
    for name in ("last_type", "last_value", "last_traceback", "last_exc"):
        if hasattr(sys, name):
            setattr(sys, name, None)
    try:
        traceback.clear_frames(tb)
    except Exception:
        pass
    try:
        from PySide6.QtCore import QThread, QTimer
        from PySide6.QtWidgets import QApplication

        if QApplication.instance() is None:
            return
        # Un error que se repite (en un temporizador, al pintar...) se avisa una sola vez, nunca
        # con un cuadro encima de otro ni con uno nuevo cada vez que se cierra el anterior.
        key = f"{exc_type.__name__}: {exc}"
        if (_errors["open"] or _errors["pending"] or key in _errors["shown"]
                or len(_errors["shown"]) >= MAX_ERROR_DIALOGS):
            return
        _errors["shown"].add(key)
        text = (f"Se produjo un error inesperado:\n{exc}\n\n"
                f"Detalles en {os.path.join(_log_dir(), 'pizarra.log')}")
        if QThread.currentThread().loopLevel() > 0:
            # Fuera del evento que falló (p. ej. un paintEvent): un cuadro modal dentro de él
            # volvería a pintar y a fallar.
            _errors["pending"] = True

            def show():
                _errors["pending"] = False
                _show_error(text)

            QTimer.singleShot(0, show)
        else:
            _show_error(text)
    except Exception:
        pass


def _install_excepthook() -> None:
    sys.excepthook = _report_error


def restart_log_file() -> None:
    """Empieza el registro de cero (solo la instancia que se queda abierta)."""
    root = logging.getLogger()
    for h in list(root.handlers):
        if isinstance(h, logging.FileHandler):
            try:
                new = logging.FileHandler(h.baseFilename, encoding="utf-8", mode="w")
            except OSError:
                continue
            new.setFormatter(h.formatter)
            new.setLevel(h.level)
            root.removeHandler(h)
            h.close()
            root.addHandler(new)


def _install_translations(app) -> None:
    """Traduce los diálogos estándar de Qt (selector de color, etc.) al español."""
    from PySide6.QtCore import QLibraryInfo, QLocale, QTranslator

    path = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    loaded = []
    for name in ("qtbase", "qt"):
        tr = QTranslator(app)
        if tr.load(QLocale("es"), name, "_", path):
            app.installTranslator(tr)
            loaded.append(name)
    if not loaded:
        log.warning("No se encontraron las traducciones de Qt en %s: los diálogos saldrán en inglés", path)


ALREADY_RUNNING_MS = 10000  # el aviso se cierra solo: este segundo proceso nunca queda abierto


def _already_running(app) -> None:
    """Aviso de que ya hay otra Pizarra abierta: encima de todo (la pizarra abierta también lo
    está y lo taparía) y con cierre automático."""
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtWidgets import QMessageBox

    box = QMessageBox(QMessageBox.Icon.Information, APP_NAME, "Pizarra Virtual ya se está ejecutando.\n"
                      "Búscala en el área de notificación (junto al reloj).")
    box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
    QTimer.singleShot(ALREADY_RUNNING_MS, box.accept)
    box.exec()


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    setup_logging()
    _install_excepthook()
    log.info("%s %s iniciando (Python %s, %s)", APP_NAME, __version__, sys.version.split()[0], sys.platform)

    if "--selftest" in argv:
        from .selftest import run

        return run()

    from PySide6.QtCore import QDir, QLockFile, Qt
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QApplication

    from . import icons, winutil
    from .app import Controller

    # Qt 6 ya es "Per-Monitor DPI Aware v2" en Windows; además se evita redondear el
    # factor de escala (125 %, 150 %, 175 %) para que el lienzo coincida píxel a píxel.
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    winutil.set_app_user_model_id("PizarraVirtual.Desktop.1")

    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setOrganizationName("PizarraVirtual")
    app.setApplicationVersion(__version__)
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(icons.app_icon())
    app.setStyle("Fusion")
    _install_translations(app)

    lock = QLockFile(os.path.join(QDir.tempPath(), "pizarra_virtual.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        if lock.error() == QLockFile.LockError.LockFailedError:  # otra instancia lo tiene
            _already_running(app)
            return 0
        # No se pudo crear el bloqueo (carpeta temporal sin permisos...): se arranca igual
        log.warning("No se pudo comprobar si ya hay otra instancia (error %s)", lock.error())
    restart_log_file()
    log.info("%s %s iniciando (Python %s, %s)", APP_NAME, __version__, sys.version.split()[0], sys.platform)

    ctrl = Controller(app)
    ctrl.start()
    rc = app.exec()
    lock.unlock()
    log.info("Saliendo (código %s)", rc)
    return rc


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
