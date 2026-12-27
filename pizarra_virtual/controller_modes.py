"""Modos de la pizarra: dibujar, ratón libre u oculta."""
from __future__ import annotations

from typing import TYPE_CHECKING

from .controller_part import ControllerPart

if TYPE_CHECKING:  # pragma: no cover
    from .app import Controller


class Modes(ControllerPart):
    def __init__(self, ctrl: "Controller"):
        super().__init__(ctrl)
        self.drawing = True
        self.visible = True
        self._resume_drawing = True  # modo que había al ocultar la pizarra (vuelve al mostrarla)

    def set_drawing(self, on: bool) -> None:
        on = bool(on)
        if not on and self.ctrl.crop_active:  # en «Ratón libre» no puede quedar la pantalla congelada
            self.ctrl.abort_crop()
        if on and not self.visible:
            self._set_visible(True)
        if not on:
            self.ctrl._zoom_restore = None  # (se eligió el modo: al salir del zoom no hay nada que restaurar)
        self.drawing = on
        for ov in self.ctrl.overlays.values():
            ov.apply_input_mode()
        # Cambiar el modo de entrada puede reordenar las ventanas «siempre encima» y dejar
        # la barra debajo de la hoja: se vuelve a subir ahora y tras procesar ese cambio.
        self.ctrl._raise_toolbar(activate=on)
        self.ctrl._changed(repaint=True)

    @property
    def sheet_visible(self) -> bool:
        """La hoja de fondo (color y pauta) solo se muestra en modo «Dibujando»."""
        return self.drawing

    def toggle_drawing(self) -> None:
        self.set_drawing(not self.drawing or not self.visible)

    def _set_visible(self, on: bool) -> None:
        self.visible = on
        for ov in self.ctrl.overlays.values():
            if on:
                ov.show()
            else:
                ov.finish_current()
                ov.hide()
        if on:
            self.ctrl._raise_toolbar()

    def toggle_visible(self) -> None:
        if self.ctrl.crop_active:
            self.ctrl.abort_crop()
        if self.visible:
            before, self.ctrl._zoom_restore = self.ctrl._zoom_restore, None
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
        for ov in self.ctrl.overlays.values():
            ov.end_zoom()
        self._set_visible(False)
        self.drawing = False
        self._resume_drawing = resume_drawing
        self.ctrl._changed()

    def _restore_mode(self, state: dict) -> None:
        """Vuelve al modo que había antes de un recorte o de un zoom."""
        if not state["visible"]:
            self._hide_board(self._resume_drawing)
        elif not state["drawing"]:
            self.set_drawing(False)

    def escape(self) -> None:
        """Esc: cancela el recorte, sale del zoom o quita la selección; si no, pasa a «Ratón libre»."""
        if self.ctrl.crop_active:
            self.ctrl.cancel_crop()
        elif self.ctrl.zoom_active:
            self.ctrl.exit_zoom()
        elif self.ctrl.has_selection:
            for ov in self.ctrl.overlays.values():
                ov.clear_selection()
        else:
            self.set_drawing(False)
