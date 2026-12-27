"""Controlador principal: herramientas, páginas e historial, modos, efectos de presentación,
sesiones, capturas, bandeja del sistema y atajos."""
from __future__ import annotations

import html
import json
import logging
import os
import sys
import uuid
from datetime import datetime

from PySide6.QtCore import (
    QBuffer, QEvent, QIODevice, QObject, QPointF, QRectF, QSettings, QStandardPaths, Qt, QTimer, Signal,
)
from PySide6.QtGui import QAction, QColor, QCursor, QGuiApplication, QImage, QPainter
from PySide6.QtWidgets import (
    QApplication, QDialog, QDialogButtonBox, QFileDialog, QInputDialog, QMenu, QMessageBox, QSystemTrayIcon,
    QTextBrowser, QVBoxLayout,
)
from shiboken6 import isValid

from . import __version__, autosave, capture, icons, instruments, keyview, render, session, touchcontact, winutil
from .hotkeys import MOD_ALT, MOD_CONTROL, MOD_SHIFT, GlobalHotkeys
from . import templates
from .items import (
    ClearItem, DeleteItem, DuplicateItem, ImageItem, NoteItem, StampItem, TextEditItem, TextItem, TransformItem,
    resolve_items,
)
from .timer import TimerWindow
from .overlay import Overlay, make_stamp_cursor, make_tool_cursor, now_ms
from .session import Page
from .toolbar import Toolbar
from .tools import (
    BACKGROUNDS, BRUSH_LABELS, CURTAIN_SIDES, DEFAULT_COLOR, EXTRA_SHAPES, NOTE_COLORS, PATTERNS, POLYGON_SIDES,
    STAMPS, TOOL_SPECS, BrushType, Tool, adapt_color,
)

log = logging.getLogger(__name__)

CAPTURE_DELAY_MS = 250  # tiempo para que Windows retire la superposición antes de capturar
EFFECTS_INTERVAL_MS = 16

VK_D, VK_F, VK_H, VK_K, VK_M, VK_R, VK_S, VK_Z = 0x44, 0x46, 0x48, 0x4B, 0x4D, 0x52, 0x53, 0x5A
TOUCH_SCALE = 1.45  # tamaño de los botones y zonas de agarre en el modo táctil
BASIC_TOOLBAR_BELOW = 900  # px: en pantallas más bajas la barra empieza en su versión básica

SPOTLIGHT_MIN, SPOTLIGHT_MAX, SPOTLIGHT_DEFAULT = 60, 600, 170
SPOTLIGHT_SHAPES = {"circle": "Círculo", "rect": "Rectángulo"}
MANUAL_NAME = "Manual de usuario.pdf"
PDF_SCALE, PDF_MAX_SIDE = 2.0, 3000  # resolución de las páginas del PDF
NOTICE_BOX_MS = 15000  # sin bandeja del sistema, el aviso de error se cierra solo


def screen_key(screen) -> str:
    """Nombre estable de una pantalla (para asociarle sus dibujos al volver a abrir una sesión)."""
    if screen.name():
        return screen.name()
    ident = "-".join(x for x in (screen.manufacturer(), screen.model(), screen.serialNumber()) if x)
    if ident:
        return ident
    geo = screen.geometry()
    return f"pantalla-{geo.x()},{geo.y()}"


def documents_dir() -> str:
    base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation) or os.path.expanduser("~")
    path = os.path.join(base, "Pizarra Virtual")
    try:
        os.makedirs(path, exist_ok=True)
    except OSError:
        return base
    return path


def manual_path() -> str | None:
    """El manual va junto al ejecutable (zip de la versión) o en dist/ al compilar."""
    here = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))
    for folder in (here, os.path.join(os.path.dirname(here), "dist")):
        path = os.path.join(folder, MANUAL_NAME)
        if os.path.isfile(path):
            return path
    return None


