"""Autoguardado: una copia de lo que aún no se ha guardado, por si el programa o el equipo se cuelga.

La copia se escribe en la carpeta de datos del programa, no encima del archivo de la clase, y se
borra en cuanto deja de hacer falta (al guardar, o al salir normalmente). Si al arrancar queda una
de una vez anterior es que el programa no llegó a cerrarse bien: ``adopt`` la pasa a Documentos.
"""
from __future__ import annotations

import logging
import os
import shutil
import threading
import uuid
from datetime import datetime
from typing import Callable

from PySide6.QtCore import QObject, QTimer

from . import session

log = logging.getLogger(__name__)

AUTOSAVE_MS = 30_000  # lo máximo que se pierde si el equipo se apaga de golpe
RETRY_MS = 1_500      # si justo se está dibujando, se espera a que termine el trazo
PREFIX = "autoguardado "
RECOVERED_PREFIX = "Recuperada "
_STAMP = "%Y-%m-%d %H-%M-%S"


def recovered_name(when: datetime, name: str = "") -> str:
    """«Recuperada 2026-12-23 10-45-00 - Fracciones.pizarra» (sin nombre si no tenía archivo)."""
    return RECOVERED_PREFIX + when.strftime(_STAMP) + (f" - {name}" if name else "") + session.FILE_EXTENSION


def original_name(path: str) -> str:
    """Nombre de la clase dentro del de una copia recuperada («» si no tenía)."""
    stem = os.path.splitext(os.path.basename(path))[0]
    return stem.partition(" - ")[2]


def free_path(folder: str, name: str) -> str:
    stem, ext = os.path.splitext(name)
    path, n = os.path.join(folder, name), 2
    while os.path.exists(path):
        path, n = os.path.join(folder, f"{stem} ({n}){ext}"), n + 1
    return path


class AutoSaver(QObject):
    """``snapshot()`` devuelve ``(firma, páginas, pantallas, nombre)``, None si no hay nada que
    guardar o False si ahora no es buen momento. La firma cambia cuando cambia el contenido."""

    def __init__(self, folder: str, snapshot: Callable[[], object], on_error: Callable[[str], None],
                 parent: QObject | None = None):
        super().__init__(parent)
        self.folder = folder
        self._snapshot = snapshot
        self._on_error = on_error
        self._prefix = PREFIX + datetime.now().strftime(_STAMP) + f" {uuid.uuid4().hex[:6]}"  # (esta ejecución)
        self._saved = None  # firma de lo último que se copió bien
        self._path: str | None = None
        self._thread: threading.Thread | None = None
        self._result: tuple | None = None  # lo deja el hilo: (firma, ruta, error)
        self._warned = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._tick)

    def start(self) -> None:
        self._timer.start(AUTOSAVE_MS)

    def _tick(self) -> None:
        self._timer.start(AUTOSAVE_MS if self.save() else RETRY_MS)

    def save(self) -> bool:
        """Empieza a guardar una copia si hay cambios. False: conviene volver a intentarlo pronto."""
        if self._thread is not None and self._thread.is_alive():
            return False
        self._collect()
        snap = self._snapshot()
        if snap is False:
            return False
        if snap is None or snap[0] == self._saved:
            return True
        sign, pages, screens, name = snap
        path = os.path.join(self.folder, self._prefix + (f" - {name}" if name else "") + session.FILE_EXTENSION)

        def work():  # (en otro hilo: solo datos de Python, nada de ventanas)
            try:
                os.makedirs(self.folder, exist_ok=True)
                session.save_session(path, pages, screens, trim=False)
                self._result = (sign, path, None)
            except Exception as exc:
                log.exception("No se pudo autoguardar")
                self._result = (sign, path, str(exc))

        self._thread = threading.Thread(target=work, name="autoguardado")
        self._thread.start()
        return True

    def _collect(self) -> None:
        """Recoge el resultado del último guardado (en el hilo principal)."""
        self._thread = None
        result, self._result = self._result, None
        if result is None:
            return
        sign, path, error = result
        if error is None:
            if self._path not in (None, path):
                self._remove(self._path)  # (la clase cambió de nombre)
            self._saved, self._path = sign, path
            self._warned = False
        elif not self._warned:  # se avisa una vez, no cada medio minuto
            self._warned = True
            self._on_error(error)

    def wait(self) -> None:
        if self._thread is not None:
            self._thread.join()
        self._collect()

    def discard(self) -> None:
        """La copia ya no hace falta (se guardó, o se decidió no guardar)."""
        self.wait()
        if self._path is not None:
            self._remove(self._path)
        self._path = self._saved = None

    def stop(self) -> None:
        self._timer.stop()
        self.wait()

    def adopt(self, documents: str) -> list[str]:
        """Copias que dejó una ejecución que no se cerró bien: pasan a ``documents`` con nombre
        «Recuperada …». Devuelve sus rutas, de la más antigua a la más reciente."""
        found = []
        try:
            names = os.listdir(self.folder)
        except OSError:
            return []
        for name in names:
            if not name.startswith(PREFIX) or name.startswith(self._prefix):
                continue
            path = os.path.join(self.folder, name)
            if not name.endswith(session.FILE_EXTENSION):
                self._remove(path)  # .tmp: una escritura que quedó a medias (la anterior está entera)
                continue
            try:
                found.append((os.path.getmtime(path), path))
            except OSError:
                continue
        out = []
        for mtime, path in sorted(found):
            target = free_path(documents, recovered_name(datetime.fromtimestamp(mtime), original_name(path)))
            try:
                shutil.move(path, target)
                out.append(target)
            except OSError:  # (Documentos lleno o sin permisos: se usa donde está)
                log.exception("No se pudo pasar la copia a Documentos")
                out.append(path)
        return out

    @staticmethod
    def _remove(path: str) -> None:
        try:
            os.remove(path)
        except OSError:
            log.warning("No se pudo borrar la copia %s", path)
