"""Lo seleccionado y lo que se pega: mover, duplicar, eliminar, portapapeles y plantillas."""
from __future__ import annotations

import uuid

from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import QCursor, QGuiApplication, QImage

from . import render, templates
from .controller_part import ControllerPart
from .items import DeleteItem, DuplicateItem, ImageItem, TextItem
from .overlay import Overlay
from .tools import Tool


class Selection(ControllerPart):
    def insert_template(self, key: str) -> None:
        """Inserta una plantilla centrada en la pantalla donde está el cursor (un solo paso de deshacer)."""
        if key not in templates.TEMPLATES:
            return
        self.ctrl._finish_all()
        if not self.ctrl.visible:
            self.ctrl._set_visible(True)
        ov = self.ctrl.overlay_for_screen(self.ctrl.current_screen()) or next(iter(self.ctrl.overlays.values()), None)
        if ov is None:
            return
        if ov.zoom_active:
            ov.end_zoom()
        w, h = ov.width(), ov.height()
        area = QRectF(w * 0.08, h * 0.1, w * 0.84, h * 0.8)
        line = max(2.0, min(6.0, float(self.ctrl.sizes[Tool.RECT])))
        group = templates.build(key, area, self.ctrl.color.getRgb(), line)
        self.ctrl.push(ov.key, group)
        ov.apply_item(group)
        # Lista para escribir: con Texto, un clic sobre cualquier rótulo lo edita.
        self.ctrl.set_tool(Tool.TEXT)
        self.ctrl.notify("Plantilla insertada", templates.TEMPLATES[key][0] + ". Haz clic en un texto para cambiarlo; "
                    "Ctrl+Z la quita.")

    def selection_overlay(self) -> Overlay | None:
        return next((ov for ov in self.ctrl.overlays.values() if ov.selection), None)

    def selection_changed(self) -> None:
        self.ctrl.state_changed.emit()

    @property
    def has_selection(self) -> bool:
        return self.selection_overlay() is not None

    def delete_selection(self) -> bool:
        ov = self.selection_overlay()
        if ov is None:
            return False
        uids = list(ov.selection)
        ov.clear_selection()
        self.ctrl.push(ov.key, DeleteItem(uids))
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
        self.ctrl.push(ov.key, DuplicateItem(uids, new))
        ov.rebuild()
        ov.set_selection(new)  # la copia queda seleccionada, lista para moverla
        return True

    def select_all(self) -> None:
        if self.ctrl.tool != Tool.SELECT:
            self.ctrl.set_tool(Tool.SELECT)
        ov = self.ctrl.overlay_for_screen(self.ctrl.current_screen()) or next(iter(self.ctrl.overlays.values()), None)
        if ov is not None:
            ov.select_all()

    def paste(self) -> bool:
        """Pega lo que haya en el portapapeles: una imagen (o un archivo de imagen) o un texto.

        Se coloca centrado en el cursor y queda seleccionado para moverlo o cambiar su tamaño.
        """
        self.ctrl._finish_all()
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
        self.ctrl.notify("Nada que pegar", "Copia una imagen o un texto y vuelve a pulsar Ctrl+V.")
        return False

    def _paste_target(self) -> tuple[Overlay | None, QPointF]:
        ov = self.ctrl.overlay_for_screen(self.ctrl.current_screen()) or next(iter(self.ctrl.overlays.values()), None)
        if ov is None:
            return None, QPointF()
        if not self.ctrl.visible:
            self.ctrl._set_visible(True)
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
        self.ctrl.push(ov.key, item)
        ov.apply_item(item)
        self.ctrl.set_tool(Tool.SELECT)
        ov.set_selection([item.uid])
        return True

    def paste_text(self, text: str) -> bool:
        ov, at = self._paste_target()
        if ov is None:
            return False
        item = TextItem(self.ctrl.color.getRgb(), float(self.ctrl.sizes[Tool.TEXT]),
                        self.ctrl.opacities[Tool.TEXT] / 100.0,
                        at.x(), at.y(), render.pasteable_text(text), self.ctrl.text_bold)
        self.ctrl.push(ov.key, item)
        ov.apply_item(item)
        self.ctrl.set_tool(Tool.SELECT)
        ov.set_selection([item.uid])
        return True

    def delete_key(self) -> None:
        """Supr: borra la selección si la hay; si no, la página (como antes)."""
        if not self.delete_selection():
            self.ctrl.clear_all()
