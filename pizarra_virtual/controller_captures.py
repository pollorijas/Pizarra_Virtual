"""Lo que congela la pantalla: zoom, recorte de una zona y capturas."""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, QTimer
from PySide6.QtGui import QAction, QColor, QCursor, QGuiApplication, QImage
from PySide6.QtWidgets import QMenu

from . import capture, icons, winutil
from .controller_part import ControllerPart
from .items import ImageItem
from .overlay import Overlay
from .tools import Tool

if TYPE_CHECKING:  # pragma: no cover
    from .app import Controller

log = logging.getLogger(__name__)

CAPTURE_DELAY_MS = 250  # tiempo para que Windows retire la superposición antes de capturar


class Captures(ControllerPart):
    def __init__(self, ctrl: "Controller"):
        super().__init__(ctrl)
        self.last_capture: str | None = None
        self._capturing = False
        self._zoom_restore: dict | None = None  # modo que había al empezar el zoom (vuelve al salir)
        self._crop: dict | None = None  # recorte en curso: destino y estado a restaurar
        self._timer_was_visible = False  # (el temporizador se oculta durante las capturas)

    @property
    def zoom_active(self) -> bool:
        return any(ov.zoom_active for ov in self.ctrl.overlays.values())

    def toggle_zoom(self) -> None:
        if self.zoom_active:
            self.exit_zoom()
        else:
            self.start_zoom()

    def start_zoom(self) -> None:
        """Congela la pantalla bajo el cursor y la muestra ampliada para señalar detalles."""
        if self._capturing or self.crop_active:  # (durante un recorte, Z no hace nada)
            return
        screen = self.ctrl.current_screen()
        ov = self.ctrl.overlay_for_screen(screen)
        if ov is None:
            return
        self.ctrl._finish_all()
        self._capturing = True  # (después: si lo anterior fallara, no quedaría bloqueado para siempre)
        anchor = QPointF(ov.mapFromGlobal(QCursor.pos()))
        toolbar_visible = self.ctrl.toolbar.isVisible()
        self.ctrl.toolbar.hide()
        self._hide_timer_for_grab()
        ov.hide()
        QTimer.singleShot(CAPTURE_DELAY_MS, lambda: self._do_start_zoom(screen, ov, anchor, toolbar_visible))

    def _do_start_zoom(self, screen, ov: Overlay, anchor: QPointF, toolbar_visible: bool) -> None:
        if self.ctrl._shutting_down:  # (se cerró el programa durante la pausa)
            return
        try:
            self._check_screen_still_here(ov)
            shot = capture.grab_screen(screen)
            if shot.isNull():
                raise OSError("No se pudo capturar la pantalla")
            before = {"visible": self.ctrl.visible, "drawing": self.ctrl.drawing}
            self.ctrl.visible = True
            self.ctrl.drawing = True
            ov.start_zoom(shot, anchor)
            self._zoom_restore = before
        except Exception as exc:  # pragma: no cover - errores del sistema
            log.exception("No se pudo iniciar el zoom")
            self.ctrl.notify("Error al hacer zoom", str(exc), error=True)
        finally:
            for o in self.ctrl.overlays.values():
                if self.ctrl.visible:
                    o.show()
                    o.apply_input_mode()
            self._restore_timer_after_grab()
            if toolbar_visible or self.ctrl.drawing:
                self.ctrl._raise_toolbar(activate=self.ctrl.drawing)
            self._capturing = False
            self.ctrl._changed(cursor=True)

    @property
    def crop_active(self) -> bool:
        return any(ov.crop_active for ov in self.ctrl.overlays.values())

    def start_crop(self, with_drawing: bool = True, to_board: bool = False) -> None:
        """Congela la pantalla del cursor para recortar una zona arrastrando un rectángulo.

        La zona se guarda en la carpeta de capturas y se copia al portapapeles, o, con
        ``to_board``, se pega en la pizarra como imagen (en el mismo lugar, lista para moverla).
        """
        if self._capturing or self.crop_active:
            return
        screen = self.ctrl.current_screen()
        ov = self.ctrl.overlay_for_screen(screen)
        if ov is None:
            return
        self.ctrl._finish_all()
        self._capturing = True
        with_drawing = with_drawing and self.ctrl.visible  # (lo ocultado no aparece en el recorte)
        restore = {"drawing": self.ctrl.drawing, "visible": self.ctrl.visible, "to_board": to_board}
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
        sheet = self.ctrl.sheet_visible
        toolbar_visible = self.ctrl.toolbar.isVisible()
        self.ctrl.toolbar.hide()
        self._hide_timer_for_grab()
        for o in self.ctrl.overlays.values():
            o.hide()
        QTimer.singleShot(CAPTURE_DELAY_MS, lambda: self._do_start_crop(screen, ov, with_drawing, sheet, restore,
                                                                        toolbar_visible))

    def _check_screen_still_here(self, ov: Overlay) -> None:
        """La pantalla pudo desconectarse durante la pausa antes de capturarla."""
        if ov not in self.ctrl.overlays.values():
            raise OSError("La pantalla se desconectó")

    def _crop_failed(self, ov: Overlay, restore: dict, exc: Exception) -> None:
        """No se pudo empezar el recorte: se avisa y, si ya se había cambiado de modo, se vuelve
        al anterior (no queda la pizarra en «Dibujando» ni un recorte a medias)."""
        log.exception("No se pudo iniciar el recorte")
        self.ctrl.notify("Error al recortar", str(exc), error=True)
        if self._crop is not None:
            self._crop = None
            ov.end_crop()
            self._restore_after_crop(restore)

    def _do_start_crop(self, screen, ov: Overlay, with_drawing: bool, sheet: bool, restore: dict,
                       toolbar_visible: bool) -> None:
        if self.ctrl._shutting_down:  # (se cerró el programa durante la pausa)
            return
        try:
            self._check_screen_still_here(ov)
            shot = capture.grab_screen(screen)
            if shot.isNull():
                raise OSError("No se pudo capturar la pantalla")
            if with_drawing:
                shot = capture.compose_drawing(shot, ov.canvas,
                                               self.ctrl.background_color(interactive=False) if sheet
                                               else QColor(0, 0, 0, 0),
                                               ov.pattern_image() if sheet else None)
            self._begin_crop(ov, shot, restore)
        except Exception as exc:  # pragma: no cover - errores del sistema
            self._crop_failed(ov, restore, exc)
        finally:
            for o in self.ctrl.overlays.values():
                if self.ctrl.visible:
                    o.show()
                    o.apply_input_mode()
            self._restore_timer_after_grab()
            if toolbar_visible or self.ctrl.drawing:
                # (en «Ratón libre» no se le quita el foco a la aplicación de debajo)
                self.ctrl._raise_toolbar(activate=self.ctrl.drawing)
            self._capturing = False
            self.ctrl._changed(cursor=True)

    def _begin_crop(self, ov: Overlay, shot: QImage, restore: dict) -> None:
        self._crop = restore
        self.ctrl.visible = True
        self.ctrl.drawing = True  # la pizarra recibe el ratón mientras se elige la zona
        ov.show()
        ov.apply_input_mode()
        ov.start_crop(shot)
        self.ctrl._raise_toolbar(activate=True)  # Esc (en la barra) cancela el recorte
        self.ctrl._changed()

    def abort_crop(self) -> None:
        """Quita el recorte sin restaurar el modo anterior (se está cambiando de modo)."""
        self._crop = None
        for ov in self.ctrl.overlays.values():
            ov.end_crop()
        self.ctrl._changed(cursor=True)

    def cancel_crop(self) -> None:
        for ov in self.ctrl.overlays.values():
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
            self.ctrl.push(ov.key, item)
            ov.apply_item(item)
            self.ctrl.set_drawing(True)  # queda en «Dibujando» (para moverla), con la barra encima
            self.ctrl.set_tool(Tool.SELECT)
            ov.set_selection([item.uid])
            self.ctrl.notify("Zona pegada en la pizarra", "Arrástrala para moverla; la esquina cambia su tamaño.")
            return
        try:
            path = capture.save_capture(img)
            self.last_capture = path
            QGuiApplication.clipboard().setImage(img)
            self.ctrl.notify("Recorte guardado", f"{path}\n(También se copió al portapapeles)", capture=True)
        except Exception as exc:  # pragma: no cover - errores de E/S del sistema
            log.exception("No se pudo guardar el recorte")
            self.ctrl.notify("Error al recortar", str(exc), error=True)
        self._restore_after_crop(state)

    def _restore_after_crop(self, state: dict) -> None:
        self.ctrl._restore_mode(state)
        self.ctrl._changed(cursor=True)

    def exit_zoom(self) -> None:
        for ov in self.ctrl.overlays.values():
            ov.end_zoom()
        before, self._zoom_restore = self._zoom_restore, None
        if before is not None:
            self.ctrl._restore_mode(before)
        self.ctrl._changed(cursor=True)

    def zoom_changed(self, ov: Overlay) -> None:
        self.ctrl.state_changed.emit()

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

    def capture(self, with_drawing: bool = True, all_screens: bool = False) -> None:
        """Oculta la pizarra, captura la pantalla y guarda el PNG en «Capturas Pizarra»."""
        if self._capturing:
            return
        self.ctrl._finish_all()
        self._capturing = True
        screens = list(QGuiApplication.screens()) if all_screens else [self.ctrl.current_screen()]
        with_drawing = with_drawing and self.ctrl.visible  # (con la pizarra oculta, lo dibujado no sale)
        toolbar_visible = self.ctrl.toolbar.isVisible()
        self.ctrl.toolbar.hide()
        self._hide_timer_for_grab()
        for ov in self.ctrl.overlays.values():
            ov.hide()
        QTimer.singleShot(CAPTURE_DELAY_MS, lambda: self._do_capture(screens, with_drawing, toolbar_visible))

    def _do_capture(self, screens, with_drawing: bool, toolbar_visible: bool) -> None:
        try:
            parts = []
            for s in screens:
                ov = self.ctrl.overlay_for_screen(s)
                if ov is not None and ov.zoom_active:
                    # En zoom se guarda exactamente la vista ampliada.
                    shot = ov.render_view(with_drawing)
                else:
                    shot = capture.grab_screen(s)
                    if with_drawing:
                        sheet = self.ctrl.sheet_visible  # lo mismo que se ve en pantalla
                        shot = capture.compose_drawing(shot, ov.canvas if ov else None,
                                                       self.ctrl.background_color(interactive=False) if sheet
                                                       else QColor(0, 0, 0, 0),
                                                       ov.pattern_image() if ov and sheet else None)
                parts.append((s.geometry(), shot))
            img = capture.stitch(parts)
            path = capture.save_capture(img)
            self.last_capture = path
            QGuiApplication.clipboard().setImage(img)
            self.ctrl.notify("Captura guardada", f"{path}\n(También se copió al portapapeles)", capture=True)
            log.info("Captura guardada en %s", path)
        except Exception as exc:  # pragma: no cover - errores de E/S del sistema
            log.exception("Error al capturar la pantalla")
            self.ctrl.notify("Error al capturar", str(exc), error=True)
        finally:
            if self.ctrl.visible:  # (se pudo ocultar durante la pausa: entonces no reaparece)
                for ov in self.ctrl.overlays.values():
                    ov.show()
            self._restore_timer_after_grab()
            if toolbar_visible:
                self.ctrl._raise_toolbar(activate=self.ctrl.drawing)
            self._capturing = False

    def _hide_timer_for_grab(self) -> None:
        """El temporizador no debe salir en las capturas ni quedar congelado dentro del zoom."""
        self._timer_was_visible = self.ctrl.timer_visible
        if self._timer_was_visible:
            self.ctrl.timer_window.hide()

    def _restore_timer_after_grab(self) -> None:
        if self._timer_was_visible and self.ctrl.timer_window is not None:
            self.ctrl.timer_window.show()
            self.ctrl.timer_window.raise_()
        self._timer_was_visible = False

    def open_captures_folder(self) -> None:
        try:
            winutil.open_folder(capture.captures_dir())
        except Exception as exc:  # pragma: no cover
            log.exception("No se pudo abrir la carpeta de capturas")
            self.ctrl.notify("Error", str(exc), error=True)
