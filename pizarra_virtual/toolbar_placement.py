"""Tamaño y sitio de la barra: una o dos columnas, que quepa en su pantalla y dónde la dejó el usuario."""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QPoint, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QBoxLayout

if TYPE_CHECKING:  # pragma: no cover
    from .toolbar import Toolbar

MIN_SCALE = 0.8  # lo mínimo que se reducen los botones para caber en pantallas muy bajas


class ToolbarPlacement(QObject):
    """Es un QObject hijo de la barra a propósito: así Qt corta sus avisos de pantalla y sus
    temporizadores al destruirla (la barra se rehace al cambiar de modo o de tamaño)."""

    def __init__(self, toolbar: "Toolbar"):
        super().__init__(toolbar)
        self.tb = toolbar
        self.ctrl = toolbar.ctrl
        # Posición elegida por el usuario (arrastrando la barra). Los movimientos que hace el
        # programa (mantenerla dentro de la pantalla, Windows al quitar un monitor...) no la cambian.
        self.user_pos: QPoint | None = None
        self._auto_move = False
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(400)
        self._save_timer.timeout.connect(self.save_position)
        self._watched_screen = None

    def watch(self) -> None:
        """Empieza a vigilar la pantalla de la barra (cuando su ventana ya existe)."""
        if self.tb.windowHandle() is not None:
            # Al llevar la barra a otra pantalla, o si cambia el área libre de la suya (resolución,
            # escala, barra de tareas), se recalcula si cabe en una columna.
            self.tb.windowHandle().screenChanged.connect(self._on_screen_changed)
            self._watch_screen(self.tb.windowHandle().screen())

    def _on_screen_changed(self, screen) -> None:
        self._watch_screen(screen)
        QTimer.singleShot(0, self.update_orientation)  # (se cancela solo si la barra se destruye)

    def _watch_screen(self, screen) -> None:
        if screen is self._watched_screen:
            return
        if self._watched_screen is not None:
            try:
                self._watched_screen.availableGeometryChanged.disconnect(self._on_screen_area_changed)
            except (RuntimeError, TypeError):  # (la pantalla ya no existe)
                pass
        self._watched_screen = screen
        if screen is not None:
            screen.availableGeometryChanged.connect(self._on_screen_area_changed)

    def _on_screen_area_changed(self, *_args) -> None:
        QTimer.singleShot(0, self.update_orientation)

    def refit(self) -> None:
        """Ajusta la ventana al contenido visible, inmediatamente.

        Qt guarda en caché el tamaño preferido de cada sección dentro del layout que la
        contiene; si ese valor se consultó antes de ocultar algo (Windows lo hace, p. ej.
        al mover o activar la ventana), la ventana conservaba el tamaño antiguo y solo
        se reducía su contenido. Aquí se vacían esas cachés (updateGeometry) y se
        invalidan los tres niveles antes de recalcular.
        """
        # (de dentro hacia fuera)
        containers = [*self.tb._columns, self.tb.top, self.tb.cols, self.tb.body, self.tb.panel]
        for w in containers:
            w.updateGeometry()
            w.layout().invalidate()
        self.tb.layout().invalidate()
        self.tb.layout().activate()
        hint = self.tb.layout().totalSizeHint()
        if self.tb.size() != hint:
            self.tb.setFixedSize(hint)

    def set_two_columns(self, two: bool) -> None:
        """Dos columnas lado a lado o una sola columna."""
        direction = QBoxLayout.Direction.LeftToRight if two else QBoxLayout.Direction.TopToBottom
        self.tb.body_layout.setDirection(direction)
        # En una columna, la columna ocupa todo el ancho de la cabecera (los botones, centrados)
        width = self.tb.col_width if two else max(self.tb.col_width, self.tb._header.sizeHint().width())
        for col in self.tb._columns:
            col.setFixedWidth(width)

    def update_orientation(self) -> None:
        """Una columna si la barra cabe en la altura de su pantalla; si no, dos columnas; y si ni
        así cabe (p. ej. modo táctil en 1366×768 al 150 %), botones algo más pequeños."""
        if self.tb.collapsed:
            self.refit()
        else:
            avail = self.tb._current_screen().availableGeometry()
            # Se mide con las opciones de la herramienta que más ocupa (el pincel: tipo de pincel,
            # formas perfectas, grosor y opacidad) para que la disposición no dependa de la
            # herramienta activa ni cambie al cambiarla. Relleno y negrita nunca se ven con el pincel.
            shown = (self.tb.brush_combo, self.tb.recognize_btn, self.tb.size_label, self.tb.size_slider,
                     self.tb.opacity_label, self.tb.opacity_slider)
            unshown = (self.tb.fill_btn, self.tb.bold_btn)
            saved = {w: not w.isHidden() for w in shown + unshown}
            for w in shown:
                w.setVisible(True)
            for w in unshown:
                w.setVisible(False)
            for two in (False, True):
                self.set_two_columns(two)
                self.refit()
                needed = self.tb.height()
                if needed <= avail.height():
                    break
            for w, vis in saved.items():
                w.setVisible(vis)
            self.refit()
            self._fit_scale(needed, avail.height())
        self.keep_on_screen()

    def _fit_scale(self, needed: int, room: int) -> None:
        """Pide a la aplicación rehacer la barra más pequeña, o con su tamaño normal si está
        reducida y ahora hay más sitio."""
        if needed > room and self.tb.k > MIN_SCALE:
            self.ctrl.fit_toolbar(max(MIN_SCALE, self.tb.k * room / needed * 0.98), room)
        elif self.tb.k < self.ctrl.touch_scale and room > self.ctrl.toolbar_fitted_height:
            self.ctrl.fit_toolbar(self.ctrl.touch_scale, room)

    def keep_on_screen(self) -> None:
        """Mantiene la barra dentro de la pantalla (y la cabecera siempre visible)."""
        avail = self.tb._current_screen().availableGeometry()
        geo = self.tb.frameGeometry()
        x = max(avail.left(), min(geo.left(), avail.right() - geo.width() + 1))
        y = max(avail.top(), min(geo.top(), avail.bottom() - geo.height() + 1))
        if (x, y) != (geo.left(), geo.top()):
            self.move_auto(QPoint(x, y))

    def move_auto(self, pos: QPoint) -> None:
        """Mueve la barra sin tomarlo como la posición elegida por el usuario."""
        self._auto_move = True
        try:
            self.tb.move(pos)
        finally:
            self._auto_move = False

    def restore_position(self) -> None:
        if str(self.ctrl.settings.value("toolbar/collapsed", "false")).lower() == "true":
            self.tb.set_collapsed(True)
        pos = self.ctrl.settings.value("toolbar/pos")
        if isinstance(pos, QPoint) and any(
                s.availableGeometry().adjusted(-20, -20, -40, -40).contains(pos) for s in QGuiApplication.screens()):
            self.user_pos = QPoint(pos)
            self.move_auto(pos)
            self.update_orientation()
            return
        # Sin posición guardada, o en un monitor que ahora no está: se coloca a la izquierda de la
        # principal, pero la posición guardada se conserva (vuelve a usarse si el monitor vuelve).
        avail = QGuiApplication.primaryScreen().availableGeometry()
        self.move_auto(QPoint(avail.left() + 16, avail.top() + 16))
        self.update_orientation()
        self.move_auto(QPoint(avail.left() + 16, avail.top() + max(16, (avail.height() - self.tb.height()) // 2)))

    def adopt_position(self, pos: QPoint, user_pos: QPoint | None) -> None:
        """Esta barra sustituye a otra: se queda donde estaba aquella (con su posición elegida)."""
        self.user_pos = QPoint(user_pos) if user_pos is not None else None
        self.move_auto(pos)
        self.update_orientation()

    def save_position(self) -> None:
        """Guarda la última posición que eligió el usuario (no la que forzó el programa)."""
        self._save_timer.stop()
        if self.user_pos is not None:
            self.ctrl.settings.setValue("toolbar/pos", self.user_pos)

    def moved(self) -> None:
        """La barra cambió de sitio."""
        # Solo cuenta como elegida por el usuario si la está arrastrando (botón pulsado): así no se
        # pierde cuando el programa o Windows la recolocan (p. ej. al desconectar un proyector).
        if (self.tb.isVisible() and not self._auto_move
                and QGuiApplication.mouseButtons() & Qt.MouseButton.LeftButton):
            self.user_pos = self.tb.pos()
            self._save_timer.start()  # se guarda al terminar de arrastrar, no en cada píxel
