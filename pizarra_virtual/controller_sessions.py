"""Sesiones: guardar, abrir, recuperar lo no guardado y exportar a PDF."""
from __future__ import annotations

import logging
import os
from datetime import datetime
from typing import TYPE_CHECKING

from PySide6.QtCore import QStandardPaths, Qt
from PySide6.QtGui import QAction, QImage, QPainter
from PySide6.QtWidgets import QApplication, QFileDialog, QMenu, QMessageBox

from . import __version__, autosave, icons, render, session, winutil
from .controller_part import ControllerPart
from .items import ImageItem
from .session import Page

if TYPE_CHECKING:  # pragma: no cover
    from .app import Controller

log = logging.getLogger(__name__)

PDF_SCALE, PDF_MAX_SIDE = 2.0, 3000  # resolución de las páginas del PDF


def documents_dir() -> str:
    base = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation) or os.path.expanduser("~")
    path = os.path.join(base, "Pizarra Virtual")
    try:
        os.makedirs(path, exist_ok=True)
    except OSError:
        return base
    return path


class Sessions(ControllerPart):
    def __init__(self, ctrl: "Controller"):
        super().__init__(ctrl)
        self.session_path: str | None = None
        self._recovered_edits = -1
        self._own_recoveries: list[str] = []  # copias «Recuperada» hechas en esta ejecución
        self._recovery_open: str | None = None  # copia recuperada que se está usando (se borra al guardar)
        self._recovery_box: QMessageBox | None = None  # pregunta de recuperación abierta
        self._suggested_name = ""  # nombre que se propone al guardar una clase recuperada
        self.autosaver = autosave.AutoSaver(winutil.app_data_dir(), self._autosave_snapshot,
                                            self._on_autosave_error, self)

    def adopt_leftovers(self) -> None:
        """Las copias que dejó una ejecución que no se cerró bien pasan a la lista de recuperadas."""
        self._set_recovered_list(self._recovered_list() + self.autosaver.adopt(documents_dir()))

    def ask_recovery(self) -> None:
        """Pregunta (en un cuadro que no desaparece solo) si se recupera el trabajo sin guardar de
        la última vez. No bloquea el arranque; si no se llega a responder, se pregunta la próxima vez."""
        found = [path for path in self._recovered_list() if os.path.isfile(path)]
        if not found or self.ctrl._shutting_down:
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
                          QMessageBox.StandardButton.NoButton, self.ctrl.toolbar)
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

    def save_recovery(self) -> str | None:
        """Guarda los cambios sin guardar en «Documentos\\Pizarra Virtual\\Recuperada …» y lo
        avisa al volver a abrir el programa."""
        self.ctrl._finish_all()
        if not self.ctrl.dirty or not self.ctrl.has_content():
            self.autosaver.discard()
            return None
        if self._recovered_edits == self.ctrl._edits:
            return None  # ya se guardó una copia y no cambió nada desde entonces
        name = autosave.recovered_name(datetime.now(), self.file_name())
        try:
            path = session.save_session(autosave.free_path(documents_dir(), name), self.ctrl.pages,
                                        self.ctrl.screen_keys(), trim=False)
        except (OSError, ValueError):
            log.exception("No se pudo guardar la copia de recuperación")
            return None
        # (sigue «sin guardar»: si Windows no llega a cerrarse, al salir se pregunta como siempre)
        self._recovered_edits = self.ctrl._edits
        self._own_recoveries.append(path)
        self._set_recovered_list([x for x in self._recovered_list() if x != path] + [path])
        self.autosaver.discard()  # (la copia de Documentos la reemplaza)
        log.info("Cambios sin guardar copiados en %s", path)
        return path

    def _recovered_list(self) -> list[str]:
        value = self.ctrl.settings.value("recovered_session")
        if not value:
            return []
        if isinstance(value, (list, tuple)):
            return [str(v) for v in value if v]
        return [line for line in str(value).splitlines() if line]

    def _set_recovered_list(self, paths: list[str]) -> None:
        if paths:
            self.ctrl.settings.setValue("recovered_session", "\n".join(paths))
        else:
            self.ctrl.settings.remove("recovered_session")
        self.ctrl.settings.sync()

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
        if self.ctrl._shutting_down or not (self.ctrl.dirty or self.ctrl.text_editor is not None):
            return None
        if self.ctrl._capturing or any(ov.drawing_busy for ov in self.ctrl.overlays.values()):
            return False
        # (copia de las listas: los elementos del historial no se modifican, así que otro hilo los puede leer)
        pages = [Page(history=list(pg.history), background=pg.background, pattern=pg.pattern) for pg in self.ctrl.pages]
        writing = None
        for key, ov in self.ctrl.overlays.items():
            item = ov.text_in_progress()
            if item is not None:
                pages[self.ctrl.page_index].history.append((key, item))
                writing = repr(item)
        if not any(pg.history for pg in pages) or (writing is None and self._recovered_edits == self.ctrl._edits):
            return None
        return (self.ctrl._edits, writing), pages, self.ctrl.screen_keys(), self.file_name()

    def _on_autosave_error(self, error: str) -> None:
        self.ctrl.notify("No se puede autoguardar", f"{error}\nGuarda la clase con Ctrl+S.", error=True)

    def file_name(self) -> str:
        """Nombre de la clase abierta, sin carpeta ni extensión («» si aún no tiene)."""
        if self.session_path:
            return os.path.splitext(os.path.basename(self.session_path))[0]
        return self._suggested_name

    def file_state(self) -> str:
        """P. ej. «Fracciones — cambios sin guardar»."""
        name = self.file_name() if self.session_path else "Clase sin nombre"
        if self.ctrl.dirty:
            return f"{name} — cambios sin guardar"
        return f"{name} — guardada" if self.session_path else f"{name} — sin cambios"

    def _show_file_state(self) -> None:
        self.ctrl.toolbar.sync_title()
        if self.ctrl.tray is not None:
            self.ctrl.tray.setToolTip(f"Pizarra Virtual {__version__}\n{self.file_state()}")

    def _ask_path(self, title: str, filt: str, default_name: str, save: bool) -> str | None:
        folder = os.path.dirname(self.session_path) if self.session_path else documents_dir()
        if save:
            path, _ = QFileDialog.getSaveFileName(self.ctrl.toolbar, title, os.path.join(folder, default_name), filt)
        else:
            path, _ = QFileDialog.getOpenFileName(self.ctrl.toolbar, title, folder, filt)
        return path or None

    def _session_name(self) -> str:
        return self.file_name() or "Clase"

    def save_session(self, path: str | None = None, ask: bool = False) -> bool:
        self.ctrl._finish_all()
        if path is None and (ask or not self.session_path):
            path = self._ask_path("Guardar sesión", "Sesión de Pizarra Virtual (*.pizarra)",
                                  self._session_name() + session.FILE_EXTENSION, save=True)
            if not path:
                return False
        path = path or self.session_path
        try:
            self.session_path = session.save_session(path, self.ctrl.pages, self.ctrl.screen_keys())
        except (OSError, ValueError) as exc:
            log.exception("No se pudo guardar la sesión")
            self.ctrl._error("No se pudo guardar la sesión", str(exc))
            return False
        self.ctrl.dirty = False
        self._drop_backups()
        opened, self._recovery_open = self._recovery_open, None
        if opened and os.path.normcase(os.path.abspath(opened)) != os.path.normcase(os.path.abspath(self.session_path)):
            try:
                os.remove(opened)  # la copia recuperada ya está guardada con su nombre
            except OSError:
                log.info("No se borró la copia recuperada %s", opened)
        self._suggested_name = ""
        self._show_file_state()
        self.ctrl.notify("Sesión guardada", self.session_path)
        self.ctrl._changed()
        return True

    def new_session(self) -> bool:
        """Clase nueva: una sola página en blanco (con la misma hoja) y sin archivo."""
        self.ctrl._finish_all()
        if not self.confirm_discard("empezar una sesión nueva"):
            return False
        self._replace_session([Page(background=self.ctrl.page.background, pattern=self.ctrl.page.pattern)], None)
        return True

    def _replace_session(self, pages: list[Page], path: str | None, recovered: str | None = None) -> None:
        """Cambia la clase abierta. Una recuperada queda sin nombre y «sin guardar»: así Ctrl+S
        pregunta dónde guardarla en vez de dejarla en la copia."""
        self._drop_backups()
        self.ctrl.pages = pages
        self.ctrl.page_index = 0
        self.session_path = path
        self._recovery_open = recovered
        self._suggested_name = autosave.original_name(recovered) if recovered else ""
        self.ctrl.dirty = recovered is not None
        self.ctrl._adapt_color()
        self._show_file_state()
        self.ctrl._rebuild(None)
        self.ctrl._changed(repaint=True)

    @staticmethod
    def _is_recovery(path: str) -> bool:
        folder, name = os.path.split(os.path.abspath(path))
        return name.startswith(autosave.RECOVERED_PREFIX) and \
            os.path.normcase(folder) == os.path.normcase(os.path.abspath(documents_dir()))

    def open_session(self, path: str | None = None) -> bool:
        self.ctrl._finish_all()
        if not self.confirm_discard("abrir otra sesión"):
            return False
        path = path or self._ask_path("Abrir sesión", "Sesión de Pizarra Virtual (*.pizarra)", "", save=False)
        if not path:
            return False
        try:
            pages = session.load_session(path, self.ctrl.screen_keys())
            self._check_pages(pages)  # antes de reemplazar la sesión actual
        except Exception as exc:  # archivo dañado: la sesión actual queda intacta
            log.exception("No se pudo abrir la sesión")
            self.ctrl._error("No se pudo abrir la sesión", f"{path}\n\n{exc}")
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
            for key in self.ctrl.screen_keys():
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
        keys = self.ctrl.screen_keys()
        out = []
        for page in self.ctrl.pages:
            used = [k for k in keys if any(key == k for key, _ in page.history)] or keys[:1]
            out.extend((page, key) for key in used)
        return out

    def iter_page_images(self):
        """Una imagen por página (y por pantalla con dibujos) para el PDF, de una en una: así el
        PDF se escribe sin tener todas las páginas en memoria a la vez."""
        for page, key in self._pdf_pages():
            ov = self.ctrl.overlays[key]
            # Suficiente para A4 (unos 3000 px de ancho); el doble en pantallas pequeñas
            scale = max(1.0, min(PDF_SCALE, PDF_MAX_SIDE / max(1, ov.width(), ov.height())))
            yield session.render_page(page, page.items_for(key), ov.width(), ov.height(), scale=scale)

    def page_images(self) -> list:
        return list(self.iter_page_images())

    def export_pdf(self, path: str | None = None) -> str | None:
        self.ctrl._finish_all()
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
            self.ctrl._error("No se pudo exportar el PDF", str(exc))
            return None
        finally:
            QApplication.restoreOverrideCursor()
        self.ctrl.notify("PDF exportado", out)
        return out

    def confirm_discard(self, action: str) -> bool:
        """Si hay cambios sin guardar pregunta si guardarlos. False = cancelar la acción."""
        # (vaciar una clase que está en un archivo sí es un cambio; una pizarra vacía y sin archivo, no)
        if not self.ctrl.dirty or not (self.session_path or self.ctrl.has_content()):
            return True
        box = QMessageBox(QMessageBox.Icon.Question, "Pizarra Virtual",
                          f"Hay cambios sin guardar. ¿Quieres guardarlos antes de {action}?",
                          QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard
                          | QMessageBox.StandardButton.Cancel, self.ctrl.toolbar)
        box.button(QMessageBox.StandardButton.Save).setText("Guardar")
        box.button(QMessageBox.StandardButton.Discard).setText("No guardar")
        box.button(QMessageBox.StandardButton.Cancel).setText("Cancelar")
        answer = box.exec()
        if answer == QMessageBox.StandardButton.Save:
            return self.save_session()
        return answer == QMessageBox.StandardButton.Discard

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
        act.triggered.connect(self.ctrl.confirm_delete_page)
        menu.addAction(act)
        act = QAction(icons.icon("folder", icon_color), "Abrir carpeta de capturas", menu)
        act.triggered.connect(self.ctrl.open_captures_folder)
        menu.addAction(act)
        return menu
