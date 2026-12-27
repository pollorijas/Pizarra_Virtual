"""Construcción de la barra: crea sus controles y los coloca en la barra básica o la avanzada.

Los controles quedan como atributos de la barra (``toolbar.undo_btn``…), que es quien los usa.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, QSize, Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QBoxLayout, QButtonGroup, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLayout, QMenu, QPushButton,
    QSizePolicy, QSlider, QToolButton, QVBoxLayout, QWidget,
)

from . import icons
from .tools import (
    BACKGROUNDS, BASIC_TOOLS, BRUSH_LABELS, MAIN_TOOLS, PALETTE, PATTERNS, TOOL_SPECS, BrushType, Tool,
)

if TYPE_CHECKING:  # pragma: no cover
    from .toolbar import Toolbar


class _Header(QWidget):
    """Zona de arrastre de la barra."""

    def __init__(self, toolbar: "Toolbar"):
        super().__init__(toolbar)
        self._tb = toolbar
        self._offset: QPoint | None = None
        self.setCursor(Qt.CursorShape.SizeAllCursor)

    def mousePressEvent(self, e):  # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton:
            wh = self._tb.windowHandle()
            # Movimiento nativo: se comporta bien al pasar entre monitores con distinto DPI.
            if wh is not None and wh.startSystemMove():
                self._offset = None
            else:
                self._offset = e.globalPosition().toPoint() - self._tb.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):  # noqa: N802
        if self._offset is not None and e.buttons() & Qt.MouseButton.LeftButton:
            self._tb.move(e.globalPosition().toPoint() - self._offset)

    def mouseReleaseEvent(self, e):  # noqa: N802
        self._offset = None
        if e.button() == Qt.MouseButton.LeftButton:  # (terminó de arrastrarla)
            self._tb.save_position()


class ToolbarBuilder:
    def __init__(self, toolbar: "Toolbar"):
        self.tb = toolbar
        self.ctrl = toolbar.ctrl

    # ------------------------------------------------------------------ estructura

    def build(self) -> None:
        tb = self.tb
        outer = QVBoxLayout(tb)
        outer.setContentsMargins(0, 0, 0, 0)
        # La ventana adopta SIEMPRE el tamaño exacto de su contenido: al plegar la barra
        # se encoge la ventana (no solo su interior) y al desplegarla vuelve a crecer.
        outer.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)
        panel = QFrame(tb)
        panel.setObjectName("panel")
        tb.panel = panel
        outer.addWidget(panel)
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(8, 6, 8, 8)
        lay.setSpacing(6)
        self._build_header(lay)
        columns = self._build_body(lay)

        widgets = self._create_widgets()
        for b in (tb.draw_btn, tb.mouse_btn, tb.hide_btn):
            tb.top_layout.addWidget(b, 1)
        if tb.basic:
            self._layout_basic(*columns)
        else:
            self._layout_advanced(*columns)
        # Lo que esta barra no muestra queda guardado en un contenedor oculto: sigue existiendo
        # (sync() lo actualiza y sus menús funcionan), pero nunca se ve.
        tb._spare = QWidget(tb)
        tb._spare.hide()
        for w in widgets:
            if w.parentWidget() is None:
                w.setParent(tb._spare)
        tb.placement.set_two_columns(False)

    def _build_header(self, lay: QVBoxLayout) -> None:
        """Cabecera: nombre de la clase, modo táctil, plegar y salir."""
        tb = self.tb
        header = _Header(tb)
        header.setMinimumWidth(tb.col_width)
        tb._header = header
        hl = QHBoxLayout(header)
        hl.setContentsMargins(0, 0, 0, 0)
        # Nombre de la clase abierta y un punto si hay cambios sin guardar (sin ocupar otra fila)
        tb.title = title = QLabel()
        title.setObjectName("title")
        title.setTextFormat(Qt.TextFormat.RichText)
        title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        hl.addWidget(title, 1)
        small = int(22 * tb.k)
        tb.touch_btn = self._tool_button("touch", "Modo táctil: botones y menús más grandes para usar con el dedo\n"
                                                  "(dos dedos: deshacer · tres dedos: rehacer)", checkable=True)
        tb.touch_btn.setFixedSize(small, small)
        tb.touch_btn.setIconSize(QSize(int(16 * tb.k), int(16 * tb.k)))
        tb.touch_btn.clicked.connect(lambda c: self.ctrl.set_touch_mode(c))
        hl.addWidget(tb.touch_btn)
        tb.collapse_btn = self._tool_button("chevron_up", "Plegar / desplegar la barra")
        tb.collapse_btn.setFixedSize(small, small)
        tb.collapse_btn.setIconSize(QSize(int(16 * tb.k), int(16 * tb.k)))
        tb.collapse_btn.clicked.connect(tb.toggle_collapsed)
        hl.addWidget(tb.collapse_btn)
        tb.quit_btn = self._tool_button("power", "Salir de Pizarra Virtual")
        tb.quit_btn.setFixedSize(small, small)
        tb.quit_btn.setIconSize(QSize(int(16 * tb.k), int(16 * tb.k)))
        tb.quit_btn.clicked.connect(self.ctrl.quit)
        hl.addWidget(tb.quit_btn)
        lay.addWidget(header)
        title.ensurePolished()
        # (por partes: con escalado de Windows, los redondeos de la suma recortaban «Pizarra»)
        fm = title.fontMetrics()
        tb._name_width = fm.horizontalAdvance("Pizarra") + 2
        title.setMinimumWidth(fm.horizontalAdvance("⠿ ") + tb._name_width + fm.horizontalAdvance(" ●") + 2)
        tb.sync_title()

    def _build_body(self, lay: QVBoxLayout) -> list[QVBoxLayout]:
        """Cuerpo vacío: la fila de estados y las dos columnas (que devuelve)."""
        tb = self.tb
        # Cuerpo. Barra avanzada: dos bloques que en pantallas bajas (p. ej. 1366x768 al 150 %) se
        # colocan uno al lado del otro. Barra básica: igual, solo con lo más usado.
        tb.body = QWidget()
        body_lay = QVBoxLayout(tb.body)
        body_lay.setContentsMargins(0, 0, 0, 0)
        body_lay.setSpacing(4)
        # Arriba de todo, los tres estados de la pizarra: el resaltado es el actual
        tb.top = QWidget()
        tb.top_layout = QHBoxLayout(tb.top)
        tb.top_layout.setContentsMargins(0, 0, 0, 0)
        tb.top_layout.setSpacing(3)
        body_lay.addWidget(tb.top)
        tb.cols = QWidget()
        tb.body_layout = QBoxLayout(QBoxLayout.Direction.TopToBottom, tb.cols)
        tb.body_layout.setContentsMargins(0, 0, 0, 0)
        tb.body_layout.setSpacing(6)
        body_lay.addWidget(tb.cols)
        columns = []
        for _ in range(2):
            col = QWidget()
            col.setFixedWidth(tb.col_width)
            col_lay = QVBoxLayout(col)
            col_lay.setContentsMargins(0, 0, 0, 0)
            col_lay.setSpacing(4)
            tb.body_layout.addWidget(col, 0, Qt.AlignmentFlag.AlignTop)
            columns.append(col_lay)
        tb._columns = [lay_.parentWidget() for lay_ in columns]
        lay.addWidget(tb.body)
        return columns

    @staticmethod
    def _add_grid(col: QVBoxLayout, buttons, cols: int = 3) -> None:
        """Botones en filas de ``cols``, centrados en la columna."""
        grid = QGridLayout()
        grid.setSpacing(4)
        for i, b in enumerate(buttons):
            grid.addWidget(b, i // cols, i % cols)
        col.addLayout(grid)
        col.setAlignment(grid, Qt.AlignmentFlag.AlignHCenter)

    def _layout_advanced(self, c1: QVBoxLayout, c2: QVBoxLayout) -> None:
        """Barra avanzada: todas las herramientas y opciones."""
        tb = self.tb
        self._add_grid(c1, [tb.tool_buttons[t] for t in MAIN_TOOLS] + [
            tb.more_shapes_btn, tb.stamp_btn, tb.templates_btn, tb.select_btn, tb.note_btn,
            tb.instruments_btn])
        for w in (tb.brush_combo, tb.fill_btn, tb.recognize_btn, tb.bold_btn, tb.color_btn):
            c1.addWidget(w)
        c1.addWidget(tb.swatches, 0, Qt.AlignmentFlag.AlignHCenter)
        for w in (tb.size_label, tb.size_slider, tb.opacity_label, tb.opacity_slider, tb.bg_combo,
                  tb.pattern_combo):
            c2.addWidget(w)
        self._add_grid(c2, (tb.spot_btn, tb.curtain_btn, tb.cover_btn, tb.highlight_btn,
                            tb.keys_btn, tb.timer_btn))
        c2.addWidget(tb.page_label)
        pages = QHBoxLayout()
        pages.setSpacing(4)
        for b in (tb.prev_btn, tb.next_btn, tb.add_page_btn):
            pages.addWidget(b)
        c2.addLayout(pages)
        c2.setAlignment(pages, Qt.AlignmentFlag.AlignHCenter)
        self._add_grid(c2, (tb.undo_btn, tb.redo_btn, tb.clear_btn, tb.zoom_btn, tb.capture_btn,
                            tb.paste_btn, tb.folder_btn, tb.help_btn, tb.layout_btn))

    def _layout_basic(self, c1: QVBoxLayout, c2: QVBoxLayout) -> None:
        """Barra básica: lo más usado; lo demás, en el menú «Más»."""
        tb = self.tb
        self._add_grid(c1, [tb.tool_buttons[t] for t in BASIC_TOOLS] + [tb.note_btn, tb.more_btn])
        self._add_grid(c1, (tb.undo_btn, tb.redo_btn, tb.clear_btn))
        color = QHBoxLayout()
        color.setSpacing(4)
        color.addWidget(tb.color_btn, 1)
        color.addWidget(tb.opts_btn)
        c2.addLayout(color)
        c2.addWidget(tb.swatches, 0, Qt.AlignmentFlag.AlignHCenter)
        c2.addWidget(tb.size_label)
        c2.addWidget(tb.size_slider)
        self._add_grid(c2, (tb.prev_btn, tb.page_btn, tb.next_btn))
        c2.addWidget(tb.layout_btn)

    # ------------------------------------------------------------------ tipos de botón

    def _tool_button(self, icon_name: str, tip: str, checkable: bool = False) -> QToolButton:
        tb = self.tb
        b = QToolButton()
        b.setIcon(icons.icon(icon_name))
        b.setIconSize(QSize(int(20 * tb.k), int(20 * tb.k)))
        b.setFixedSize(tb.btn, tb.btn)
        b.setToolTip(tip)
        b.setCheckable(checkable)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        return b

    def _menu_button(self, icon_name: str, tip: str, build_menu, checkable: bool = True) -> QToolButton:
        """Botón que al pulsarlo despliega un menú (se reconstruye cada vez: muestra la opción actual)."""
        b = self._tool_button(icon_name, tip, checkable=checkable)
        b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        b.setStyleSheet("QToolButton::menu-indicator { image: none; width: 0px; }")
        menu = QMenu(b)
        menu.aboutToShow.connect(lambda m=menu: build_menu(m))
        b.setMenu(menu)
        return b

    def _wide_button(self, icon_name: str, tip: str, height: int = 30) -> QToolButton:
        """Botón con icono y texto que ocupa todo el ancho de la columna."""
        tb = self.tb
        b = QToolButton()
        b.setObjectName("mode")
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        b.setIcon(icons.icon(icon_name))
        b.setIconSize(QSize(int(18 * tb.k), int(18 * tb.k)))
        b.setFixedHeight(int(height * tb.k))
        b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        b.setToolTip(tip)
        return b

    def _state_button(self, icon_name: str, text: str, tip: str, slot) -> QToolButton:
        """Uno de los tres botones de estado (icono con su nombre debajo)."""
        tb = self.tb
        b = self._wide_button(icon_name, tip, 38)
        b.setObjectName("seg")
        b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        b.setText(text)
        b.setCheckable(True)

        def clicked():
            slot()
            tb.sync()  # (pulsar el que ya estaba activo no lo apaga)

        b.clicked.connect(clicked)
        return b

    def _option_button(self, text: str, tip: str, slot) -> QToolButton:
        tb = self.tb
        b = QToolButton()
        b.setText(text)
        b.setCheckable(True)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.setToolTip(tip)
        b.setFixedHeight(int(24 * tb.k))
        b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        b.clicked.connect(slot)
        return b

    # ------------------------------------------------------------------ controles

    def _create_widgets(self) -> list[QWidget]:
        """Crea todos los controles (los dos modos de barra usan los mismos); devuelve la lista."""
        tb = self.tb
        self._create_state()
        self._create_tools()
        self._create_tool_options()
        self._create_color()
        self._create_sliders()
        self._create_background()
        self._create_presentation()
        self._create_pages()
        self._create_actions()
        self._create_layout_button()
        return [w for w in vars(tb).values() if isinstance(w, QWidget) and w is not tb] + \
            list(tb.tool_buttons.values())

    def _create_state(self) -> None:
        tb, c = self.tb, self.ctrl
        # Estado de la pizarra: dibujar, ratón libre u oculta (siempre hay uno resaltado: el actual)
        tb.draw_btn = self._state_button("pencil", "Dibujar", "Dibujar sobre la pantalla (Ctrl+Alt+D)",
                                         lambda: c.set_drawing(True))
        tb.mouse_btn = self._state_button("mouse", "Ratón", "Ratón libre: lo dibujado sigue a la vista y los clics\n"
                                                            "llegan a las ventanas de debajo (Ctrl+Alt+D o Esc)",
                                          c.use_mouse)
        tb.hide_btn = self._state_button("eye_off", "Ocultar", "Ocultar todo lo dibujado; otra vez, vuelve a como\n"
                                                               "estaba (Ctrl+Alt+H)", c.toggle_visible)

    def _create_tools(self) -> None:
        """Herramientas y botones con menú."""
        tb, c = self.tb, self.ctrl
        tb.tool_group = QButtonGroup(tb)
        tb.tool_group.setExclusive(True)
        tb.tool_buttons: dict[Tool, QToolButton] = {}
        for tool in MAIN_TOOLS:
            spec = TOOL_SPECS[tool]
            b = self._tool_button(spec.icon, f"{spec.label}  [{spec.key}]", checkable=True)
            b.clicked.connect(lambda _=False, t=tool: c.set_tool(t))
            tb.tool_group.addButton(b)
            tb.tool_buttons[tool] = b
        tb.more_shapes_btn = self._menu_button("shapes_more", "Más figuras: polígonos, rombo, estrella, ejes,\n"
                                                               "flecha doble, flecha curva, llave…",
                                               tb.menus.build_shapes_menu)
        tb.stamp_btn = self._menu_button("stamp", "Sellos: ✔, ✘, estrella, carita, números, ?  [S]",
                                         tb.menus.build_stamps_menu)
        tb.templates_btn = self._menu_button("templates", "Plantillas: mapa conceptual, línea de tiempo,\n"
                                                          "diagramas de Venn, tablas, esquema de redacción…",
                                             tb.menus.build_templates_menu, checkable=False)
        spec = TOOL_SPECS[Tool.SELECT]
        tb.select_btn = self._tool_button(spec.icon, "Seleccionar y mover  [A]\nClic en algo o arrastra un lazo; "
                                                     "arrastra para mover, la esquina para cambiar el tamaño.\n"
                                                     "Supr: eliminar · Ctrl+D: duplicar · Ctrl+A: todo",
                                          checkable=True)
        tb.select_btn.clicked.connect(lambda: c.set_tool(Tool.SELECT))
        tb.tool_group.addButton(tb.select_btn)
        tb.tool_buttons[Tool.SELECT] = tb.select_btn
        tb.timer_btn = self._menu_button("timer", "Temporizador en pantalla (cuenta regresiva o cronómetro)",
                                         tb.menus.build_timer_menu, checkable=False)
        tb.paste_btn = self._tool_button("paste", "Pegar una imagen o un texto copiado  [Ctrl+V]")
        tb.paste_btn.clicked.connect(lambda: c.paste())
        tb.note_btn = self._menu_button("note", "Nota adhesiva  [O]: haz clic donde quieras pegarla y escribe.\n"
                                                "Elige aquí el color del papel.", tb.menus.build_notes_menu)
        tb.instruments_btn = self._menu_button(
            "ruler", "Instrumentos de geometría: regla [I], transportador [Y] y compás [Mayús+C].\n"
                     "Arrástralos para moverlos; el botón azul los gira. Un trazo que empieza\n"
                     "junto a la regla sale recto; el compás dibuja al girar la punta del lápiz.",
            tb.menus.build_instruments_menu)
        # Barra básica: un solo botón con lo demás (fondo, pauta, figuras, presentación, páginas…)
        tb.more_btn = self._menu_button("more", "Más: fondo y pauta de la pizarra, más figuras, presentación\n"
                                                "(foco, cortina, temporizador, zoom), páginas, capturas y sesión",
                                        tb.menus.build_basic_menu)

    def _create_tool_options(self) -> None:
        """Opciones de la herramienta."""
        tb, c = self.tb, self.ctrl
        tb.brush_combo = QComboBox()
        tb.brush_combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        tb.brush_combo.setToolTip("Tipo de pincel [B]")
        for bt, label in BRUSH_LABELS.items():
            tb.brush_combo.addItem(label, bt.value)
        tb.brush_combo.currentIndexChanged.connect(
            lambda i: c.set_brush_type(BrushType(tb.brush_combo.itemData(i))))

        tb.fill_btn = self._option_button("Relleno", "Figuras rellenas [R]", lambda on: c.set_fill(on))
        # Formas perfectas (reconocimiento de formas): opción que se activa a voluntad
        tb.recognize_btn = self._option_button(
            "Formas perfectas",
            "Formas perfectas [G]: al soltar el trazo, las líneas, círculos,\n"
            "rectángulos y polígonos dibujados a mano se vuelven figuras exactas.\n"
            "Desactívalo para dibujar libremente.", lambda on: c.set_recognize_shapes(on))
        small_font = QFont(tb.recognize_btn.font())
        small_font.setPixelSize(int(10 * tb.k))
        tb.recognize_btn.setFont(small_font)
        tb.bold_btn = self._option_button("Negrita", "Texto en negrita", lambda on: c.set_text_bold(on))
        tb.bold_btn.setIcon(icons.icon("bold"))
        tb.bold_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)

    def _create_color(self) -> None:
        """Color, y las opciones en la barra básica."""
        tb, c = self.tb, self.ctrl
        tb.color_btn = QPushButton()
        tb.color_btn.setObjectName("current")
        tb.color_btn.setFixedHeight(int(26 * tb.k))
        tb.color_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        tb.color_btn.setToolTip("Elegir color personalizado [C]")
        tb.color_btn.clicked.connect(tb.pick_color)
        tb.swatches = QWidget()
        sw = QGridLayout(tb.swatches)
        sw.setContentsMargins(0, 0, 0, 0)
        sw.setSpacing(4)
        tb.swatch_buttons: list[QPushButton] = []
        tb._swatch_colors: list[str] = []  # (los pone sync(): dependen del fondo)
        for idx in range(len(PALETTE)):
            b = QPushButton()
            b.setObjectName("swatch")
            b.setFixedSize(int(22 * tb.k), int(22 * tb.k))
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(lambda _=False, i=idx: c.set_color(QColor(tb._swatch_colors[i])))
            tb.swatch_buttons.append(b)
            sw.addWidget(b, idx // 4, idx % 4)

        # Barra básica: opciones de la herramienta (la avanzada las muestra directamente)
        tb.opts_btn = self._menu_button("options", "Opciones de la herramienta: tipo de pincel, formas\n"
                                                   "perfectas, relleno, negrita y opacidad",
                                        tb.menus.build_options_menu, checkable=False)
        tb.opts_btn.setFixedHeight(int(26 * tb.k))

    def _create_sliders(self) -> None:
        """Grosor y opacidad."""
        tb, c = self.tb, self.ctrl
        tb.size_label = QLabel()
        tb.size_slider = QSlider(Qt.Orientation.Horizontal)
        tb.size_slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        tb.size_slider.setToolTip("Grosor (rueda del ratón sobre la pizarra, o teclas + / -)")
        tb.size_slider.valueChanged.connect(lambda v: c.set_size(v))
        tb.opacity_label = QLabel()
        tb.opacity_slider = QSlider(Qt.Orientation.Horizontal)
        tb.opacity_slider.setRange(5, 100)
        tb.opacity_slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        tb.opacity_slider.setToolTip("Opacidad (Mayús + rueda del ratón)")
        tb.opacity_slider.valueChanged.connect(lambda v: c.set_opacity(v))

    def _create_background(self) -> None:
        tb, c = self.tb, self.ctrl
        # Fondo y pauta (sin rótulo: la barra debe caber en pantallas bajas)
        tb.bg_combo = QComboBox()
        tb.bg_combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        tb.bg_combo.setToolTip("Fondo de la pizarra: transparente, oscurecer el escritorio, blanca o verde")
        for key, label in BACKGROUNDS.items():
            tb.bg_combo.addItem(label, key)
        tb.bg_combo.currentIndexChanged.connect(lambda i: c.set_background(tb.bg_combo.itemData(i)))
        tb.pattern_combo = QComboBox()
        tb.pattern_combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        tb.pattern_combo.setToolTip("Pauta de la página: cuadrícula, rayado, caligrafía, plano cartesiano…")
        for key, label in PATTERNS.items():
            tb.pattern_combo.addItem(label, key)
        tb.pattern_combo.currentIndexChanged.connect(lambda i: c.set_pattern(tb.pattern_combo.itemData(i)))

    def _create_presentation(self) -> None:
        """Presentación: foco, cortina, tapar, resaltar y teclas."""
        tb, c = self.tb, self.ctrl
        tb.spot_btn = self._tool_button("spotlight", "Foco: oscurece todo menos alrededor del cursor\n"
                                                     "[F / Ctrl+Alt+F] · Alt + rueda: tamaño\n"
                                                     "Clic derecho o Mayús+F: círculo o rectángulo", checkable=True)
        tb.spot_btn.clicked.connect(lambda: c.toggle_spotlight())
        tb.spot_btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        tb.spot_btn.customContextMenuRequested.connect(tb.menus.show_spotlight_menu)
        tb.curtain_btn = self._menu_button("curtain", "Cortina: tapa la pantalla y se descubre poco a poco\n"
                                                       "desde arriba, abajo, la izquierda o la derecha.\n"
                                                       "[V] quitar/poner · [Mayús+V] cambiar de lado ·\n"
                                                       "arrástrala o usa las flechas", tb.menus.build_curtain_menu)
        spec = TOOL_SPECS[Tool.COVER]
        tb.cover_btn = self._tool_button(spec.icon, "Tapar zona  [H]: arrastra para tapar una parte (p. ej. las\n"
                                                    "respuestas); un clic sobre ella la descubre.", checkable=True)
        tb.cover_btn.clicked.connect(lambda: c.set_tool(Tool.COVER))
        tb.tool_group.addButton(tb.cover_btn)
        tb.tool_buttons[Tool.COVER] = tb.cover_btn
        tb.highlight_btn = self._tool_button("highlight", "Resaltar el cursor y los clics [M / Ctrl+Alt+M]",
                                             checkable=True)
        tb.highlight_btn.clicked.connect(lambda: c.toggle_highlight())
        tb.keys_btn = self._tool_button("keys", "Mostrar en pantalla los atajos que se pulsan\n"
                                                "(Ctrl + C, Alt + Tab, Intro…) [Ctrl+Alt+K].\n"
                                                "El texto que se escribe no se muestra.", checkable=True)
        tb.keys_btn.clicked.connect(lambda: c.toggle_show_keys())

    def _create_pages(self) -> None:
        """Páginas."""
        tb, c = self.tb, self.ctrl
        tb.page_label = QLabel()
        tb.page_label.setObjectName("section")
        tb.prev_btn = self._tool_button("page_prev", "Página anterior [RePág]")
        tb.prev_btn.clicked.connect(c.prev_page)
        tb.next_btn = self._tool_button("page_next", "Página siguiente [AvPág]")
        tb.next_btn.clicked.connect(c.next_page)
        tb.add_page_btn = self._tool_button("page_add", "Página nueva [N]")
        tb.add_page_btn.clicked.connect(c.new_page)

        # Barra básica: «1/3» entre las flechas, con el menú de la página
        tb.page_btn = self._menu_button("page_add", "Página actual y total: añadir o eliminar páginas",
                                        tb.menus.build_page_menu, checkable=False)
        tb.page_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)

    def _create_actions(self) -> None:
        """Deshacer, borrar, captura, sesión, zoom y ayuda."""
        tb, c = self.tb, self.ctrl
        tb.undo_btn = self._tool_button("undo", "Deshacer (Ctrl+Z)")
        tb.undo_btn.clicked.connect(c.undo)
        tb.redo_btn = self._tool_button("redo", "Rehacer (Ctrl+Y)")
        tb.redo_btn.clicked.connect(c.redo)
        tb.clear_btn = self._tool_button("trash", "Borrar todo (Supr)")
        tb.clear_btn.clicked.connect(c.clear_all)
        tb.capture_btn = self._tool_button("camera", "Captura de pantalla y recortar zona [X]")
        tb.capture_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        tb.capture_btn.setMenu(c.build_capture_menu(tb.capture_btn))
        tb.folder_btn = self._tool_button("file", "Sesión: abrir, guardar, exportar a PDF")
        tb.folder_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        tb.folder_btn.setMenu(c.build_file_menu(tb.folder_btn))
        tb.zoom_btn = self._tool_button("zoom", "Zoom: ampliar la zona bajo el cursor (Z / Ctrl+Alt+Z)",
                                        checkable=True)
        tb.zoom_btn.clicked.connect(lambda: c.toggle_zoom())
        tb.help_btn = self._tool_button("help", "Ayuda: atajos de teclado (F1) y manual de usuario")
        tb.help_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        help_menu = QMenu(tb.help_btn)
        help_menu.addAction(icons.icon("help"), "Atajos de teclado\tF1", c.show_help)
        help_menu.addAction(icons.icon("pdf"), "Manual de usuario (PDF)", c.open_manual)
        tb.help_btn.setMenu(help_menu)

    def _create_layout_button(self) -> None:
        """Cambiar entre la barra básica y la avanzada."""
        tb, c = self.tb, self.ctrl
        if tb.basic:
            tb.layout_btn = self._wide_button("options", "Mostrar todas las herramientas y opciones (barra avanzada)",
                                                26)
            tb.layout_btn.setText("Más opciones")
            tb.layout_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        else:
            tb.layout_btn = self._tool_button("options", "Barra básica: solo las herramientas más usadas\n"
                                                           "(más pequeña, para pantallas de poca resolución)")
        tb.layout_btn.clicked.connect(lambda: c.set_basic_toolbar(not tb.basic))