class Controller(QObject):
    state_changed = Signal()

    def __init__(self, app: QApplication, settings: QSettings | None = None,
                 enable_hotkeys: bool = True, enable_tray: bool = True):
        super().__init__()
        self.app = app
        self.settings = settings or QSettings("PizarraVirtual", "PizarraVirtual")

        # Páginas (cada una con su historial, fondo y pauta)
        self.pages: list[Page] = [Page()]
        self.page_index = 0
        self.session_path: str | None = None
        self._dirty = False
        self._edits = 0  # cambios hechos (para no guardar dos copias de recuperación iguales)
        self._recovered_edits = -1
        self._own_recoveries: list[str] = []  # copias «Recuperada» hechas en esta ejecución
        self._recovery_open: str | None = None  # copia recuperada que se está usando (se borra al guardar)
        self._recovery_box: QMessageBox | None = None  # pregunta de recuperación abierta
        self._suggested_name = ""  # nombre que se propone al guardar una clase recuperada

        # Estado de herramientas
        self.tool = Tool.BRUSH
        self.brush_type = BrushType.HARD
        self.color = QColor(DEFAULT_COLOR)
        self.sizes = {t: s.default_size for t, s in TOOL_SPECS.items()}
        self.opacities = {t: s.default_opacity for t, s in TOOL_SPECS.items()}
        self.fill_shapes = False
        self.text_bold = False
        self.stamp_kind = "check"
        self.recognize_shapes = False  # «Formas perfectas»: opción que se activa a voluntad
        self.timer_window: TimerWindow | None = None
        self.extra_shape = Tool.HEXAGON  # última figura elegida en «Más figuras»
        self.spotlight_radius = SPOTLIGHT_DEFAULT
        self.spotlight_shape = "circle"  # "circle" o "rect" (franja, p. ej. para leer línea a línea)
        self.note_color = "yellow"  # papel de las notas adhesivas nuevas
        self.curtain_side = "top"  # lado desde el que se descubre la cortina
        self.show_keys = False  # mostrar en pantalla los atajos de teclado que se pulsan
        # Modo táctil: barra con botones grandes. Por defecto, activo si hay pantalla táctil.
        self._touch_chosen = self._basic_chosen = False  # el usuario eligió el modo (si no, se detecta)
        self.touch_mode = winutil.has_touch_screen()
        # Barra básica (lo más usado). Por defecto, en pantallas bajas (p. ej. notebooks de 1366x768),
        # donde la barra completa no cabe en una columna.
        self.basic_toolbar = self._short_screen()
        self._load_settings()

        # Estado de la aplicación
        self.drawing = True
        self.visible = True
        self._resume_drawing = True  # modo que había al ocultar la pizarra (vuelve al mostrarla)
        self.toolbar_scale: float | None = None  # tamaño reducido de la barra en pantallas muy bajas
        self.toolbar_fitted_height = 0
        self._rebuilding = self._refit = False
        self._touch_hint = False  # recién activado el modo táctil: avisar si los botones no caben grandes
        self._zoom_restore: dict | None = None  # modo que había al empezar el zoom (vuelve al salir)
        self.spotlight = False
        self.highlight = False
        self.text_editor: Overlay | None = None
        self._capturing = False
        self._shutting_down = False
        self._close_pending = False
        self.overlays: dict[str, Overlay] = {}
        self.last_capture: str | None = None

        # Efectos animados (foco, resaltado del cursor, láser): un único temporizador.
        self._fx_timer = QTimer(self)
        self._fx_timer.setInterval(EFFECTS_INTERVAL_MS)
        self._fx_timer.timeout.connect(self._tick)
        self._prev_buttons = (False, False)
        self.button_state = self._system_buttons
        self.key_state = lambda: winutil.pressed_keys(keyview.KEYS)  # teclas pulsadas (se sustituye en pruebas)
        self._key_watcher = keyview.KeyWatcher()
        self._crop: dict | None = None  # recorte en curso: destino y estado a restaurar
        self._timer_was_visible = False  # (el temporizador se oculta durante las capturas)
        self._message_is_capture = False  # el último aviso es de una captura (clic: abre la carpeta)
        self._rebuild_pending = False
        self._touch_contacts = touchcontact.install()  # tamaño real de los toques (palma)

        self.autosaver = autosave.AutoSaver(winutil.app_data_dir(), self._autosave_snapshot,
                                            self._on_autosave_error, self)
        self.toolbar = Toolbar(self)
        self.hotkeys = GlobalHotkeys(self) if enable_hotkeys else None
        self._tray_wanted = enable_tray
        self.tray = self._build_tray() if enable_tray and QSystemTrayIcon.isSystemTrayAvailable() else None

        for s in QGuiApplication.screens():
            self._add_screen(s)
        app.screenAdded.connect(self._on_screen_added)
        app.screenRemoved.connect(self._remove_screen)
        app.installEventFilter(self)  # teclado para la herramienta Texto
        app.aboutToQuit.connect(self._on_about_to_quit)
        app.commitDataRequest.connect(self._on_commit_data)  # Windows se apaga o se cierra la sesión
        self.state_changed.connect(self.toolbar.sync)

    # ================================================================== arranque / salida

    def start(self) -> None:
        for ov in self.overlays.values():
            ov.show()
        self.toolbar.restore_position()
        self.toolbar.show()
        self._raise_toolbar(activate=True)
        self._changed()
        failed = self._register_hotkeys()
        if self.tray is not None:
            self.tray.show()
        # Un solo aviso (un globo nuevo reemplaza al anterior y el primero no llegaría a leerse)
        title = "Pizarra Virtual activa"
        msg = "Ctrl+Alt+D activa/desactiva el dibujo. Ctrl+Alt+H oculta la pizarra."
        self._set_recovered_list(self._recovered_list() + self.autosaver.adopt(documents_dir()))
        self.autosaver.start()
        if failed:
            msg += "\nNo se pudieron registrar: " + ", ".join(failed) + " (en uso por otra app)."
        if self.tray is not None:
            self.notify(title, msg)
        if self._recovered_list():
            QTimer.singleShot(0, self.ask_recovery)

    def ask_recovery(self) -> None:
        """Pregunta (en un cuadro que no desaparece solo) si se recupera el trabajo sin guardar de
        la última vez. No bloquea el arranque; si no se llega a responder, se pregunta la próxima vez."""
        found = [path for path in self._recovered_list() if os.path.isfile(path)]
        if not found or self._shutting_down:
            self._set_recovered_list([])
            return
        path = max(found, key=os.path.getmtime)
        when = datetime.fromtimestamp(os.path.getmtime(path)).strftime("%d-%m-%Y a las %H:%M")
        name = autosave.original_name(path)
        what = f"la clase «{name}»" if name else "una clase que no tenía nombre"
        text = f"La última vez quedó trabajo sin guardar de {what}, del {when}."
        info = "Si ahora no la recuperas, queda en la carpeta Documentos\\Pizarra Virtual, con un nombre " \
               "que empieza por «Recuperada»."
        if len(found) > 1:
            info += f" Allí hay {len(found) - 1} más."
        box = QMessageBox(QMessageBox.Icon.Question, "Recuperar trabajo sin guardar", text,
                          QMessageBox.StandardButton.NoButton, self.toolbar)
        box.setInformativeText(info)
        yes = box.addButton("Recuperar", QMessageBox.ButtonRole.AcceptRole)
        later = box.addButton("Ahora no", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(yes)
        box.setEscapeButton(later)
        box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

        def answered(button):
            self._set_recovered_list([])
            if button is yes:
                self.open_session(path)

        box.buttonClicked.connect(answered)
        self._recovery_box = box
        box.open()

    def quit(self) -> None:
        self._finish_all()
        if not self.confirm_discard("salir"):
            return
        self._drop_backups()  # se guardó, o se eligió no guardar
        self.toolbar.save_position()
        self._save_settings()
        self.shutdown()
        self.app.quit()

    @property
    def shutting_down(self) -> bool:
        return self._shutting_down

    def request_close(self) -> None:
        """Una ventana recibió la orden de cerrarse (Alt+F4, barra de tareas...).

        Cerrar solo esa ventana dejaría el resto de la pizarra (siempre encima) sobre el
        escritorio y sin barra para salir, así que se cierra el programa completo.
        Se difiere para no salir desde dentro del closeEvent y para agrupar varias peticiones.
        """
        if self._shutting_down or self._close_pending:
            return
        self._close_pending = True

        def run():
            self._close_pending = False
            self.quit()

        QTimer.singleShot(0, run)

    def _on_about_to_quit(self) -> None:
        # El programa termina por otra vía (p. ej. al cerrar la sesión de Windows)
        if not self._shutting_down:
            try:
                self.save_recovery()
                self.toolbar.save_position()
                self._save_settings()
            finally:
                self.shutdown()

    def _on_commit_data(self, _manager=None) -> None:
        """Windows va a cerrar la sesión o apagarse: no hay tiempo de preguntar, así que lo que no
        se guardó se guarda en una copia aparte (nunca encima del archivo de la sesión)."""
        try:
            self.save_recovery()
            self._save_settings()
        except Exception:  # pragma: no cover
            log.exception("No se pudo guardar al cerrar la sesión de Windows")

    def save_recovery(self) -> str | None:
        """Guarda los cambios sin guardar en «Documentos\\Pizarra Virtual\\Recuperada …» y lo
        avisa al volver a abrir el programa."""
        self._finish_all()
        if not self.dirty or not self.has_content():
            self.autosaver.discard()
            return None
        if self._recovered_edits == self._edits:
            return None  # ya se guardó una copia y no cambió nada desde entonces
        name = autosave.recovered_name(datetime.now(), self.file_name())
        try:
            path = session.save_session(autosave.free_path(documents_dir(), name), self.pages, self.screen_keys(),
                                        trim=False)
        except (OSError, ValueError):
            log.exception("No se pudo guardar la copia de recuperación")
            return None
        # (sigue «sin guardar»: si Windows no llega a cerrarse, al salir se pregunta como siempre)
        self._recovered_edits = self._edits
        self._own_recoveries.append(path)
        self._set_recovered_list([x for x in self._recovered_list() if x != path] + [path])
        self.autosaver.discard()  # (la copia de Documentos la reemplaza)
        log.info("Cambios sin guardar copiados en %s", path)
        return path

    def _recovered_list(self) -> list[str]:
        value = self.settings.value("recovered_session")
        if not value:
            return []
        if isinstance(value, (list, tuple)):
            return [str(v) for v in value if v]
        return [line for line in str(value).splitlines() if line]

    def _set_recovered_list(self, paths: list[str]) -> None:
        if paths:
            self.settings.setValue("recovered_session", "\n".join(paths))
        else:
            self.settings.remove("recovered_session")
        self.settings.sync()

    def _drop_backups(self) -> None:
        """Lo sin guardar ya se guardó (o se eligió no guardarlo): sobran las copias de esta ejecución."""
        self.autosaver.discard()
        for path in self._own_recoveries:
            try:
                os.remove(path)
            except OSError:
                log.info("No se borró la copia %s", path)
        if self._own_recoveries:
            self._set_recovered_list([x for x in self._recovered_list() if x not in self._own_recoveries])
        self._own_recoveries = []

    def _autosave_snapshot(self):
        """Lo que hay que autoguardar, con el texto que se esté escribiendo (ver ``AutoSaver``)."""
        if self._shutting_down or not (self.dirty or self.text_editor is not None):
            return None
        if self._capturing or any(ov.drawing_busy for ov in self.overlays.values()):
            return False
        # (copia de las listas: los elementos del historial no se modifican, así que otro hilo los puede leer)
        pages = [Page(history=list(pg.history), background=pg.background, pattern=pg.pattern) for pg in self.pages]
        writing = None
        for key, ov in self.overlays.items():
            item = ov.text_in_progress()
            if item is not None:
                pages[self.page_index].history.append((key, item))
                writing = repr(item)
        if not any(pg.history for pg in pages) or (writing is None and self._recovered_edits == self._edits):
            return None
        return (self._edits, writing), pages, self.screen_keys(), self.file_name()

    def _on_autosave_error(self, error: str) -> None:
        self.notify("No se puede autoguardar", f"{error}\nGuarda la clase con Ctrl+S.", error=True)

    def shutdown(self) -> None:
        """Libera atajos, temporizadores y ventanas (al salir; también lo usan las pruebas)."""
        if self._shutting_down:
            return
        self._shutting_down = True
        self.autosaver.stop()
        if self._recovery_box is not None and isValid(self._recovery_box):
            self._recovery_box.close()  # (sin responder: se vuelve a preguntar la próxima vez)
        self._recovery_box = None
        self._fx_timer.stop()
        self.app.removeEventFilter(self)
        touchcontact.uninstall(self._touch_contacts)
        if self.hotkeys is not None:
            self.hotkeys.close()
        if self.tray is not None:
            self.tray.hide()
        for ov in list(self.overlays.values()):
            ov.close()
        self.overlays.clear()
        if self.timer_window is not None:
            self.timer_window.close()
            self.timer_window.deleteLater()
            self.timer_window = None
        self.toolbar.close()

    def _register_hotkeys(self) -> list[str]:
        if self.hotkeys is None or not self.hotkeys.available:
            return []
        combos = [
            (MOD_CONTROL | MOD_ALT, VK_D, "Ctrl+Alt+D", self.toggle_drawing),
            (MOD_CONTROL | MOD_ALT, VK_H, "Ctrl+Alt+H", self.toggle_visible),
            (MOD_CONTROL | MOD_ALT, VK_Z, "Ctrl+Alt+Z", self.toggle_zoom),
            (MOD_CONTROL | MOD_ALT, VK_S, "Ctrl+Alt+S", lambda: self.capture(with_drawing=True)),
            (MOD_CONTROL | MOD_ALT | MOD_SHIFT, VK_S, "Ctrl+Alt+Shift+S",
             lambda: self.capture(with_drawing=False)),
            (MOD_CONTROL | MOD_ALT, VK_F, "Ctrl+Alt+F", self.toggle_spotlight),
            (MOD_CONTROL | MOD_ALT, VK_M, "Ctrl+Alt+M", self.toggle_highlight),
            (MOD_CONTROL | MOD_ALT, VK_K, "Ctrl+Alt+K", self.toggle_show_keys),
            (MOD_CONTROL | MOD_ALT, VK_R, "Ctrl+Alt+R", lambda: self.start_crop()),
        ]
        return [label for mods, vk, label, fn in combos
                if not self.hotkeys.register(mods, vk, self._guarded_hotkey(fn))]

    def _guarded_hotkey(self, fn):
        """Los atajos globales no actúan con un cuadro de diálogo abierto (guardar, color…) ni
        mientras se toma una captura: dejarían la pantalla congelada o la barra en la captura."""
        def run():
            if self._shutting_down or self._capturing or QApplication.activeModalWidget() is not None:
                return
            fn()
        return run

    # ================================================================== pantallas

    def _add_screen(self, screen) -> Overlay:
        key = screen_key(screen)
        while key in self.overlays:
            key += "+"
        ov = Overlay(self, screen, key)
        self.overlays[key] = ov
        return ov

    def _on_screen_added(self, screen) -> None:
        ov = self._add_screen(screen)
        if self.visible:
            ov.show()
            self._raise_toolbar()

    def _remove_screen(self, screen) -> None:
        for key, ov in list(self.overlays.items()):
            if ov.screen_ref is screen:
                if ov.crop_active:  # recortando en esa pantalla: se cancela y se vuelve al modo anterior
                    self.crop_finished(ov, None)
                ov.finish_current()
                del self.overlays[key]
                # Sin close(): el closeEvent de la pizarra cierra el programa entero (es el Alt+F4),
                # y desconectar un monitor o un proyector no debe cerrar nada.
                ov.hide()
                ov.deleteLater()
        self._changed()

    def overlay_for_screen(self, screen) -> Overlay | None:
        for ov in self.overlays.values():
            if ov.screen_ref is screen:
                return ov
        return None

    def current_screen(self):
        return QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()

    def screen_keys(self) -> list[str]:
        """Claves de pantalla con la principal primero."""
        primary = self.overlay_for_screen(QGuiApplication.primaryScreen())
        keys = list(self.overlays)
        if primary is not None:
            keys.remove(primary.key)
            keys.insert(0, primary.key)
        return keys

    # ================================================================== herramientas

    def size_for(self, tool: Tool) -> int:
        return self.sizes[tool]

    @property
    def dirty(self) -> bool:
        """Hay cambios sin guardar."""
        return self._dirty

    @dirty.setter
    def dirty(self, value: bool) -> None:
        if value:
            self._edits += 1
        changed = self._dirty != bool(value)
        self._dirty = bool(value)
        if changed:
            self._show_file_state()

    def has_content(self) -> bool:
        return any(pg.has_content() for pg in self.pages)

    def file_name(self) -> str:
        """Nombre de la clase abierta, sin carpeta ni extensión («» si aún no tiene)."""
        if self.session_path:
            return os.path.splitext(os.path.basename(self.session_path))[0]
        return self._suggested_name

    def file_state(self) -> str:
        """P. ej. «Fracciones — cambios sin guardar»."""
        name = self.file_name() if self.session_path else "Clase sin nombre"
        if self.dirty:
            return f"{name} — cambios sin guardar"
        return f"{name} — guardada" if self.session_path else f"{name} — sin cambios"

    def _show_file_state(self) -> None:
        self.toolbar.sync_title()
        if self.tray is not None:
            self.tray.setToolTip(f"Pizarra Virtual {__version__}\n{self.file_state()}")

    def opacity_for(self, tool: Tool) -> int:
        return self.opacities[tool]

    def set_tool(self, tool: Tool) -> None:
        tool = Tool(tool)
        if tool in EXTRA_SHAPES:
            self.extra_shape = tool
        if tool != Tool.TEXT:
            self._finish_all()
        else:  # (un texto abierto sigue abierto, pero la selección ya no tiene sentido)
            for ov in self.overlays.values():
                ov.clear_selection()
        self.tool = tool
        if not self.drawing:
            self.set_drawing(True)
        self._changed(cursor=True, repaint=True)

    def set_stamp_kind(self, kind: str) -> None:
        if kind in STAMPS:
            self.stamp_kind = kind
            self.set_tool(Tool.STAMP)
            self._changed(cursor=True)

    # ---- temporizador

    def _timer(self) -> TimerWindow:
        if self.timer_window is None:
            self.timer_window = TimerWindow()
        win = self.timer_window
        if not win.isVisible():
            win.place_on(self.current_screen())
            win.show()
        win.raise_()
        return win

    def start_timer(self, seconds: float) -> None:
        self._timer().start_countdown(seconds)

    def start_stopwatch(self) -> None:
        self._timer().start_stopwatch()

    def ask_timer(self) -> None:
        minutes, ok = QInputDialog.getInt(self.toolbar, "Temporizador", "Minutos:", 5, 1, 300, 1)
        if ok:
            self.start_timer(minutes * 60)

    def hide_timer(self) -> None:
        if self.timer_window is not None:
            self.timer_window.close()

    @property
    def timer_visible(self) -> bool:
        return self.timer_window is not None and self.timer_window.isVisible()

    def set_recognize_shapes(self, on: bool) -> None:
        self.recognize_shapes = bool(on)
        self._changed()

    def toggle_recognize_shapes(self) -> None:
        self.set_recognize_shapes(not self.recognize_shapes)
        self.notify("Formas perfectas " + ("activadas" if self.recognize_shapes else "desactivadas"),
                    "Las líneas, círculos, rectángulos y polígonos dibujados a mano se convierten en figuras."
                    if self.recognize_shapes else "Los trazos se quedan tal como los dibujas.")

    def cycle_stamp(self) -> None:
        """Tecla S: elige la herramienta Sellos; si ya está elegida, pasa al siguiente sello."""
        if self.tool != Tool.STAMP:
            self.set_tool(Tool.STAMP)
            return
        order = list(STAMPS)
        self.set_stamp_kind(order[(order.index(self.stamp_kind) + 1) % len(order)])

    def cycle_polygon(self) -> None:
        """Tecla P: pentágono → hexágono → octágono."""
        order = list(POLYGON_SIDES)
        if self.tool in order:
            self.set_tool(order[(order.index(self.tool) + 1) % len(order)])
        else:
            self.set_tool(self.extra_shape if self.extra_shape in order else Tool.HEXAGON)

    def next_stamp_number(self) -> int:
        """Siguiente número para el sello «número» en la página (sigue la cuenta tras deshacer).
        Cuenta los sellos que se ven: no los eliminados ni los de antes de «Borrar todo»."""
        items = resolve_items([item for _, item in self.history])
        nums = [int(i.label) for i in items if isinstance(i, StampItem) and i.kind == "number"
                and i.label.isascii() and i.label.isdigit()]
        return max(nums, default=0) + 1

    def make_stamp(self, x: float, y: float) -> StampItem:
        label = str(self.next_stamp_number()) if self.stamp_kind == "number" else ""
        return StampItem(self.stamp_kind, self.color.getRgb(), float(self.sizes[Tool.STAMP]),
                         self.opacities[Tool.STAMP] / 100.0, x, y, label)

    @property
    def note_rgba(self) -> tuple:
        return NOTE_COLORS.get(self.note_color, NOTE_COLORS["yellow"])[1]

    def set_note_color(self, key: str) -> None:
        """Elige el papel de las notas (y cambia el de la nota que se está escribiendo)."""
        if key not in NOTE_COLORS:
            return
        self.note_color = key
        ed = self.text_editor
        if ed is not None and isinstance(ed.editing_text, NoteItem):
            ed.editing_text.color = self.note_rgba
            ed.restyle_text(self.color.getRgb(), ed.editing_text.size, ed.editing_text.bold)
        elif self.tool != Tool.NOTE:
            self.set_tool(Tool.NOTE)
        self._changed()

    def insert_template(self, key: str) -> None:
        """Inserta una plantilla centrada en la pantalla donde está el cursor (un solo paso de deshacer)."""
        if key not in templates.TEMPLATES:
            return
        self._finish_all()
        if not self.visible:
            self._set_visible(True)
        ov = self.overlay_for_screen(self.current_screen()) or next(iter(self.overlays.values()), None)
        if ov is None:
            return
        if ov.zoom_active:
            ov.end_zoom()
        w, h = ov.width(), ov.height()
        area = QRectF(w * 0.08, h * 0.1, w * 0.84, h * 0.8)
        line = max(2.0, min(6.0, float(self.sizes[Tool.RECT])))
        group = templates.build(key, area, self.color.getRgb(), line)
        self.push(ov.key, group)
        ov.apply_item(group)
        # Lista para escribir: con Texto, un clic sobre cualquier rótulo lo edita.
        self.set_tool(Tool.TEXT)
        self.notify("Plantilla insertada", templates.TEMPLATES[key][0] + ". Haz clic en un texto para cambiarlo; "
                    "Ctrl+Z la quita.")

    def set_brush_type(self, bt: BrushType) -> None:
        self.brush_type = BrushType(bt)
        if self.tool != Tool.BRUSH:
            self.set_tool(Tool.BRUSH)
        self._changed(cursor=True)

    def cycle_brush_type(self) -> None:
        order = list(BRUSH_LABELS)
        nxt = order[(order.index(self.brush_type) + 1) % len(order)] if self.tool == Tool.BRUSH else self.brush_type
        self.set_brush_type(nxt)

    def set_color(self, color: QColor) -> None:
        c = QColor(color)
        c.setAlpha(255)
        self.color = c
        self._restyle_text()
        self._changed()

    def set_size(self, value: int) -> None:
        spec = TOOL_SPECS[self.tool]
        self.sizes[self.tool] = max(spec.min_size, min(spec.max_size, int(value)))
        self._restyle_text()
        self._changed(cursor=True)

    def step_size(self, direction: int) -> None:
        cur = self.sizes[self.tool]
        step = max(1, round(cur * 0.12))
        self.set_size(cur + step * (1 if direction > 0 else -1))

    def set_opacity(self, value: int) -> None:
        self.opacities[self.tool] = max(5, min(100, int(value)))
        self._restyle_text()
        self._changed()

    def step_opacity(self, direction: int) -> None:
        self.set_opacity(self.opacities[self.tool] + (5 if direction > 0 else -5))

    def set_fill(self, on: bool) -> None:
        self.fill_shapes = bool(on)
        self._changed()

    def set_text_bold(self, on: bool) -> None:
        self.text_bold = bool(on)
        self._restyle_text()
        self._changed()

    def _text_tool_for(self, item) -> Tool:
        """Herramienta cuyo tamaño de letra se usa con ese texto (Texto o Nota adhesiva)."""
        if self.tool in (Tool.TEXT, Tool.NOTE):
            return self.tool
        return Tool.NOTE if isinstance(item, NoteItem) else Tool.TEXT

    def _restyle_text(self) -> None:
        ed = self.text_editor
        if ed is not None and ed.editing_text is not None:
            tool = self._text_tool_for(ed.editing_text)
            ed.restyle_text(self.color.getRgb(), float(self.sizes[tool]), self.text_bold,
                            self.opacities[Tool.TEXT] / 100.0)

    def adopt_text_style(self, item) -> None:
        """Al abrir un texto ya escrito, la barra muestra su color, tamaño, opacidad y negrita.

        En una nota adhesiva solo se adoptan el tamaño y la negrita (la letra es siempre oscura).
        """
        tool = self._text_tool_for(item)
        spec = TOOL_SPECS[tool]
        self.sizes[tool] = max(spec.min_size, min(spec.max_size, int(round(item.size))))
        self.text_bold = bool(item.bold)
        if isinstance(item, NoteItem):
            key = next((k for k, (_l, rgba) in NOTE_COLORS.items() if tuple(rgba) == tuple(item.color)), None)
            if key:
                self.note_color = key
        else:
            self.color = QColor(*item.rgba[:3])
            self.opacities[Tool.TEXT] = max(5, min(100, int(round(item.opacity * 100))))
        self._changed(cursor=True)

    # ---- fondo y pauta (de la página actual)

    @property
    def background(self) -> str:
        return self.page.background

    @property
    def pattern(self) -> str:
        return self.page.pattern

    def set_background(self, key: str) -> None:
        if key in BACKGROUNDS and key != self.page.background:
            self.page.background = key
            self.dirty = True
            self._adapt_color()
            self._changed(repaint=True)

    def _adapt_color(self) -> None:
        """Pasa el color rápido elegido al tono que se lee sobre el fondo de esta página. Solo para
        lo que se dibuje desde ahora: lo ya dibujado no cambia."""
        self.color = QColor(adapt_color(self.color.name(), self.background))

    def set_pattern(self, key: str) -> None:
        if key in PATTERNS and key != self.page.pattern:
            self.page.pattern = key
            self.dirty = True
            self._changed(repaint=True)

    def background_color(self, interactive: bool) -> QColor:
        b = self.background
        if b == "white":
            return QColor(255, 255, 255)
        if b == "chalk":
            return QColor(31, 58, 46)
        if b == "dim":
            return QColor(0, 0, 0, 140)
        # Transparente. En modo dibujo se usa alfa 1/255 (invisible) para que Windows
        # entregue los clics a la superposición en lugar de a la ventana de debajo.
        return QColor(0, 0, 0, 1) if interactive else QColor(0, 0, 0, 0)

    def refresh_cursor(self, ov: Overlay) -> None:
        if self.drawing:
            size = self.sizes[self.tool] * ov.zoom_factor  # con zoom el trazo se ve más grande
            if self.tool == Tool.STAMP:
                ov.setCursor(make_stamp_cursor(self.make_stamp(0, 0), size, ov.devicePixelRatioF() or 1.0))
            else:
                ov.setCursor(make_tool_cursor(self.tool, size, ov.devicePixelRatioF() or 1.0))
        else:
            ov.unsetCursor()

    def _changed(self, cursor: bool = False, repaint: bool = False) -> None:
        if cursor:
            for ov in self.overlays.values():
                self.refresh_cursor(ov)
        if repaint:
            for ov in self.overlays.values():
                ov.update()
        if self.needs_effects:
            self.ensure_ticking()
        self.state_changed.emit()
        self._update_tray()

    # ================================================================== modos

    def set_drawing(self, on: bool) -> None:
        on = bool(on)
        if not on and self.crop_active:  # en «Ratón libre» no puede quedar la pantalla congelada
            self.abort_crop()
        if on and not self.visible:
            self._set_visible(True)
        if not on:
            self._zoom_restore = None  # (se eligió el modo: al salir del zoom no hay nada que restaurar)
        self.drawing = on
        for ov in self.overlays.values():
            ov.apply_input_mode()
        # Cambiar el modo de entrada puede reordenar las ventanas «siempre encima» y dejar
        # la barra debajo de la hoja: se vuelve a subir ahora y tras procesar ese cambio.
        self._raise_toolbar(activate=on)
        self._changed(repaint=True)

    def _ensure_toolbar_active(self) -> None:
        """Tras ocultar la barra (captura, zoom, recorte) Windows puede dar el foco a otra
        aplicación y negar que se recupere: Esc y lo que se escribe irían a esa otra ventana."""
        if not self._shutting_down and self.toolbar.isVisible() and self.drawing:
            winutil.bring_to_foreground(int(self.toolbar.winId()))

    def _keep_toolbar_on_top(self) -> None:
        if not self._shutting_down and self.toolbar.isVisible():
            self.toolbar.raise_()
        if not self._shutting_down and self.timer_visible:
            self.timer_window.raise_()

    @property
    def sheet_visible(self) -> bool:
        """La hoja de fondo (color y pauta) solo se muestra en modo «Dibujando»."""
        return self.drawing

    def toggle_drawing(self) -> None:
        self.set_drawing(not self.drawing or not self.visible)

    def _set_visible(self, on: bool) -> None:
        self.visible = on
        for ov in self.overlays.values():
            if on:
                ov.show()
            else:
                ov.finish_current()
                ov.hide()
        if on:
            self._raise_toolbar()

    def toggle_visible(self) -> None:
        if self.crop_active:
            self.abort_crop()
        if self.visible:
            before, self._zoom_restore = self._zoom_restore, None
            self._hide_board(before["drawing"] if before is not None else self.drawing)
        else:
            self._set_visible(True)
            self.set_drawing(self._resume_drawing)

    def use_mouse(self) -> None:
        """«Ratón libre», mostrando la pizarra si estaba oculta."""
        if not self.visible:
            self._set_visible(True)
        self.set_drawing(False)

    def _hide_board(self, resume_drawing: bool) -> None:
        """Oculta la pizarra; al mostrarla vuelve a «Dibujando» o a «Ratón libre»."""
        for ov in self.overlays.values():
            ov.end_zoom()
        self._set_visible(False)
        self.drawing = False
        self._resume_drawing = resume_drawing
        self._changed()

    def _restore_mode(self, state: dict) -> None:
        """Vuelve al modo que había antes de un recorte o de un zoom."""
        if not state["visible"]:
            self._hide_board(self._resume_drawing)
        elif not state["drawing"]:
            self.set_drawing(False)

    def escape(self) -> None:
        """Esc: cancela el recorte, sale del zoom o quita la selección; si no, pasa a «Ratón libre»."""
        if self.crop_active:
            self.cancel_crop()
        elif self.zoom_active:
            self.exit_zoom()
        elif self.has_selection:
            for ov in self.overlays.values():
                ov.clear_selection()
        else:
            self.set_drawing(False)

    # ================================================================== texto

    def begin_text_edit(self, ov: Overlay) -> None:
        if self.text_editor is not None and self.text_editor is not ov:
            self.text_editor.finish_current()
        self.text_editor = ov
        # El teclado llega a la barra (la pizarra no toma el foco); se asegura que esté activa.
        self._raise_toolbar(activate=True)

    def end_text_edit(self, ov: Overlay) -> None:
        if self.text_editor is ov:
            self.text_editor = None

    def eventFilter(self, obj, ev):  # noqa: N802 (API de Qt)
        """Mientras se escribe un texto, todas las teclas van al texto (no a los atajos)."""
        if self.text_editor is not None and ev.type() in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress):
            if QApplication.activeModalWidget() is not None or QApplication.activePopupWidget() is not None:
                return False  # p. ej. el selector de color o un menú abierto
            win = QApplication.activeWindow()
            if win is not None and win is not self.toolbar and win not in self.overlays.values():
                return False  # otra ventana del programa (p. ej. el temporizador) usa sus teclas
            if ev.key() == Qt.Key.Key_F4 and ev.modifiers() & Qt.KeyboardModifier.AltModifier:
                return False  # Alt+F4 siempre cierra el programa, también mientras se escribe
            if ev.type() == QEvent.Type.ShortcutOverride:
                ev.accept()  # impide que la tecla dispare un atajo; llegará como pulsación
                return True
            self.text_editor.text_key(ev)
            return True
        return super().eventFilter(obj, ev)

    # ================================================================== efectos de presentación

    @property
    def needs_effects(self) -> bool:
        return (self.spotlight or self.highlight or self.show_keys
                or (self.tool == Tool.LASER and self.drawing and self.visible))

    def ensure_ticking(self) -> None:
        if not self._fx_timer.isActive():
            # Lo que esté pulsado ahora (p. ej. el clic que activó «Resaltar») no es un clic nuevo
            self._prev_buttons = self.button_state()
            self._fx_timer.start()
            self._tick()

    @staticmethod
    def _system_buttons() -> tuple[bool, bool]:
        """(izquierdo, derecho) pulsados en todo el sistema, también sobre otras aplicaciones."""
        if winutil.IS_WINDOWS:
            return winutil.mouse_buttons()
        b = QGuiApplication.mouseButtons()
        return bool(b & Qt.MouseButton.LeftButton), bool(b & Qt.MouseButton.RightButton)

    def _tick(self) -> None:
        now = now_ms()
        gpos = QCursor.pos()
        left, right = self.button_state()
        clicks = []
        if left and not self._prev_buttons[0]:
            clicks.append("left")
        if right and not self._prev_buttons[1]:
            clicks.append("right")
        self._prev_buttons = (left, right)
        if self.show_keys:
            keys = self._key_watcher.update(self.key_state())
            if keys:
                ov = self.overlay_for_screen(self.current_screen())
                if ov is not None:
                    for label in keys:
                        ov.show_key(label, now)
        animating = False
        for ov in self.overlays.values():
            if ov.isVisible():
                animating = ov.effects_tick(now, gpos, clicks) or animating
        if not (animating or self.needs_effects):
            self._fx_timer.stop()

    def toggle_spotlight(self) -> None:
        self.spotlight = not self.spotlight
        if self.spotlight and not self.visible:
            self._set_visible(True)
        self._changed(repaint=True)

    def set_spotlight_shape(self, shape: str) -> None:
        if shape in SPOTLIGHT_SHAPES and shape != self.spotlight_shape:
            self.spotlight_shape = shape
            self._changed(repaint=True)

    def toggle_spotlight_shape(self) -> None:
        """Cambia la forma del foco (círculo ↔ rectángulo) y lo activa si estaba apagado."""
        self.set_spotlight_shape("rect" if self.spotlight_shape == "circle" else "circle")
        if not self.spotlight:
            self.toggle_spotlight()

    def step_spotlight(self, direction: int) -> None:
        r = self.spotlight_radius * (1.15 if direction > 0 else 1 / 1.15)
        self.spotlight_radius = int(max(SPOTLIGHT_MIN, min(SPOTLIGHT_MAX, r)))
        self._changed(repaint=True)

    def toggle_highlight(self) -> None:
        self.highlight = not self.highlight
        if not self.highlight:
            for ov in self.overlays.values():
                ov.clear_ripples()
        self._changed(repaint=True)

    # ---- modo táctil

    def touch_contact_size(self) -> float:
        """Ancho (píxeles físicos) del toque que acaba de empezar, si Windows lo informa; si no, 0."""
        return self._touch_contacts.recent_size() if self._touch_contacts is not None else 0.0

    @property
    def touch_scale(self) -> float:
        return TOUCH_SCALE if self.touch_mode else 1.0

    def set_touch_mode(self, on: bool) -> None:
        """Modo táctil: barra con botones, letras y menús más grandes, y zonas de agarre más anchas.

        Los gestos (dos dedos: deshacer, tres: rehacer, pellizcar con zoom) funcionan siempre.
        La barra se reconstruye a su nuevo tamaño (después de terminar el clic que lo pidió).
        """
        on = bool(on)
        if on == self.touch_mode:
            return
        self.touch_mode = on
        self._touch_hint = on
        self.toolbar_scale = None
        self._touch_chosen = True
        self.settings.setValue("touch_mode", "true" if on else "false")
        self._schedule_toolbar_rebuild()
        self._changed(cursor=True, repaint=True)

    def toggle_touch_mode(self) -> None:
        self.set_touch_mode(not self.touch_mode)

    @staticmethod
    def _short_screen() -> bool:
        screen = QGuiApplication.primaryScreen()
        return screen is not None and screen.availableGeometry().height() < BASIC_TOOLBAR_BELOW

    def set_basic_toolbar(self, on: bool) -> None:
        """Barra básica (solo lo más usado, más pequeña) o avanzada (todas las opciones)."""
        on = bool(on)
        if on == self.basic_toolbar:
            return
        self.basic_toolbar = on
        self.toolbar_scale = None
        self._basic_chosen = True
        self.settings.setValue("basic_toolbar", "true" if on else "false")
        self._schedule_toolbar_rebuild()
        self._changed()

    def toggle_basic_toolbar(self) -> None:
        self.set_basic_toolbar(not self.basic_toolbar)

    def fit_toolbar(self, scale: float, height: int) -> None:
        """La barra pide otro tamaño de botones para caber en una pantalla de ``height`` px útiles."""
        self.toolbar_scale = scale
        self.toolbar_fitted_height = height
        if self._rebuilding:
            self._refit = True  # (_rebuild_toolbar la vuelve a hacer antes de mostrarla)
        else:
            self._schedule_toolbar_rebuild()

    def _schedule_toolbar_rebuild(self) -> None:
        """Reconstruye la barra después de terminar el clic que lo pidió (una sola vez aunque se
        pida varias veces seguidas)."""
        if not self._rebuild_pending:
            self._rebuild_pending = True
            QTimer.singleShot(0, self._rebuild_toolbar)

    def _rebuild_toolbar(self) -> None:
        self._rebuild_pending = False
        if self._shutting_down:
            return
        if (QGuiApplication.mouseButtons() & Qt.MouseButton.LeftButton
                or any(d.isVisible() for d in self.toolbar.findChildren(QDialog))):
            # Se está arrastrando la barra (cambiarla cortaría el arrastre) o tiene un cuadro abierto
            # (p. ej. la pregunta de recuperación), que desaparecería con ella
            self._rebuild_pending = True
            QTimer.singleShot(150, self._rebuild_toolbar)
            return
        visible = self.toolbar.isVisible()
        self._rebuilding = True
        try:
            # Se rehace hasta que quepa sin mostrarla entre medias (no parpadea). Las letras no se
            # reducen igual que los botones, así que suelen hacer falta dos o tres intentos.
            for _ in range(6):
                self._refit = False
                self._replace_toolbar()
                if not self._refit:
                    break
        finally:
            self._rebuilding = False
        if visible:
            self.toolbar.show()
            self._raise_toolbar(activate=self.drawing)
        self._changed()
        hint, self._touch_hint = self._touch_hint, False
        if hint and not self.basic_toolbar and self.toolbar.k < self.touch_scale * 0.85:
            self.notify("Modo táctil", "En esta pantalla la barra avanzada no cabe con botones grandes.\n"
                                       "Con la barra básica (botón de los deslizadores) sí caben.")

    def _replace_toolbar(self) -> None:
        """Cambia la barra por otra nueva (oculta) con los ajustes actuales, en el mismo sitio."""
        old = self.toolbar
        pos, user_pos = old.pos(), old.placement.user_pos
        old.save_position()
        old.dispose()  # sus atajos dejan de responder ya, no cuando se destruya
        self.state_changed.disconnect(old.sync)
        old.hide()
        old.deleteLater()  # (sin close(): cerrar la barra cerraría el programa)
        self.toolbar = Toolbar(self)
        self.state_changed.connect(self.toolbar.sync)
        self.toolbar.restore_position()  # (estado plegado)
        self.toolbar.adopt_position(pos, user_pos)

    def toggle_show_keys(self) -> None:
        """Mostrar en pantalla los atajos y teclas especiales que se pulsan (Ctrl + C, Alt + Tab…)."""
        self.show_keys = not self.show_keys
        self._key_watcher.reset()
        # Las teclas que ya están pulsadas (p. ej. el propio Ctrl+Alt+K) no se muestran
        self._key_watcher.update(self.key_state())
        if not self.show_keys:
            for ov in self.overlays.values():
                ov.clear_keys()
        elif not self.visible:
            self._set_visible(True)
        self._changed()

    @property
    def curtain_active(self) -> bool:
        return any(ov.curtain is not None for ov in self.overlays.values())

    def toggle_curtain(self) -> None:
        """Cortina sobre la pantalla del cursor; se descubre arrastrándola o con las flechas."""
        if self.curtain_active:
            for ov in self.overlays.values():
                ov.set_curtain(None)
            self._changed()
        else:
            self.show_curtain(self.curtain_side)

    def show_curtain(self, side: str) -> None:
        """Tapa la pantalla del cursor con una cortina que se descubre desde ``side``.

        Si ya había una cortina, empieza de nuevo (toda tapada) desde ese lado.
        """
        if side not in CURTAIN_SIDES:
            return
        self.curtain_side = side
        if not self.visible:
            self._set_visible(True)
        current = next((ov for ov in self.overlays.values() if ov.curtain is not None), None)
        ov = current or self.overlay_for_screen(self.current_screen()) or next(iter(self.overlays.values()), None)
        if ov is not None:
            ov.set_curtain(0, side)
        self._changed()

    def cycle_curtain_side(self) -> None:
        """Mayús+V: la cortina pasa a descubrirse desde el lado siguiente."""
        order = list(CURTAIN_SIDES)
        self.show_curtain(order[(order.index(self.curtain_side) + 1) % len(order)])

    def curtain_step(self, direction: int) -> None:
        """Descubre (+1) o vuelve a tapar (-1) una décima parte de la pantalla."""
        for ov in self.overlays.values():
            if ov.curtain is not None:
                ext = ov.height() if ov.curtain_side in ("top", "bottom") else ov.width()
                ov.set_curtain(ov.curtain + direction * ext * 0.1)

    def curtain_arrow(self, dx: int, dy: int) -> None:
        """Las flechas mueven el borde de la cortina en su dirección (↓ con la de arriba descubre)."""
        for ov in self.overlays.values():
            if ov.curtain is None:
                continue
            side = ov.curtain_side
            if side in ("top", "bottom") and dy:
                self.curtain_step(dy if side == "top" else -dy)
            elif side in ("left", "right") and dx:
                self.curtain_step(dx if side == "left" else -dx)
            return

    # ================================================================== instrumentos de geometría

    def instrument_visible(self, kind: str) -> bool:
        return any(kind in ov.instruments for ov in self.overlays.values())

    @property
    def any_instrument(self) -> bool:
        return any(ov.instruments for ov in self.overlays.values())

    def toggle_instrument(self, kind: str) -> None:
        """Muestra el instrumento (regla, transportador o compás) en la pantalla del cursor, o lo quita."""
        if kind not in instruments.INSTRUMENTS:
            return
        if self.instrument_visible(kind):
            for ov in self.overlays.values():
                ov.hide_instrument(kind)
        else:
            if not self.drawing or not self.visible:
                self.set_drawing(True)  # el instrumento se usa dibujando
            ov = self.overlay_for_screen(self.current_screen()) or next(iter(self.overlays.values()), None)
            if ov is not None:
                ov.show_instrument(kind)
        self._changed()

    def hide_instruments(self) -> None:
        for ov in self.overlays.values():
            for kind in list(ov.instruments):
                ov.hide_instrument(kind)
        self._changed()

    def instruments_changed(self) -> None:
        """Un instrumento se cerró desde su propio botón."""
        self._changed()

    # ================================================================== zoom

    @property
    def zoom_active(self) -> bool:
        return any(ov.zoom_active for ov in self.overlays.values())

    def toggle_zoom(self) -> None:
        if self.zoom_active:
            self.exit_zoom()
        else:
            self.start_zoom()

    def start_zoom(self) -> None:
        """Congela la pantalla bajo el cursor y la muestra ampliada para señalar detalles."""
        if self._capturing or self.crop_active:  # (durante un recorte, Z no hace nada)
            return
        screen = self.current_screen()
        ov = self.overlay_for_screen(screen)
        if ov is None:
            return
        self._finish_all()
        self._capturing = True  # (después: si lo anterior fallara, no quedaría bloqueado para siempre)
        anchor = QPointF(ov.mapFromGlobal(QCursor.pos()))
        toolbar_visible = self.toolbar.isVisible()
        self.toolbar.hide()
        self._hide_timer_for_grab()
        ov.hide()
        QTimer.singleShot(CAPTURE_DELAY_MS, lambda: self._do_start_zoom(screen, ov, anchor, toolbar_visible))

    def _do_start_zoom(self, screen, ov: Overlay, anchor: QPointF, toolbar_visible: bool) -> None:
        if self._shutting_down:  # (se cerró el programa durante la pausa)
            return
        try:
            self._check_screen_still_here(ov)
            shot = capture.grab_screen(screen)
            if shot.isNull():
                raise OSError("No se pudo capturar la pantalla")
            before = {"visible": self.visible, "drawing": self.drawing}
            self.visible = True
            self.drawing = True
            ov.start_zoom(shot, anchor)
            self._zoom_restore = before
        except Exception as exc:  # pragma: no cover - errores del sistema
            log.exception("No se pudo iniciar el zoom")
            self.notify("Error al hacer zoom", str(exc), error=True)
        finally:
            for o in self.overlays.values():
                if self.visible:
                    o.show()
                    o.apply_input_mode()
            self._restore_timer_after_grab()
            if toolbar_visible or self.drawing:
                self._raise_toolbar(activate=self.drawing)
            self._capturing = False
            self._changed(cursor=True)

    # ================================================================== recortar zona

    @property
    def crop_active(self) -> bool:
        return any(ov.crop_active for ov in self.overlays.values())

    def start_crop(self, with_drawing: bool = True, to_board: bool = False) -> None:
        """Congela la pantalla del cursor para recortar una zona arrastrando un rectángulo.

        La zona se guarda en la carpeta de capturas y se copia al portapapeles, o, con
        ``to_board``, se pega en la pizarra como imagen (en el mismo lugar, lista para moverla).
        """
        if self._capturing or self.crop_active:
            return
        screen = self.current_screen()
        ov = self.overlay_for_screen(screen)
        if ov is None:
            return
        self._finish_all()
        self._capturing = True
        with_drawing = with_drawing and self.visible  # (lo ocultado no aparece en el recorte)
        restore = {"drawing": self.drawing, "visible": self.visible, "to_board": to_board}
        if ov.zoom_active:  # se recorta lo que se ve ampliado
            if self._zoom_restore is not None:  # (al terminar, el modo de antes del zoom)
                restore.update(self._zoom_restore)
                self._zoom_restore = None
            try:
                shot = ov.render_view(with_drawing)
                ov.end_zoom()
                self._begin_crop(ov, shot, restore)
            except Exception as exc:  # pragma: no cover - errores del sistema
                self._crop_failed(ov, restore, exc)
            finally:
                self._capturing = False  # (nunca queda bloqueado: zoom, capturas y atajos)
            return
        sheet = self.sheet_visible
        toolbar_visible = self.toolbar.isVisible()
        self.toolbar.hide()
        self._hide_timer_for_grab()
        for o in self.overlays.values():
            o.hide()
        QTimer.singleShot(CAPTURE_DELAY_MS, lambda: self._do_start_crop(screen, ov, with_drawing, sheet, restore,
                                                                        toolbar_visible))

    def _check_screen_still_here(self, ov: Overlay) -> None:
        """La pantalla pudo desconectarse durante la pausa antes de capturarla."""
        if ov not in self.overlays.values():
            raise OSError("La pantalla se desconectó")

    def _crop_failed(self, ov: Overlay, restore: dict, exc: Exception) -> None:
        """No se pudo empezar el recorte: se avisa y, si ya se había cambiado de modo, se vuelve
        al anterior (no queda la pizarra en «Dibujando» ni un recorte a medias)."""
        log.exception("No se pudo iniciar el recorte")
        self.notify("Error al recortar", str(exc), error=True)
        if self._crop is not None:
            self._crop = None
            ov.end_crop()
            self._restore_after_crop(restore)

    def _do_start_crop(self, screen, ov: Overlay, with_drawing: bool, sheet: bool, restore: dict,
                       toolbar_visible: bool) -> None:
        if self._shutting_down:  # (se cerró el programa durante la pausa)
            return
        try:
            self._check_screen_still_here(ov)
            shot = capture.grab_screen(screen)
            if shot.isNull():
                raise OSError("No se pudo capturar la pantalla")
            if with_drawing:
                shot = capture.compose_drawing(shot, ov.canvas,
                                               self.background_color(interactive=False) if sheet
                                               else QColor(0, 0, 0, 0),
                                               ov.pattern_image() if sheet else None)
            self._begin_crop(ov, shot, restore)
        except Exception as exc:  # pragma: no cover - errores del sistema
            self._crop_failed(ov, restore, exc)
        finally:
            for o in self.overlays.values():
                if self.visible:
                    o.show()
                    o.apply_input_mode()
            self._restore_timer_after_grab()
            if toolbar_visible or self.drawing:
                # (en «Ratón libre» no se le quita el foco a la aplicación de debajo)
                self._raise_toolbar(activate=self.drawing)
            self._capturing = False
            self._changed(cursor=True)

    def _begin_crop(self, ov: Overlay, shot: QImage, restore: dict) -> None:
        self._crop = restore
        self.visible = True
        self.drawing = True  # la pizarra recibe el ratón mientras se elige la zona
        ov.show()
        ov.apply_input_mode()
        ov.start_crop(shot)
        self._raise_toolbar(activate=True)  # Esc (en la barra) cancela el recorte
        self._changed()

    def abort_crop(self) -> None:
        """Quita el recorte sin restaurar el modo anterior (se está cambiando de modo)."""
        self._crop = None
        for ov in self.overlays.values():
            ov.end_crop()
        self._changed(cursor=True)

    def cancel_crop(self) -> None:
        for ov in self.overlays.values():
            if ov.crop_active:
                self.crop_finished(ov, None)

    def crop_finished(self, ov: Overlay, rect: QRectF | None) -> None:
        """Lo llama la pizarra al soltar el rectángulo (o con None si se cancela)."""
        state = self._crop or {"drawing": True, "visible": True, "to_board": False}
        img = ov.crop_image(rect) if rect is not None else QImage()
        ov.end_crop()
        self._crop = None
        if rect is None or img.isNull():
            self._restore_after_crop(state)
            return
        if state["to_board"]:
            # Se pega donde estaba, a su tamaño en pantalla, y queda seleccionada para moverla
            buf = QBuffer()
            buf.open(QIODevice.OpenModeFlag.WriteOnly)
            img.save(buf, "PNG")
            item = ImageItem(bytes(buf.data()), rect.x(), rect.y(), rect.width(), rect.height())
            self.push(ov.key, item)
            ov.apply_item(item)
            self.set_drawing(True)  # queda en «Dibujando» (para moverla), con la barra encima
            self.set_tool(Tool.SELECT)
            ov.set_selection([item.uid])
            self.notify("Zona pegada en la pizarra", "Arrástrala para moverla; la esquina cambia su tamaño.")
            return
        try:
            path = capture.save_capture(img)
            self.last_capture = path
            QGuiApplication.clipboard().setImage(img)
            self.notify("Recorte guardado", f"{path}\n(También se copió al portapapeles)", capture=True)
        except Exception as exc:  # pragma: no cover - errores de E/S del sistema
            log.exception("No se pudo guardar el recorte")
            self.notify("Error al recortar", str(exc), error=True)
        self._restore_after_crop(state)

    def _restore_after_crop(self, state: dict) -> None:
        self._restore_mode(state)
        self._changed(cursor=True)

    def exit_zoom(self) -> None:
        for ov in self.overlays.values():
            ov.end_zoom()
        before, self._zoom_restore = self._zoom_restore, None
        if before is not None:
            self._restore_mode(before)
        self._changed(cursor=True)

    def zoom_changed(self, ov: Overlay) -> None:
        self.state_changed.emit()

    def _raise_toolbar(self, activate: bool = False) -> None:
        if not self.toolbar.isVisible():
            self.toolbar.show()
        self.toolbar.raise_()
        if self.timer_visible:
            self.timer_window.raise_()
        if activate:
            self.toolbar.activateWindow()
            QTimer.singleShot(0, self._ensure_toolbar_active)
        # Windows puede reordenar las ventanas «siempre encima» al procesar un cambio de modo de
        # la pizarra (mostrarla, zoom, recorte): se vuelve a subir la barra después.
        QTimer.singleShot(0, self._keep_toolbar_on_top)

    # ================================================================== páginas e historial

    @property
    def page(self) -> Page:
        return self.pages[self.page_index]

    @property
    def history(self) -> list:
        return self.page.history

    @property
    def redo_stack(self) -> list:
        return self.page.redo

    def items_for(self, key: str, exclude_uid: str | None = None):
        return self.page.items_for(key, exclude_uid)

    def push(self, key: str, item) -> None:
        self.history.append((key, item))
        self.redo_stack.clear()
        self.dirty = True

    def _rebuild(self, key: str | None) -> None:
        for k, ov in self.overlays.items():
            if key is None or key == k:
                ov.rebuild()

    def _finish_all(self) -> None:
        for ov in self.overlays.values():
            ov.finish_current()
            ov.clear_selection()

    # ---- selección (herramienta Seleccionar)

    def selection_overlay(self) -> Overlay | None:
        return next((ov for ov in self.overlays.values() if ov.selection), None)

    def selection_changed(self) -> None:
        self.state_changed.emit()

    @property
    def has_selection(self) -> bool:
        return self.selection_overlay() is not None

    def delete_selection(self) -> bool:
        ov = self.selection_overlay()
        if ov is None:
            return False
        uids = list(ov.selection)
        ov.clear_selection()
        self.push(ov.key, DeleteItem(uids))
        ov.rebuild()
        return True

    def duplicate_selection(self) -> bool:
        ov = self.selection_overlay()
        if ov is None:
            return False
        uids = [i.uid for i in ov.selected_items()]
        if not uids:  # (la selección ya no existe: p. ej. se deshizo lo seleccionado)
            return False
        new = [uuid.uuid4().hex for _ in uids]
        ov.clear_selection()
        self.push(ov.key, DuplicateItem(uids, new))
        ov.rebuild()
        ov.set_selection(new)  # la copia queda seleccionada, lista para moverla
        return True

    def select_all(self) -> None:
        if self.tool != Tool.SELECT:
            self.set_tool(Tool.SELECT)
        ov = self.overlay_for_screen(self.current_screen()) or next(iter(self.overlays.values()), None)
        if ov is not None:
            ov.select_all()

    # ---- pegar (Ctrl+V)

    def paste(self) -> bool:
        """Pega lo que haya en el portapapeles: una imagen (o un archivo de imagen) o un texto.

        Se coloca centrado en el cursor y queda seleccionado para moverlo o cambiar su tamaño.
        """
        self._finish_all()
        mime = QGuiApplication.clipboard().mimeData()
        img = QImage()
        if mime is not None and mime.hasImage():
            img = QImage(mime.imageData())
        if img.isNull() and mime is not None and mime.hasUrls():
            for url in mime.urls():
                if url.isLocalFile():
                    candidate = QImage(url.toLocalFile())
                    if not candidate.isNull():
                        img = candidate
                        break
        if not img.isNull():
            return self.paste_image(img)
        text = mime.text().replace("\r\n", "\n").replace("\r", "\n").strip() if mime is not None else ""
        if text:
            return self.paste_text(text)
        self.notify("Nada que pegar", "Copia una imagen o un texto y vuelve a pulsar Ctrl+V.")
        return False

    def _paste_target(self) -> tuple[Overlay | None, QPointF]:
        ov = self.overlay_for_screen(self.current_screen()) or next(iter(self.overlays.values()), None)
        if ov is None:
            return None, QPointF()
        if not self.visible:
            self._set_visible(True)
        if ov.zoom_active:
            ov.end_zoom()
        local = QPointF(ov.mapFromGlobal(QCursor.pos()))
        if not QRectF(ov.rect()).contains(local):
            local = QPointF(ov.width() / 2, ov.height() / 2)
        return ov, local

    def paste_image(self, img: QImage) -> bool:
        ov, at = self._paste_target()
        if ov is None or img.isNull():
            return False
        dpr = ov.devicePixelRatioF() or 1.0
        # Tamaño natural en la pantalla, reducido si no cabe en la mitad de ella
        w, h = img.width() / dpr, img.height() / dpr
        k = min(1.0, ov.width() * 0.5 / max(w, 1), ov.height() * 0.5 / max(h, 1))
        w, h = max(8.0, w * k), max(8.0, h * k)
        # Se guarda a la resolución necesaria (no más), para que las sesiones no pesen de más
        need_w = max(1, round(w * dpr * 2))
        if img.width() > need_w:
            img = img.scaledToWidth(need_w, Qt.TransformationMode.SmoothTransformation)
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        img.save(buf, "PNG")
        x = max(0.0, min(ov.width() - w, at.x() - w / 2))
        y = max(0.0, min(ov.height() - h, at.y() - h / 2))
        item = ImageItem(bytes(buf.data()), x, y, w, h)
        self.push(ov.key, item)
        ov.apply_item(item)
        self.set_tool(Tool.SELECT)
        ov.set_selection([item.uid])
        return True

    def paste_text(self, text: str) -> bool:
        ov, at = self._paste_target()
        if ov is None:
            return False
        item = TextItem(self.color.getRgb(), float(self.sizes[Tool.TEXT]), self.opacities[Tool.TEXT] / 100.0,
                        at.x(), at.y(), render.pasteable_text(text), self.text_bold)
        self.push(ov.key, item)
        ov.apply_item(item)
        self.set_tool(Tool.SELECT)
        ov.set_selection([item.uid])
        return True

    def delete_key(self) -> None:
        """Supr: borra la selección si la hay; si no, la página (como antes)."""
        if not self.delete_selection():
            self.clear_all()

    def _shown(self, key: str | None) -> bool:
        """¿Se ve en alguna pantalla conectada? (None = en todas, p. ej. «Borrar todo»)"""
        return key is None or key in self.overlays

    def _last_shown_index(self) -> int:
        """Índice en el historial de lo último que se ve. Lo de una pantalla desconectada se queda
        donde está (vuelve a verse al reconectarla) y deshacer no lo cuenta: si no, Ctrl+Z
        parecería no hacer nada."""
        for i in range(len(self.history) - 1, -1, -1):
            if self._shown(self.history[i][0]):
                return i
        return -1

    def undo(self) -> None:
        self._finish_all()
        i = self._last_shown_index()
        if i < 0:
            return
        key, item = self.history.pop(i)
        self.redo_stack.append((key, item))
        self.dirty = True
        self._rebuild(key)
        if self.tool == Tool.STAMP:  # el cursor muestra el siguiente número
            self._changed(cursor=True)

    def redo(self) -> None:
        self._finish_all()
        if not self.redo_stack:
            return
        key, item = self.redo_stack.pop()
        self.history.insert(self._last_shown_index() + 1, (key, item))  # donde estaba
        self.dirty = True
        if self.tool == Tool.STAMP:
            self._changed(cursor=True)
        if isinstance(item, (TextEditItem, TransformItem, DeleteItem, DuplicateItem)) or \
                self.history[-1][1] is not item:
            # Cambian elementos ya dibujados (editar, mover, eliminar, duplicar) o no quedó al final
            # (hay dibujos de una pantalla desconectada después): hay que redibujar
            self._rebuild(key)
            return
        for k, ov in self.overlays.items():
            if key is None or key == k:
                ov.apply_item(item)

    def clear_all(self) -> None:
        self._finish_all()
        if not self.history or isinstance(self.history[-1][1], ClearItem):
            return
        self.push(None, ClearItem())
        for ov in self.overlays.values():
            ov.apply_item(ClearItem())

    def go_to_page(self, index: int) -> None:
        self._finish_all()
        index = max(0, min(len(self.pages) - 1, index))
        if index == self.page_index:
            return
        self.page_index = index
        self._adapt_color()
        self._rebuild(None)
        self._changed(repaint=True)

    def next_page(self) -> None:
        self.go_to_page(self.page_index + 1)

    def prev_page(self) -> None:
        self.go_to_page(self.page_index - 1)

    def new_page(self) -> None:
        """Página nueva en blanco a continuación de la actual (hereda fondo y pauta)."""
        self._finish_all()
        self.pages.insert(self.page_index + 1, Page(background=self.page.background, pattern=self.page.pattern))
        self.dirty = True
        self.go_to_page(self.page_index + 1)

    def delete_page(self) -> None:
        self._finish_all()
        if len(self.pages) == 1:
            self.pages[0] = Page(background=self.page.background, pattern=self.page.pattern)
        else:
            del self.pages[self.page_index]
            self.page_index = min(self.page_index, len(self.pages) - 1)
        self._adapt_color()
        self.dirty = True
        self._rebuild(None)
        self._changed(repaint=True)

    def confirm_delete_page(self) -> None:
        if self.page.has_content():
            answer = QMessageBox.question(
                self.toolbar, "Eliminar página",
                f"¿Eliminar la página {self.page_index + 1} y todo lo dibujado en ella?")
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.delete_page()

    # ================================================================== sesiones y PDF

    def _ask_path(self, title: str, filt: str, default_name: str, save: bool) -> str | None:
        folder = os.path.dirname(self.session_path) if self.session_path else documents_dir()
        if save:
            path, _ = QFileDialog.getSaveFileName(self.toolbar, title, os.path.join(folder, default_name), filt)
        else:
            path, _ = QFileDialog.getOpenFileName(self.toolbar, title, folder, filt)
        return path or None

    def _session_name(self) -> str:
        return self.file_name() or "Clase"

    def save_session(self, path: str | None = None, ask: bool = False) -> bool:
        self._finish_all()
        if path is None and (ask or not self.session_path):
            path = self._ask_path("Guardar sesión", "Sesión de Pizarra Virtual (*.pizarra)",
                                  self._session_name() + session.FILE_EXTENSION, save=True)
            if not path:
                return False
        path = path or self.session_path
        try:
            self.session_path = session.save_session(path, self.pages, self.screen_keys())
        except (OSError, ValueError) as exc:
            log.exception("No se pudo guardar la sesión")
            self._error("No se pudo guardar la sesión", str(exc))
            return False
        self.dirty = False
        self._drop_backups()
        opened, self._recovery_open = self._recovery_open, None
        if opened and os.path.normcase(os.path.abspath(opened)) != os.path.normcase(os.path.abspath(self.session_path)):
            try:
                os.remove(opened)  # la copia recuperada ya está guardada con su nombre
            except OSError:
                log.info("No se borró la copia recuperada %s", opened)
        self._suggested_name = ""
        self._show_file_state()
        self.notify("Sesión guardada", self.session_path)
        self._changed()
        return True

    def new_session(self) -> bool:
        """Clase nueva: una sola página en blanco (con la misma hoja) y sin archivo."""
        self._finish_all()
        if not self.confirm_discard("empezar una sesión nueva"):
            return False
        self._replace_session([Page(background=self.page.background, pattern=self.page.pattern)], None)
        return True

    def _replace_session(self, pages: list[Page], path: str | None, recovered: str | None = None) -> None:
        """Cambia la clase abierta. Una recuperada queda sin nombre y «sin guardar»: así Ctrl+S
        pregunta dónde guardarla en vez de dejarla en la copia."""
        self._drop_backups()
        self.pages = pages
        self.page_index = 0
        self.session_path = path
        self._recovery_open = recovered
        self._suggested_name = autosave.original_name(recovered) if recovered else ""
        self.dirty = recovered is not None
        self._adapt_color()
        self._show_file_state()
        self._rebuild(None)
        self._changed(repaint=True)

    @staticmethod
    def _is_recovery(path: str) -> bool:
        folder, name = os.path.split(os.path.abspath(path))
        return name.startswith(autosave.RECOVERED_PREFIX) and \
            os.path.normcase(folder) == os.path.normcase(os.path.abspath(documents_dir()))

    def open_session(self, path: str | None = None) -> bool:
        self._finish_all()
        if not self.confirm_discard("abrir otra sesión"):
            return False
        path = path or self._ask_path("Abrir sesión", "Sesión de Pizarra Virtual (*.pizarra)", "", save=False)
        if not path:
            return False
        try:
            pages = session.load_session(path, self.screen_keys())
            self._check_pages(pages)  # antes de reemplazar la sesión actual
        except Exception as exc:  # archivo dañado: la sesión actual queda intacta
            log.exception("No se pudo abrir la sesión")
            self._error("No se pudo abrir la sesión", f"{path}\n\n{exc}")
            return False
        if self._is_recovery(path):
            self._own_recoveries = [x for x in self._own_recoveries if x != path]  # (la que se abre no se borra)
            self._replace_session(pages, None, recovered=path)
        else:
            self._replace_session(pages, path)
        return True

    def _check_pages(self, pages) -> None:
        """Dibuja cada página en miniatura: un elemento que no se puede dibujar (archivo dañado)
        da error aquí y no a mitad de cambiar de sesión."""
        img = QImage(32, 32, QImage.Format.Format_ARGB32_Premultiplied)
        for page in pages:
            for key in self.screen_keys():
                p = QPainter(img)
                try:
                    p.scale(0.01, 0.01)
                    for item in page.items_for(key):
                        render.item_rect(item)
                        if not isinstance(item, ImageItem):  # (una imagen dañada se dibuja vacía)
                            render.draw_item(p, item)
                finally:
                    p.end()

    def _pdf_pages(self) -> list:
        """(página, pantalla) de cada hoja del PDF: cada página, por cada pantalla con dibujos."""
        keys = self.screen_keys()
        out = []
        for page in self.pages:
            used = [k for k in keys if any(key == k for key, _ in page.history)] or keys[:1]
            out.extend((page, key) for key in used)
        return out

    def iter_page_images(self):
        """Una imagen por página (y por pantalla con dibujos) para el PDF, de una en una: así el
        PDF se escribe sin tener todas las páginas en memoria a la vez."""
        for page, key in self._pdf_pages():
            ov = self.overlays[key]
            # Suficiente para A4 (unos 3000 px de ancho); el doble en pantallas pequeñas
            scale = max(1.0, min(PDF_SCALE, PDF_MAX_SIDE / max(1, ov.width(), ov.height())))
            yield session.render_page(page, page.items_for(key), ov.width(), ov.height(), scale=scale)

    def page_images(self) -> list:
        return list(self.iter_page_images())

    def export_pdf(self, path: str | None = None) -> str | None:
        self._finish_all()
        path = path or self._ask_path("Exportar a PDF", "Documento PDF (*.pdf)", self._session_name() + ".pdf",
                                      save=True)
        if not path:
            return None
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            out = session.export_pdf(path, self.iter_page_images(), title=self._session_name(),
                                     count=len(self._pdf_pages()))
        except Exception as exc:  # (también un error al dibujar una página: se avisa, no se cae)
            log.exception("No se pudo exportar el PDF")
            self._error("No se pudo exportar el PDF", str(exc))
            return None
        finally:
            QApplication.restoreOverrideCursor()
        self.notify("PDF exportado", out)
        return out

    def confirm_discard(self, action: str) -> bool:
        """Si hay cambios sin guardar pregunta si guardarlos. False = cancelar la acción."""
        # (vaciar una clase que está en un archivo sí es un cambio; una pizarra vacía y sin archivo, no)
        if not self.dirty or not (self.session_path or self.has_content()):
            return True
        box = QMessageBox(QMessageBox.Icon.Question, "Pizarra Virtual",
                          f"Hay cambios sin guardar. ¿Quieres guardarlos antes de {action}?",
                          QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard
                          | QMessageBox.StandardButton.Cancel, self.toolbar)
        box.button(QMessageBox.StandardButton.Save).setText("Guardar")
        box.button(QMessageBox.StandardButton.Discard).setText("No guardar")
        box.button(QMessageBox.StandardButton.Cancel).setText("Cancelar")
        answer = box.exec()
        if answer == QMessageBox.StandardButton.Save:
            return self.save_session()
        return answer == QMessageBox.StandardButton.Discard

    def _error(self, title: str, text: str) -> None:
        QMessageBox.warning(self.toolbar, title, text)

    # ================================================================== capturas

    def build_capture_menu(self, parent, icon_color: str = icons.FG) -> QMenu:
        menu = QMenu(parent)
        crops = [
            ("crop", "Recortar zona (con lo dibujado)\tX · Ctrl+Alt+R", True, False),
            ("crop", "Recortar zona sin lo dibujado", False, False),
            ("paste", "Recortar zona y pegarla en la pizarra", False, True),
        ]
        for icon_name, text, with_drawing, to_board in crops:
            act = QAction(icons.icon(icon_name, icon_color), text, menu)
            act.triggered.connect(lambda _=False, w=with_drawing, b=to_board: self.start_crop(w, b))
            menu.addAction(act)
        menu.addSeparator()
        opts = [
            ("Pantalla actual con trazado\tCtrl+Alt+S", True, False),
            ("Pantalla actual sin trazado\tCtrl+Alt+Shift+S", False, False),
            ("Todas las pantallas con trazado", True, True),
            ("Todas las pantallas sin trazado", False, True),
        ]
        for text, with_drawing, all_screens in opts:
            act = QAction(icons.icon("camera", icon_color), text, menu)
            act.triggered.connect(lambda _=False, w=with_drawing, a=all_screens: self.capture(w, a))
            menu.addAction(act)
        menu.addSeparator()
        folder = QAction(icons.icon("folder", icon_color), "Abrir carpeta de capturas", menu)
        folder.triggered.connect(self.open_captures_folder)
        menu.addAction(folder)
        return menu

    def build_file_menu(self, parent, icon_color: str = icons.FG) -> QMenu:
        menu = QMenu(parent)
        state = QAction("", menu)  # archivo abierto y si falta guardar
        state.setEnabled(False)
        menu.addAction(state)
        menu.addSeparator()
        menu.aboutToShow.connect(lambda: state.setText(self.file_state().replace("&", "&&")))
        entries = [
            ("page_add", "Nueva sesión\tCtrl+N", self.new_session),
            ("folder", "Abrir sesión…\tCtrl+O", self.open_session),
            ("save", "Guardar sesión\tCtrl+S", lambda: self.save_session()),
            ("save", "Guardar sesión como…\tCtrl+Shift+S", lambda: self.save_session(ask=True)),
            ("pdf", "Exportar a PDF…\tCtrl+P", self.export_pdf),
        ]
        for icon_name, text, fn in entries:
            act = QAction(icons.icon(icon_name, icon_color), text, menu)
            act.triggered.connect(lambda _=False, f=fn: f())
            menu.addAction(act)
        menu.addSeparator()
        act = QAction(icons.icon("trash", icon_color), "Eliminar esta página…", menu)
        act.triggered.connect(self.confirm_delete_page)
        menu.addAction(act)
        act = QAction(icons.icon("folder", icon_color), "Abrir carpeta de capturas", menu)
        act.triggered.connect(self.open_captures_folder)
        menu.addAction(act)
        return menu

    def capture(self, with_drawing: bool = True, all_screens: bool = False) -> None:
        """Oculta la pizarra, captura la pantalla y guarda el PNG en «Capturas Pizarra»."""
        if self._capturing:
            return
        self._finish_all()
        self._capturing = True
        screens = list(QGuiApplication.screens()) if all_screens else [self.current_screen()]
        with_drawing = with_drawing and self.visible  # (con la pizarra oculta, lo dibujado no sale)
        toolbar_visible = self.toolbar.isVisible()
        self.toolbar.hide()
        self._hide_timer_for_grab()
        for ov in self.overlays.values():
            ov.hide()
        QTimer.singleShot(CAPTURE_DELAY_MS, lambda: self._do_capture(screens, with_drawing, toolbar_visible))

    def _do_capture(self, screens, with_drawing: bool, toolbar_visible: bool) -> None:
        try:
            parts = []
            for s in screens:
                ov = self.overlay_for_screen(s)
                if ov is not None and ov.zoom_active:
                    # En zoom se guarda exactamente la vista ampliada.
                    shot = ov.render_view(with_drawing)
                else:
                    shot = capture.grab_screen(s)
                    if with_drawing:
                        sheet = self.sheet_visible  # lo mismo que se ve en pantalla
                        shot = capture.compose_drawing(shot, ov.canvas if ov else None,
                                                       self.background_color(interactive=False) if sheet
                                                       else QColor(0, 0, 0, 0),
                                                       ov.pattern_image() if ov and sheet else None)
                parts.append((s.geometry(), shot))
            img = capture.stitch(parts)
            path = capture.save_capture(img)
            self.last_capture = path
            QGuiApplication.clipboard().setImage(img)
            self.notify("Captura guardada", f"{path}\n(También se copió al portapapeles)", capture=True)
            log.info("Captura guardada en %s", path)
        except Exception as exc:  # pragma: no cover - errores de E/S del sistema
            log.exception("Error al capturar la pantalla")
            self.notify("Error al capturar", str(exc), error=True)
        finally:
            if self.visible:  # (se pudo ocultar durante la pausa: entonces no reaparece)
                for ov in self.overlays.values():
                    ov.show()
            self._restore_timer_after_grab()
            if toolbar_visible:
                self._raise_toolbar(activate=self.drawing)
            self._capturing = False

    def _hide_timer_for_grab(self) -> None:
        """El temporizador no debe salir en las capturas ni quedar congelado dentro del zoom."""
        self._timer_was_visible = self.timer_visible
        if self._timer_was_visible:
            self.timer_window.hide()

    def _restore_timer_after_grab(self) -> None:
        if self._timer_was_visible and self.timer_window is not None:
            self.timer_window.show()
            self.timer_window.raise_()
        self._timer_was_visible = False

    def open_captures_folder(self) -> None:
        try:
            winutil.open_folder(capture.captures_dir())
        except Exception as exc:  # pragma: no cover
            log.exception("No se pudo abrir la carpeta de capturas")
            self.notify("Error", str(exc), error=True)

    # ================================================================== bandeja / ayuda

    def _build_tray(self) -> QSystemTrayIcon:
        tray = QSystemTrayIcon(icons.app_icon(), self)
        tray.setToolTip(f"Pizarra Virtual {__version__}")
        menu = QMenu()
        self._tray_draw = QAction("Modo dibujo\tCtrl+Alt+D", menu, checkable=True)
        self._tray_draw.triggered.connect(lambda c: self.set_drawing(c))
        self._tray_visible = QAction("Mostrar pizarra\tCtrl+Alt+H", menu, checkable=True)
        self._tray_visible.triggered.connect(lambda _c: self.toggle_visible())
        self._tray_spot = QAction("Foco\tCtrl+Alt+F", menu, checkable=True)
        self._tray_spot.triggered.connect(lambda _c: self.toggle_spotlight())
        self._tray_spot_rect = QAction("Foco rectangular\tShift+F", menu, checkable=True)
        self._tray_spot_rect.triggered.connect(lambda on: self.set_spotlight_shape("rect" if on else "circle"))
        self._tray_highlight = QAction("Resaltar cursor y clics\tCtrl+Alt+M", menu, checkable=True)
        self._tray_highlight.triggered.connect(lambda _c: self.toggle_highlight())
        self._tray_keys = QAction("Mostrar teclas pulsadas\tCtrl+Alt+K", menu, checkable=True)
        self._tray_keys.triggered.connect(lambda _c: self.toggle_show_keys())
        self._tray_touch = QAction("Modo táctil (botones grandes)", menu, checkable=True)
        self._tray_touch.triggered.connect(lambda c: self.set_touch_mode(c))
        self._tray_basic = QAction("Barra básica (menos opciones)", menu, checkable=True)
        self._tray_basic.triggered.connect(lambda c: self.set_basic_toolbar(c))
        for act in (self._tray_draw, self._tray_visible, self._tray_spot, self._tray_spot_rect, self._tray_highlight,
                    self._tray_keys, self._tray_touch, self._tray_basic):
            menu.addAction(act)
        zoom_act = QAction("Zoom de pantalla\tCtrl+Alt+Z", menu)
        zoom_act.triggered.connect(self.toggle_zoom)
        menu.addAction(zoom_act)
        menu.addSeparator()
        cap_menu = self.build_capture_menu(menu, icon_color="#444444")
        cap_menu.setTitle("Captura de pantalla")
        cap_menu.setIcon(icons.icon("camera", "#444444"))
        menu.addMenu(cap_menu)
        file_menu = self.build_file_menu(menu, icon_color="#444444")
        file_menu.setTitle("Sesión y PDF")
        menu.addMenu(file_menu)
        clear = QAction("Borrar todo", menu)
        clear.triggered.connect(self.clear_all)
        menu.addAction(clear)
        menu.addSeparator()
        help_act = QAction("Ayuda y atajos…", menu)
        help_act.triggered.connect(self.show_help)
        menu.addAction(help_act)
        manual_act = QAction("Manual de usuario", menu)
        manual_act.triggered.connect(self.open_manual)
        menu.addAction(manual_act)
        quit_act = QAction("Salir", menu)
        quit_act.triggered.connect(self.quit)
        menu.addAction(quit_act)
        tray.setContextMenu(menu)
        self._tray_menu = menu
        tray.activated.connect(self._on_tray_activated)
        tray.messageClicked.connect(self._on_message_clicked)
        return tray

    def _update_tray(self) -> None:
        if self.tray is None:
            return
        self._tray_draw.setChecked(self.drawing and self.visible)
        self._tray_visible.setChecked(self.visible)
        self._tray_spot.setChecked(self.spotlight)
        self._tray_spot_rect.setChecked(self.spotlight_shape == "rect")
        self._tray_highlight.setChecked(self.highlight)
        self._tray_keys.setChecked(self.show_keys)
        self._tray_touch.setChecked(self.touch_mode)
        self._tray_basic.setChecked(self.basic_toolbar)

    def _on_tray_activated(self, reason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.toggle_drawing()

    def _on_message_clicked(self) -> None:
        if self._message_is_capture and self.last_capture:  # (solo el aviso de una captura)
            self.open_captures_folder()

    def notify(self, title: str, message: str, error: bool = False, capture: bool = False) -> None:
        """Aviso en un globo junto al reloj. ``capture``: al hacer clic se abre la carpeta."""
        self._message_is_capture = capture
        if self.tray is not None and self.tray.isVisible():
            icon = QSystemTrayIcon.MessageIcon.Critical if error else QSystemTrayIcon.MessageIcon.Information
            self.tray.showMessage(title, message, icon, 4000)
            return
        log.info("%s: %s", title, message)
        if error and self._tray_wanted and not self._shutting_down:
            # Sin bandeja del sistema los errores no se pueden perder en el registro: cuadro que
            # no bloquea, siempre encima, y que se cierra solo
            box = QMessageBox(QMessageBox.Icon.Warning, title, message, QMessageBox.StandardButton.Ok,
                              self.toolbar)
            box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
            box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            box.setModal(False)
            box.show()
            QTimer.singleShot(NOTICE_BOX_MS, box.close)

    def build_help_dialog(self) -> QDialog:
        """Ayuda con desplazamiento: siempre cabe en la pantalla (en un notebook de 1366x768 la
        tabla de atajos es más alta que la pantalla y el botón «Aceptar» quedaba fuera)."""
        dlg = QDialog(self.toolbar)
        dlg.setWindowTitle("Pizarra Virtual — ayuda")
        layout = QVBoxLayout(dlg)
        view = QTextBrowser(dlg)
        view.setOpenExternalLinks(False)
        folder = os.path.join(capture.pictures_dir(), capture.CAPTURES_FOLDER_NAME)  # (sin crearla)
        view.setHtml(HELP_HTML.format(version=__version__, folder=html.escape(folder)))
        layout.addWidget(view)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok, dlg)
        buttons.accepted.connect(dlg.accept)
        layout.addWidget(buttons)
        screen = self.toolbar.screen() or QGuiApplication.primaryScreen()
        avail = screen.availableGeometry()
        w = min(640, int(avail.width() * 0.9))
        view.document().setTextWidth(w - 50)
        h = min(int(view.document().size().height()) + 90, int(avail.height() * 0.85))
        dlg.resize(w, max(240, h))
        dlg.move(avail.center().x() - dlg.width() // 2, avail.center().y() - dlg.height() // 2)
        return dlg

    def show_help(self) -> None:
        dlg = self.build_help_dialog()
        dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)  # (no se acumula uno por cada F1)
        dlg.exec()

    def open_manual(self) -> None:
        path = manual_path()
        if path is None:
            self._error("Manual de usuario",
                        f"No se encontró «{MANUAL_NAME}» junto al programa.\n"
                        "Está incluido en el archivo .zip de cada versión publicada.")
            return
        try:
            winutil.open_file(path)
        except Exception as exc:  # pragma: no cover
            self._error("Manual de usuario", str(exc))

    # ================================================================== ajustes

    def _load_settings(self) -> None:
        """Lee los ajustes guardados. Cada uno por separado: si uno está dañado (p. ej. al volver a
        una versión anterior) solo ese vuelve a su valor por defecto."""
        s = self.settings

        def flag(key: str) -> bool:
            return str(s.value(key, "false")).lower() == "true"

        def tool():
            self.tool = Tool(s.value("tool", self.tool.value))
            if self.tool == Tool.LASER:
                self.tool = Tool.BRUSH  # al arrancar no se oculta el cursor

        def brush():
            self.brush_type = BrushType(s.value("brush", self.brush_type.value))

        def color():
            col = QColor(str(s.value("color", DEFAULT_COLOR)))
            if col.isValid():
                self.color = col

        def amounts(key, store):
            raw = s.value(key)
            if raw:
                for k, v in json.loads(str(raw)).items():
                    if k in Tool._value2member_map_:
                        spec = TOOL_SPECS[Tool(k)]
                        lo, hi = (spec.min_size, spec.max_size) if key == "sizes" else (5, 100)
                        try:
                            store[Tool(k)] = max(lo, min(hi, int(v)))
                        except (TypeError, ValueError):
                            pass

        def flags():
            self.fill_shapes = flag("fill")
            self.text_bold = flag("text_bold")
            self.recognize_shapes = flag("recognize_shapes")

        def stamp():
            kind = str(s.value("stamp_kind", "check"))
            self.stamp_kind = kind if kind in STAMPS else "check"

        def extra():
            value = str(s.value("extra_shape", Tool.HEXAGON.value))
            self.extra_shape = Tool(value) if value in Tool._value2member_map_ and Tool(value) in EXTRA_SHAPES \
                else Tool.HEXAGON

        def page():
            bg = str(s.value("background", "transparent"))
            self.page.background = bg if bg in BACKGROUNDS else "transparent"
            pat = str(s.value("pattern", "none"))
            self.page.pattern = pat if pat in PATTERNS else "none"

        def spotlight():
            self.spotlight_radius = max(SPOTLIGHT_MIN, min(SPOTLIGHT_MAX, int(s.value("spotlight_radius",
                                                                                    SPOTLIGHT_DEFAULT))))

        def choices():
            shape = str(s.value("spotlight_shape", "circle"))
            self.spotlight_shape = shape if shape in SPOTLIGHT_SHAPES else "circle"
            note = str(s.value("note_color", "yellow"))
            self.note_color = note if note in NOTE_COLORS else "yellow"
            side = str(s.value("curtain_side", "top"))
            self.curtain_side = side if side in CURTAIN_SIDES else "top"

        def modes():
            basic = s.value("basic_toolbar")
            if basic is not None:  # si nunca se eligió, depende del alto de la pantalla
                self.basic_toolbar = str(basic).lower() == "true"
                self._basic_chosen = True
            touch = s.value("touch_mode")
            if touch is not None:  # si nunca se eligió, depende de si hay pantalla táctil
                self.touch_mode = str(touch).lower() == "true"
                self._touch_chosen = True

        for step in (tool, brush, color, lambda: amounts("sizes", self.sizes),
                     lambda: amounts("opacities", self.opacities), flags, stamp, extra, page, spotlight,
                     choices, modes):
            try:
                step()
            except Exception:  # ajuste dañado: se queda el valor por defecto
                log.exception("Ajuste no válido; se usa su valor por defecto")
        self._adapt_color()

    def _save_settings(self) -> None:
        s = self.settings
        s.setValue("tool", self.tool.value)
        s.setValue("brush", self.brush_type.value)
        s.setValue("color", self.color.name())
        s.setValue("sizes", json.dumps({t.value: v for t, v in self.sizes.items()}))
        s.setValue("opacities", json.dumps({t.value: v for t, v in self.opacities.items()}))
        s.setValue("fill", "true" if self.fill_shapes else "false")
        s.setValue("text_bold", "true" if self.text_bold else "false")
        s.setValue("stamp_kind", self.stamp_kind)
        s.setValue("recognize_shapes", "true" if self.recognize_shapes else "false")
        s.setValue("extra_shape", self.extra_shape.value)
        s.setValue("background", self.background)
        s.setValue("pattern", self.pattern)
        s.setValue("spotlight_radius", self.spotlight_radius)
        s.setValue("spotlight_shape", self.spotlight_shape)
        s.setValue("note_color", self.note_color)
        s.setValue("curtain_side", self.curtain_side)
        # Solo si el usuario los eligió: si no, se siguen detectando solos (pantalla táctil, alto)
        if self._touch_chosen:
            s.setValue("touch_mode", "true" if self.touch_mode else "false")
        if self._basic_chosen:
            s.setValue("basic_toolbar", "true" if self.basic_toolbar else "false")
        s.sync()


HELP_HTML = """
<h3>Pizarra Virtual {version}</h3>
<p>Dibuja encima de cualquier ventana. Pulsa <b>Ctrl+Alt+D</b> para alternar entre
<i>Dibujando</i> y <i>Ratón libre</i> (los clics llegan a las ventanas de debajo).
El <b>Manual de usuario</b> (PDF) explica todas las funciones.</p>
<table cellspacing="0" cellpadding="2">
<tr><td colspan="2"><b>Atajos globales</b> (desde cualquier aplicación)</td></tr>
<tr><td><b>Ctrl+Alt+D</b></td><td>Activar / desactivar el dibujo</td></tr>
<tr><td><b>Ctrl+Alt+H</b></td><td>Ocultar la pizarra / volver a como estaba</td></tr>
<tr><td><b>Ctrl+Alt+Z</b></td><td>Zoom de la zona bajo el cursor</td></tr>
<tr><td><b>Ctrl+Alt+F</b></td><td>Foco (oscurece todo menos el cursor)</td></tr>
<tr><td><b>Ctrl+Alt+M</b></td><td>Resaltar el cursor y los clics</td></tr>
<tr><td><b>Ctrl+Alt+K</b></td><td>Mostrar en pantalla los atajos que se pulsan</td></tr>
<tr><td><b>Ctrl+Alt+R</b></td><td>Recortar una zona de la pantalla</td></tr>
<tr><td><b>Ctrl+Alt+S</b> / <b>+Shift</b></td><td>Captura con / sin trazado</td></tr>
<tr><td colspan="2"><br><b>Herramientas</b> (en modo dibujo)</td></tr>
<tr><td><b>1</b> … <b>5</b></td><td>Pincel, Lápiz, Pluma, Destacador, Goma</td></tr>
<tr><td><b>6</b> … <b>0</b></td><td>Rectángulo, Elipse, Triángulo, Línea, Flecha</td></tr>
<tr><td><b>T</b> / <b>L</b></td><td>Texto / Puntero láser con tinta temporal</td></tr>
<tr><td><b>P</b> · <b>D</b> · <b>E</b> · <b>Q</b></td><td>Polígonos · Rombo · Estrella · Rectángulo redondeado</td></tr>
<tr><td><b>J</b> · <b>W</b> · <b>U</b> · <b>K</b></td><td>Ejes · Flecha doble · Flecha curva · Llave</td></tr>
<tr><td><b>S</b></td><td>Sellos (otra vez S: siguiente sello) · Plantillas: botón de la barra</td></tr>
<tr><td><b>A</b> · <b>G</b> · <b>Ctrl+V</b></td><td>Seleccionar y mover · Formas perfectas · Pegar imagen o texto</td></tr>
<tr><td><b>O</b> · <b>H</b> · <b>X</b></td><td>Nota adhesiva · Tapar zona (clic: descubrir) · Recortar zona</td></tr>
<tr><td><b>I</b> · <b>Y</b> · <b>Mayús+C</b></td><td>Regla · Transportador · Compás (otra vez: quitarlo)</td></tr>
<tr><td><b>Ctrl+A</b> · <b>Ctrl+D</b> · <b>Supr</b></td><td>Seleccionar todo · Duplicar · Eliminar lo seleccionado</td></tr>
<tr><td><b>B</b> · <b>R</b> · <b>C</b></td><td>Tipo de pincel · Relleno de figuras · Color</td></tr>
<tr><td><b>+ / -</b> o rueda</td><td>Grosor (tamaño de letra con Texto)</td></tr>
<tr><td><b>Mayús + rueda</b></td><td>Opacidad</td></tr>
<tr><td><b>Ctrl+Z / Ctrl+Y</b> · <b>Supr</b></td><td>Deshacer / rehacer · Borrar la página</td></tr>
<tr><td colspan="2"><br><b>Presentación</b></td></tr>
<tr><td><b>F</b> · <b>V</b> · <b>M</b></td><td>Foco · Cortina · Resaltar cursor y clics</td></tr>
<tr><td><b>Mayús+V</b> · <b>flechas</b></td><td>Cortina desde otro lado · Mover el borde de la cortina</td></tr>
<tr><td><b>Alt + rueda</b></td><td>Tamaño del foco</td></tr>
<tr><td><b>Mayús+F</b></td><td>Foco en círculo o en rectángulo</td></tr>
<tr><td><b>Z</b> · <b>Esc</b></td><td>Zoom · Salir del zoom o pasar a «Ratón libre»</td></tr>
<tr><td colspan="2"><br><b>Páginas y archivos</b></td></tr>
<tr><td><b>AvPág / RePág</b> · <b>N</b></td><td>Página siguiente / anterior · Página nueva</td></tr>
<tr><td><b>Ctrl+S</b> · <b>Ctrl+O</b> · <b>Ctrl+N</b> · <b>Ctrl+P</b></td><td>Guardar · Abrir · Nueva sesión · Exportar a PDF</td></tr>
<tr><td colspan="2"><br><b>Escribiendo texto</b>: Intro = nueva línea · Esc o clic fuera = terminar ·
Ctrl+V = pegar · flechas, Inicio y Fin = mover el cursor<br>
<b>Pantalla táctil</b>: un dedo dibuja · toque con dos dedos = deshacer · con tres = rehacer ·
con zoom, pellizcar acerca y aleja<br>
<b>Clic sobre un texto ya escrito</b> = editarlo (arrástralo para moverlo)<br>
<b>Barra básica</b> (lo más usado; lo demás en el botón ⋯) o <b>avanzada</b> (todo): botón
«Más opciones» o el de los deslizadores<br>
<b>Regla y transportador</b>: arrástralos para moverlos; el botón azul los gira (rueda: 1°).
Un trazo que empieza junto a su borde sale recto (o sigue el arco) ·
<b>Compás</b>: arrastra la pata amarilla para abrirlo y gira la punta del lápiz para dibujar</td></tr>
</table>
<p>Las capturas se guardan en:<br><code>{folder}</code></p>
"""
