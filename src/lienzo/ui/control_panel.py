"""The control panel: everything Lienzo lets you change, in one window.

It never stores anything itself: every control calls the app (``Lienzo``),
and ``sync()`` paints the controls from the app's configuration. The app
calls ``sync()`` after any change, wherever it came from (the panel, the tray
menu, a widget's ×), so the two can never disagree.
"""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFileDialog,
    QMessageBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..core import autostart
from ..core.color import RGB, mix
from ..core.config import BACKDROP_BLUR, BACKDROP_TINT, COLORS_FROM_WALLPAPER
from ..core.layouts import KINDS
from ..core.peek import GESTURE_NAMES, GESTURES
from ..core.style import (
    BARE,
    CRISTAL,
    DISPLAY_FONTS,
    GLASS,
    MAX_OPACITY,
    MAX_RADIUS,
    MIN_OPACITY,
    SOLID,
    display_font_name,
    resolve,
)
from . import fonts
from .controls import ColorDot, StyleCard, ToggleSwitch
from .painting import css

if TYPE_CHECKING:
    from ..app import Lienzo

PRESET_ACCENTS: tuple[tuple[str, RGB], ...] = (
    ("Ámbar", (242, 197, 110)),
    ("Coral", (240, 128, 100)),
    ("Rosa", (236, 120, 170)),
    ("Violeta", (168, 140, 240)),
    ("Cielo", (110, 180, 240)),
    ("Menta", (100, 210, 170)),
)
DESCRIPTIONS = {
    "calendario": "El mes, con hoy marcado",
    "prevision": "Cinco días de tiempo (usa la ciudad de la barra)",
    "pomodoro": "25 minutos de concentración y 5 de descanso, con aviso",
    "portapapeles": "Lo último que copiaste; un clic lo copia otra vez. No se guarda en disco",
    "red": "Velocidad de bajada y subida en directo",
    "discos": "Espacio libre de cada disco",
    "escritorio": "Tus archivos del escritorio en una ventana fija (el botón de la pantalla de la barra la abre y cierra)",
    "reloj": "Hora y fecha en grande",
    "sistema": "Procesador, memoria y disco",
    "notas": "Una nota siempre a mano",
    "dock": "Tus apps y los programas abiertos",
}
PAGES = (("modulos", "Módulos"), ("apariencia", "Apariencia"), ("estilos", "Crear tu estilo"), ("sistema", "Sistema"))
SURFACE_NAMES = {GLASS: "Cristal", SOLID: "Sólido", BARE: "Sin panel"}
CARD_COLUMNS = 4


class ControlPanel(QWidget):
    def __init__(self, lienzo: "Lienzo") -> None:
        super().__init__(None, Qt.Window)
        self.lienzo = lienzo
        self.setWindowTitle("Lienzo · Panel de control")
        self.setObjectName("panel")
        self.resize(860, 600)
        self.setMinimumSize(760, 520)
        self._syncing = False
        self._look_key = None  # the palette the panel was last painted with
        self._labels: list[tuple[QLabel, str]] = []  # (label, role) for restyling
        self._switches: list[ToggleSwitch] = []

        self.nav = QButtonGroup(self)
        self.nav.setExclusive(True)
        self.stack = QStackedWidget()
        sidebar = QVBoxLayout()
        sidebar.setContentsMargins(18, 22, 18, 18)
        sidebar.setSpacing(4)
        brand = self._label("Lienzo", "brand")
        sidebar.addWidget(brand)
        sidebar.addSpacing(18)
        builders = {
            "modulos": self._build_modules, "apariencia": self._build_look,
            "estilos": self._build_editor, "sistema": self._build_system,
        }  # fmt: skip
        self.page_buttons: dict[str, QPushButton] = {}
        for index, (key, title) in enumerate(PAGES):
            button = QPushButton(title)
            button.setCheckable(True)
            button.setObjectName("nav")
            button.setCursor(Qt.PointingHandCursor)
            self.nav.addButton(button, index)
            sidebar.addWidget(button)
            self.page_buttons[key] = button
            self.stack.addWidget(self._scroll(builders[key]()))
        self.nav.idClicked.connect(self.stack.setCurrentIndex)
        self.page_buttons["modulos"].setChecked(True)
        sidebar.addStretch(1)
        self.status = self._label("", "dim")
        self.status.setWordWrap(True)
        sidebar.addWidget(self.status)

        side = QFrame()
        side.setObjectName("sidebar")
        side.setFixedWidth(200)
        side.setLayout(sidebar)
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(side)
        root.addWidget(self.stack, 1)
        self.sync()

    # ----------------------------------------------------------------- helpers
    def _label(self, text: str, role: str = "body") -> QLabel:
        label = QLabel(text)
        self._labels.append((label, role))
        return label

    def _switch(self, handler) -> ToggleSwitch:  # noqa: ANN001
        switch = ToggleSwitch()
        switch.toggled.connect(lambda checked: None if self._syncing else handler(checked))
        self._switches.append(switch)
        return switch

    def _row(self, title: str, detail: str, control: QWidget) -> QFrame:
        row = QFrame()
        row.setObjectName("row")
        layout = QHBoxLayout(row)
        layout.setContentsMargins(16, 12, 16, 12)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        texts.addWidget(self._label(title, "strong"))
        if detail:
            texts.addWidget(self._label(detail, "dim"))
        layout.addLayout(texts, 1)
        layout.addWidget(control, 0, Qt.AlignVCenter)
        return row

    def _page(self, title: str, intro: str) -> tuple[QWidget, QVBoxLayout]:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(32, 26, 32, 26)
        layout.setSpacing(10)
        layout.addWidget(self._label(title, "title"))
        if intro:
            text = self._label(intro, "dim")
            text.setWordWrap(True)
            layout.addWidget(text)
        layout.addSpacing(8)
        return page, layout

    def _section(self, layout: QVBoxLayout, title: str) -> None:
        layout.addSpacing(10)
        layout.addWidget(self._label(title.upper(), "section"))

    def _scroll(self, page: QWidget) -> QScrollArea:
        area = QScrollArea()
        area.setWidget(page)
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        return area

    def _button(self, text: str, handler, *, primary: bool = False) -> QPushButton:  # noqa: ANN001
        button = QPushButton(text)
        button.setObjectName("primary" if primary else "secondary")
        button.setCursor(Qt.PointingHandCursor)
        button.clicked.connect(handler)
        return button

    # ------------------------------------------------------------------ pages
    def _build_modules(self) -> QWidget:
        app = self.lienzo
        page, layout = self._page("Módulos", "Elige qué hay en tu escritorio. Los cambios se aplican al momento.")
        self.module_switches: dict[str, ToggleSwitch] = {}
        from ..core.layouts import NAMES

        for kind in KINDS:
            switch = self._switch(lambda checked, k=kind: app.set_widget_visible(k, checked))
            self.module_switches[kind] = switch
            layout.addWidget(self._row(NAMES[kind], DESCRIPTIONS.get(kind, ""), switch))

        self._section(layout, "Catálogo de widgets")
        from ..core.layouts import CATALOG

        for kind in CATALOG:
            switch = self._switch(lambda checked, k=kind: app.set_widget_visible(k, checked))
            self.module_switches[kind] = switch
            layout.addWidget(self._row(NAMES[kind], DESCRIPTIONS.get(kind, ""), switch))

        self._section(layout, "Portales de carpetas")
        intro = self._label("Una carpeta en el escritorio que se despliega al hacer clic. También se crean desde el escritorio en mini, con clic derecho en una carpeta.", "dim")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.portal_rows = QVBoxLayout()
        self.portal_rows.setSpacing(8)
        layout.addLayout(self.portal_rows)
        self._portal_key: tuple | None = None
        self._portal_labels: list[QLabel] = []
        self.portal_buttons: dict[str, QPushButton] = {}
        add_row = QHBoxLayout()
        self.add_portal_button = self._button("Añadir portal…", app.choose_new_portal, primary=True)
        add_row.addWidget(self.add_portal_button)
        add_row.addStretch(1)
        layout.addLayout(add_row)

        self._section(layout, "Escritorio de Windows")
        self.taskbar_switch = self._switch(app.set_replace_taskbar)
        self.icons_switch = self._switch(app.set_hide_icons)
        layout.addWidget(self._row("Sustituir la barra de Windows", "La barra de Lienzo ocupa su sitio mientras está abierto", self.taskbar_switch))
        layout.addWidget(self._row(
            "Ocultar los iconos de Windows",
            "Apágalo para tener los iconos de siempre sobre el fondo. Vuelven solos al salir de Lienzo.",
            self.icons_switch,
        ))  # fmt: skip

        self._section(layout, "Barra")
        self.tray_switch = self._switch(app.set_tray_icons)
        layout.addWidget(self._row(
            "Iconos de la bandeja en la barra",
            "Discord, Steam, NVIDIA… junto al reloj, como en Windows. Si algo falla, apágalo aquí.",
            self.tray_switch,
        ))  # fmt: skip
        self.weather_switch = self._switch(app.set_weather_enabled)
        layout.addWidget(self._row("El tiempo en la barra", "De Open-Meteo, cada 20 minutos", self.weather_switch))
        self.city_edit = QLineEdit()
        self.city_edit.setObjectName("field")
        self.city_edit.setPlaceholderText("Automática, según tu conexión")
        self.city_edit.setFixedWidth(240)
        self.city_edit.setMaxLength(80)
        self.city_edit.editingFinished.connect(lambda: None if self._syncing else app.set_weather_city(self.city_edit.text()))
        self.weather_status = self._label("", "dim")
        city_row = self._row("Ciudad para el tiempo", "", self.city_edit)
        city_row.layout().itemAt(0).layout().addWidget(self.weather_status)
        layout.addWidget(city_row)

        self._section(layout, "Colocación")
        buttons = QHBoxLayout()
        self.edit_button = self._button("Mover widgets", lambda: app.set_edit_mode(not app.edit_mode), primary=True)
        buttons.addWidget(self.edit_button)
        buttons.addWidget(self._button("Recolocar todo", app.reset_layout))
        buttons.addStretch(1)
        layout.addLayout(buttons)
        layout.addStretch(1)
        return page

    def _build_look(self) -> QWidget:
        app = self.lienzo
        page, layout = self._page("Apariencia", "Tus colores salen del fondo de pantalla. Cambia el estilo sin perderlos.")

        self._section(layout, "Estilo")
        self.cards_grid = QGridLayout()
        self.cards_grid.setHorizontalSpacing(12)
        self.cards_grid.setVerticalSpacing(10)
        self.cards_grid.setColumnStretch(CARD_COLUMNS, 1)
        self.style_group = QButtonGroup(self)
        self.style_group.setExclusive(True)
        self.style_cards: dict[str, StyleCard] = {}
        self._cards_key: tuple | None = None
        layout.addLayout(self.cards_grid)

        self._section(layout, "Color de acento")
        self.wallpaper_switch = self._switch(app.use_wallpaper_colors)
        layout.addWidget(self._row("Tomar el color del fondo", "Se actualiza cuando cambias de fondo", self.wallpaper_switch))
        dots = QHBoxLayout()
        dots.setSpacing(4)
        self.wallpaper_dot = ColorDot((242, 197, 110), tooltip="El color de tu fondo")
        self.wallpaper_dot.clicked.connect(lambda: app.use_wallpaper_colors(True))
        dots.addWidget(self.wallpaper_dot)
        separator = QFrame()
        separator.setObjectName("vline")
        separator.setFixedSize(1, 24)
        dots.addSpacing(6)
        dots.addWidget(separator)
        dots.addSpacing(6)
        self.preset_dots: list[ColorDot] = []
        for name, color in PRESET_ACCENTS:
            dot = ColorDot(color, tooltip=name)
            dot.clicked.connect(lambda _=False, c=color: app.set_accent(c))
            self.preset_dots.append(dot)
            dots.addWidget(dot)
        dots.addSpacing(8)
        dots.addWidget(self._button("Otro…", app.choose_accent))
        dots.addStretch(1)
        layout.addLayout(dots)

        self._section(layout, "Cristal")
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(10)
        self.opacity_slider = QSlider(Qt.Horizontal)
        self.opacity_slider.setRange(round(MIN_OPACITY * 100), round(MAX_OPACITY * 100))
        self.opacity_slider.valueChanged.connect(lambda value: None if self._syncing else app.set_opacity(value / 100))
        self.opacity_value = self._label("", "dim")
        self.radius_slider = QSlider(Qt.Horizontal)
        self.radius_slider.setRange(0, MAX_RADIUS)
        self.radius_slider.valueChanged.connect(lambda value: None if self._syncing else app.set_radius(value))
        self.radius_value = self._label("", "dim")
        self.opacity_reset = self._button("Automática", lambda: app.set_opacity(None))
        self.radius_reset = self._button("La del estilo", lambda: app.set_radius(None))
        grid.addWidget(self._label("Opacidad", "strong"), 0, 0)
        grid.addWidget(self.opacity_slider, 0, 1)
        grid.addWidget(self.opacity_value, 0, 2)
        grid.addWidget(self.opacity_reset, 0, 3)
        grid.addWidget(self._label("Redondeo", "strong"), 1, 0)
        grid.addWidget(self.radius_slider, 1, 1)
        grid.addWidget(self.radius_value, 1, 2)
        grid.addWidget(self.radius_reset, 1, 3)
        grid.setColumnStretch(1, 1)
        grid.setColumnMinimumWidth(2, 120)
        layout.addLayout(grid)
        self.opacity_note = self._label("", "dim")
        self.opacity_note.setWordWrap(True)
        layout.addWidget(self.opacity_note)
        self.blur_switch = self._switch(lambda checked: app.set_backdrop(BACKDROP_BLUR if checked else BACKDROP_TINT))
        layout.addWidget(self._row("Desenfocar lo que hay detrás", "Solo en los estilos de cristal", self.blur_switch))

        self._section(layout, "Estilo de cada widget")
        note = self._label("Cada widget puede llevar un estilo distinto. También en modo edición, con clic derecho sobre él.", "dim")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.widget_style_rows = QVBoxLayout()
        self.widget_style_rows.setSpacing(8)
        layout.addLayout(self.widget_style_rows)
        self.widget_style_boxes: dict[str, QComboBox] = {}
        self._widget_styles_key: tuple | None = None
        self._widget_style_labels: list[QLabel] = []
        layout.addStretch(1)
        return page

    def _build_editor(self) -> QWidget:
        app = self.lienzo
        page, layout = self._page(
            "Crear tu estilo",
            "Parte de un estilo y cámbialo a tu gusto: los widgets que lo usan cambian al momento. "
            "Puedes exportarlo a un archivo para compartirlo e importar los de otros.",
        )
        top = QHBoxLayout()
        self.editing_box = QComboBox()
        self.editing_box.setObjectName("field")
        self.editing_box.setMinimumWidth(220)
        self.editing_box.currentIndexChanged.connect(self._editing_changed)
        top.addWidget(self.editing_box)
        top.addWidget(self._button("Nuevo a partir del actual", self._new_style, primary=True))
        top.addWidget(self._button("Importar…", self._import_style))
        top.addStretch(1)
        layout.addLayout(top)
        self.editor_empty = self._label("Todavía no has creado ningún estilo. Empieza con «Nuevo a partir del actual».", "dim")
        self.editor_empty.setWordWrap(True)
        layout.addWidget(self.editor_empty)

        self.editor = QWidget()
        form = QHBoxLayout(self.editor)
        form.setContentsMargins(0, 8, 0, 0)
        form.setSpacing(24)
        self.editor_preview = StyleCard(CRISTAL, scale=1.7)
        self.editor_preview.setCheckable(False)
        self.editor_preview.setCursor(Qt.ArrowCursor)
        preview_column = QVBoxLayout()
        preview_column.addWidget(self.editor_preview)
        preview_column.addStretch(1)
        form.addLayout(preview_column)

        fields = QGridLayout()
        fields.setHorizontalSpacing(12)
        fields.setVerticalSpacing(10)
        fields.setColumnStretch(1, 1)
        row = 0

        def add(label: str, control: QWidget, extra: QWidget | None = None) -> None:
            nonlocal row
            fields.addWidget(self._label(label, "strong"), row, 0)
            fields.addWidget(control, row, 1)
            if extra is not None:
                fields.addWidget(extra, row, 2)
            row += 1

        self.name_edit = QLineEdit()
        self.name_edit.setObjectName("field")
        self.name_edit.setMaxLength(40)
        self.name_edit.editingFinished.connect(lambda: self._edit(name=self.name_edit.text().strip() or "Mi estilo"))
        add("Nombre", self.name_edit)
        self.surface_box = QComboBox()
        self.surface_box.setObjectName("field")
        for key, label in SURFACE_NAMES.items():
            self.surface_box.addItem(label, key)
        self.surface_box.currentIndexChanged.connect(lambda _i: self._edit(surface=self.surface_box.currentData()))
        add("Superficie", self.surface_box)
        self.font_box = QComboBox()
        self.font_box.setObjectName("field")
        self.font_box.addItems(list(DISPLAY_FONTS))
        self.font_box.currentIndexChanged.connect(lambda _i: self._edit(display_font=self.font_box.currentText()))
        add("Letra de los números", self.font_box)
        self.editor_sliders: dict[str, tuple[QSlider, QLabel, float]] = {}
        for key, label, low, high, factor in (
            ("panel_alpha", "Opacidad del panel", 0, 92, 100.0),
            ("radius", "Redondeo", 0, 40, 1.0),
            ("border_alpha", "Borde", 0, 80, 100.0),
            ("highlight_alpha", "Brillo de arriba", 0, 50, 100.0),
            ("dim_alpha", "Texto secundario", 45, 90, 100.0),
        ):
            slider = QSlider(Qt.Horizontal)
            slider.setRange(low, high)
            value = self._label("", "dim")
            value.setMinimumWidth(56)
            slider.valueChanged.connect(lambda v, k=key, f=factor: None if self._syncing else self._edit(**{k: v / f if f != 1.0 else int(v)}))
            self.editor_sliders[key] = (slider, value, factor)
            add(label, slider, value)
        self.light_switch = self._switch(lambda checked: self._edit(light=checked))
        add("Panel claro, texto oscuro", self.light_switch)
        self.tiles_switch = self._switch(lambda checked: self._edit(tiles=checked))
        add("Baldosas de colores", self.tiles_switch)
        self.bold_switch = self._switch(lambda checked: self._edit(display_bold=checked))
        add("Números en negrita", self.bold_switch)
        actions = QHBoxLayout()
        self.use_button = self._button("Usar este estilo", lambda: self.editing_id and app.set_style(self.editing_id), primary=True)
        actions.addWidget(self.use_button)
        actions.addWidget(self._button("Exportar…", self._export_style))
        actions.addWidget(self._button("Borrar", self._delete_style))
        actions.addStretch(1)
        fields.addLayout(actions, row, 0, 1, 3)
        form.addLayout(fields, 1)
        layout.addWidget(self.editor)
        layout.addStretch(1)
        self.editing_id: str | None = None
        return page

    # ------------------------------------------------------------- the editor
    def _edit(self, **changes) -> None:  # noqa: ANN003
        if self._syncing or not self.editing_id:
            return
        self.lienzo.update_style(self.editing_id, **changes)

    def _editing_changed(self, _index: int) -> None:
        if self._syncing:
            return
        self.editing_id = self.editing_box.currentData()
        self.sync()

    def _new_style(self) -> None:
        self.editing_id = self.lienzo.new_style()
        self.show_page("estilos")
        self.sync()
        self.name_edit.setFocus()
        self.name_edit.selectAll()

    def _import_style(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Importar un estilo", "", "Estilos de Lienzo (*.json)")
        if path:
            imported = self.lienzo.import_style(path)
            if imported:
                self.editing_id = imported
                self.sync()

    def _export_style(self) -> None:
        if not self.editing_id:
            return
        style = self.lienzo.style(self.editing_id)
        suggested = f"{style.name}.lienzo-estilo.json"
        path, _ = QFileDialog.getSaveFileName(self, "Exportar el estilo", suggested, "Estilos de Lienzo (*.json)")
        if path:
            self.lienzo.export_style(self.editing_id, path)

    def _delete_style(self) -> None:
        if not self.editing_id:
            return
        name = self.lienzo.style(self.editing_id).name
        answer = QMessageBox.question(self, "Borrar estilo", f"¿Borrar «{name}»? Los widgets que lo usan vuelven al estilo por defecto.")
        if answer == QMessageBox.Yes:
            self.lienzo.delete_style(self.editing_id)
            self.editing_id = None
            self.sync()

    def _sync_editor(self) -> None:
        custom = self.lienzo.config.custom_styles
        ids = [style.id for style in custom]
        if self.editing_id not in ids:
            self.editing_id = ids[0] if ids else None
        self.editing_box.clear()
        for style in custom:
            self.editing_box.addItem(style.name, style.id)
        self.editing_box.setVisible(bool(custom))
        self.editor_empty.setVisible(not custom)
        self.editor.setVisible(bool(custom))
        if not self.editing_id:
            return
        self.editing_box.setCurrentIndex(ids.index(self.editing_id))
        style = self.lienzo.style(self.editing_id)
        self.editor_preview.set_style(style)
        if not self.name_edit.hasFocus():
            self.name_edit.setText(style.name)
        self.surface_box.setCurrentIndex(list(SURFACE_NAMES).index(style.surface))
        self.font_box.setCurrentText(display_font_name(style))
        for key, (slider, value, factor) in self.editor_sliders.items():
            number = getattr(style, key)
            slider.setValue(round(number * factor))
            value.setText(f"{number} px" if key == "radius" else f"{round(number * 100)} %")
        self.editor_sliders["panel_alpha"][0].setEnabled(style.surface == GLASS)
        self.light_switch.setChecked(style.light)
        self.tiles_switch.setChecked(style.tiles)
        self.tiles_switch.setEnabled(style.surface == SOLID)
        self.bold_switch.setChecked(style.display_bold)
        in_use = self.lienzo.config.style == self.editing_id
        self.use_button.setEnabled(not in_use)
        self.use_button.setText("En uso" if in_use else "Usar este estilo")

    def _sync_cards(self) -> None:
        styles = self.lienzo.all_styles()
        key = tuple(style.id for style in styles)
        if key != self._cards_key:
            self._cards_key = key
            for card in self.style_cards.values():
                self.style_group.removeButton(card)
                self.cards_grid.removeWidget(card)
                card.deleteLater()
            self.style_cards = {}
            for index, style in enumerate(styles):
                card = StyleCard(style)
                card.clicked.connect(lambda _=False, s=style.id: self.lienzo.set_style(s))
                self.style_group.addButton(card)
                self.style_cards[style.id] = card
                self.cards_grid.addWidget(card, index // CARD_COLUMNS, index % CARD_COLUMNS)
            self._look_key = None  # the new cards need the panel's colours
        for style in styles:
            card = self.style_cards[style.id]
            if card.style_ != style:
                card.set_style(style)  # one of the user's styles was edited
            card.setChecked(self.lienzo.config.style == style.id)

    def _sync_widget_styles(self) -> None:
        app = self.lienzo
        widgets = [w for w in app.config.widgets if w.visible or w.kind == "portal"]
        styles = app.all_styles()
        key = (tuple(w.id for w in widgets), tuple((s.id, s.name) for s in styles))
        if key != self._widget_styles_key:
            self._widget_styles_key = key
            while self.widget_style_rows.count():
                item = self.widget_style_rows.takeAt(0)
                if item.widget() is not None:
                    item.widget().deleteLater()
            stale = {id(label) for label in self._widget_style_labels}
            self._labels = [(label, role) for label, role in self._labels if id(label) not in stale]
            before = len(self._labels)
            self.widget_style_boxes = {}
            from ..core.layouts import NAMES

            for cfg in widgets:
                box = QComboBox()
                box.setObjectName("field")
                box.setMinimumWidth(200)
                box.addItem("Como el resto", None)
                for style in styles:
                    box.addItem(style.name, style.id)
                box.currentIndexChanged.connect(lambda _i, b=box, i=cfg.id: None if self._syncing else app.set_widget_style(i, b.currentData()))
                self.widget_style_boxes[cfg.id] = box
                name = NAMES.get(cfg.kind, cfg.kind)
                if cfg.kind == "portal":
                    folder = str(cfg.options.get("folder", "")).replace("\\", "/").rstrip("/").split("/")[-1]
                    name = f"Portal: {folder}"
                self.widget_style_rows.addWidget(self._row(name, "", box))
            self._widget_style_labels = [label for label, _ in self._labels[before:]]
            self._look_key = None
        for widget_id, box in self.widget_style_boxes.items():
            cfg = app.config.widget(widget_id)
            own = app.widget_style(cfg) if cfg is not None else None
            index = box.findData(own) if own else 0
            box.setCurrentIndex(max(0, index))

    def _build_system(self) -> QWidget:
        app = self.lienzo
        page, layout = self._page("Sistema", "")
        self.autostart_switch = self._switch(app.set_autostart)
        layout.addWidget(self._row("Iniciar con Windows", "Lienzo arranca solo al encender el ordenador", self.autostart_switch))
        self.search_switch = self._switch(app.set_quick_search)
        layout.addWidget(self._row(
            "Búsqueda rápida con Alt + Espacio",
            "Programas, archivos del escritorio y cuentas, desde cualquier sitio",
            self.search_switch,
        ))  # fmt: skip
        self._section(layout, "Vista previa de carpetas")
        self.peek_switch = self._switch(app.set_peek)
        layout.addWidget(self._row(
            "Ver una carpeta sin abrirla",
            "En la ventana del escritorio, los portales, el Explorador y el escritorio de Windows",
            self.peek_switch,
        ))  # fmt: skip
        self.gesture_box = QComboBox()
        self.gesture_box.setObjectName("field")
        for gesture in GESTURES:
            self.gesture_box.addItem(GESTURE_NAMES[gesture], gesture)
        self.gesture_box.currentIndexChanged.connect(
            lambda _i: None if self._syncing else app.set_peek_gesture(self.gesture_box.currentData())
        )
        layout.addWidget(self._row("Gesto", "Sobre una carpeta. La rueda no abre pestañas nuevas del Explorador mientras está elegida", self.gesture_box))
        self._section(layout, "Herramientas")
        tools = QHBoxLayout()
        tools.addWidget(self._button("Volver a tomar los colores del fondo", lambda: app.recapture(force=True)))
        tools.addWidget(self._button("Abrir la carpeta de configuración", app.open_config_folder))
        tools.addStretch(1)
        layout.addLayout(tools)
        self._section(layout, "Acerca de")
        about = self._label(
            f"Lienzo {__version__} · github.com/msburghelea/Lienzo\n"
            "Al salir, la barra y los iconos de Windows vuelven como estaban.",
            "dim",
        )
        layout.addWidget(about)
        quit_row = QHBoxLayout()
        quit_row.addWidget(self._button("Salir de Lienzo", app.app.quit))
        quit_row.addStretch(1)
        layout.addLayout(quit_row)
        layout.addStretch(1)
        return page

    # ------------------------------------------------------------------- sync
    def sync(self) -> None:
        """Make every control show the real state."""
        app, config = self.lienzo, self.lienzo.config
        self._syncing = True
        try:
            for kind, switch in self.module_switches.items():
                cfg = config.widget(kind)
                switch.setChecked(bool(cfg and cfg.visible))
            windows = app.layer.api.available
            self.taskbar_switch.setChecked(config.replace_taskbar and windows)
            self.icons_switch.setChecked(config.hide_icons and windows)
            self.taskbar_switch.setEnabled(windows)
            self.icons_switch.setEnabled(windows)
            self.tray_switch.setChecked(config.tray_icons and windows)
            self.tray_switch.setEnabled(windows and config.replace_taskbar)
            self.weather_switch.setChecked(config.weather)
            if not self.city_edit.hasFocus():
                self.city_edit.setText(config.weather_city)
            self.city_edit.setEnabled(config.weather)
            self.weather_status.setText(self._weather_text())
            self.edit_button.setText("Terminar de mover" if app.edit_mode else "Mover widgets")
            self._sync_portals()

            self._sync_cards()
            self._sync_widget_styles()
            self._sync_editor()
            following = config.colors_mode == COLORS_FROM_WALLPAPER
            self.wallpaper_switch.setChecked(following)
            wallpaper = app.wallpaper_palette.accent if app.wallpaper_palette else config.palette.accent
            self.wallpaper_dot.set_color(wallpaper)
            self.wallpaper_dot.setChecked(following)
            for dot in self.preset_dots:
                dot.setChecked(not following and dot.color == config.palette.accent)

            style = app.style(config.style)
            glass = style.surface == GLASS
            wish = config.opacity if config.opacity is not None else style.panel_alpha
            self.opacity_slider.setValue(round(wish * 100))
            for control in (self.opacity_slider, self.opacity_reset, self.blur_switch):
                control.setEnabled(glass)
            real = app.theme.panel_alpha
            if not glass:
                self.opacity_value.setText("—")
                self.opacity_note.setText("Este estilo no usa cristal: la opacidad no se aplica.")
            else:
                self.opacity_value.setText(f"{round(wish * 100)} %" + ("" if config.opacity is not None else " (auto)"))
                raised = real > wish + 0.005
                self.opacity_note.setText(
                    f"Con tu fondo, el texto necesita al menos un {round(real * 100)} %; Lienzo lo sube solo." if raised else ""
                )
            self.opacity_note.setVisible(bool(self.opacity_note.text()))
            radius = config.radius if config.radius is not None else style.radius
            self.radius_slider.setValue(radius)
            self.radius_value.setText(f"{radius} px" + ("" if config.radius is not None else " (estilo)"))
            self.blur_switch.setChecked(config.backdrop == BACKDROP_BLUR)
            self.autostart_switch.setChecked(autostart.is_enabled())
            self.search_switch.setChecked(config.quick_search)
            self.peek_switch.setChecked(config.peek)
            self.gesture_box.setCurrentIndex(max(0, self.gesture_box.findData(config.peek_gesture)))
            self.gesture_box.setEnabled(config.peek)
            self.autostart_switch.setEnabled(sys.platform == "win32")
            self.status.setText(self._status_text())
        finally:
            self._syncing = False
        self.restyle()

    def _sync_portals(self) -> None:
        """One row per portal; rebuilt only when the portals change."""
        portals = self.lienzo.portals()
        key = tuple((w.id, w.options.get("folder", "")) for w in portals)
        if key == self._portal_key:
            return
        self._portal_key = key
        while self.portal_rows.count():
            item = self.portal_rows.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        stale = {id(label) for label in self._portal_labels}
        self._labels = [(label, role) for label, role in self._labels if id(label) not in stale]
        before = len(self._labels)
        self.portal_buttons = {}
        if not portals:
            empty = self._label("Todavía no hay portales.", "dim")
            self.portal_rows.addWidget(empty)
        for cfg in portals:
            folder = cfg.options.get("folder", "")
            remove = self._button("Quitar", lambda _=False, i=cfg.id: self.lienzo.remove_portal(i))
            self.portal_buttons[cfg.id] = remove
            name = folder.replace("\\", "/").rstrip("/").split("/")[-1] or folder or "Sin carpeta"
            self.portal_rows.addWidget(self._row(name, folder, remove))
        self._portal_labels = [label for label, _ in self._labels[before:]]
        self._look_key = None  # the new labels need their fonts and colours

    def _weather_text(self) -> str:
        service = self.lienzo.weather
        if not self.lienzo.config.weather:
            return "Apagado"
        if service.weather is not None:
            place = service.weather.place or "tu zona"
            return f"Ahora en {place}: {service.weather.degrees}, {service.weather.text.lower()}"
        if service.problem:
            return service.problem
        return "Buscando…"

    def _status_text(self) -> str:
        visible = sum(1 for w in self.lienzo.config.widgets if w.visible)
        return f"{visible} módulos en el escritorio\nEstilo: {self.lienzo.style(self.lienzo.config.style).name}"

    # ------------------------------------------------------------------ look
    def restyle(self) -> None:
        """The panel always uses dark glass with the current accent, whatever the widgets' style."""
        if self._look_key == self.lienzo.config.palette:
            return  # nothing to repaint: sliders call sync() many times per second
        self._look_key = self.lienzo.config.palette
        theme = resolve(CRISTAL, self.lienzo.config.palette)
        text, accent = theme.text, theme.accent
        base = mix(theme.panel, (255, 255, 255), 0.04)
        side = mix(theme.panel, (0, 0, 0), 0.25)
        raised = mix(theme.panel, (255, 255, 255), 0.08)
        on_accent = theme.on_accent
        track = mix(base, (255, 255, 255), 0.22)
        for switch in self._switches:
            switch.set_colors(accent, track)
        for card in (*self.style_cards.values(), self.editor_preview):
            card.set_palette(self.lienzo.config.palette, accent, text)
        for dot in (self.wallpaper_dot, *self.preset_dots):
            dot.ring = text
            dot.update()
        families = theme.style.ui_fonts
        sizes = {"brand": (22, 700), "title": (26, 600), "section": (11, 600), "strong": (14, 500), "body": (14, 400), "dim": (13, 400)}
        for label, role in self._labels:
            size, weight = sizes[role]
            family = theme.style.display_fonts if role in ("brand", "title") else families
            label.setFont(fonts.make(family, size, QFont.Weight(weight), spacing=1.4 if role == "section" else 0.0))
            alpha = {"dim": 0.66, "section": 0.55}.get(role, 1.0)
            names = ", ".join(f'"{name}"' for name in family)
            # The size also goes in the style sheet: a style sheet on a parent can otherwise reset it.
            label.setStyleSheet(
                f"color: {css(accent if role == 'brand' else text, alpha)}; background: transparent;"
                f" font-family: {names}; font-size: {size}px; font-weight: {weight};"
            )
        self.setFont(fonts.make(families, 13))
        self.setStyleSheet(
            f"""
            QWidget#panel, QScrollArea, QScrollArea > QWidget > QWidget {{ background: {css(base)}; }}
            QFrame#sidebar {{ background: {css(side)}; border-right: 1px solid {css(text, 0.08)}; }}
            QFrame#row {{ background: {css(raised)}; border-radius: 12px; }}
            QFrame#vline {{ background: {css(text, 0.2)}; }}
            QPushButton {{ font-size: 13px; }}
            QPushButton#nav {{ text-align: left; padding: 9px 12px; border: none; border-radius: 9px; color: {css(text, 0.78)}; background: transparent; font-size: 14px; }}
            QPushButton#nav:hover {{ background: {css(text, 0.07)}; }}
            QPushButton#nav:checked {{ background: {css(text, 0.12)}; color: {css(text)}; font-weight: 600; }}
            QPushButton#primary {{ background: {css(accent)}; color: {css(on_accent)}; border: none; border-radius: 9px; padding: 8px 16px; font-weight: 600; }}
            QPushButton#primary:hover {{ background: {css(mix(accent, (255, 255, 255), 0.12))}; }}
            QPushButton#secondary {{ background: {css(text, 0.09)}; color: {css(text)}; border: none; border-radius: 9px; padding: 8px 14px; }}
            QPushButton#secondary:hover {{ background: {css(text, 0.16)}; }}
            QLineEdit#field {{ background: {css(text, 0.08)}; color: {css(text)}; border: 1px solid {css(text, 0.14)}; border-radius: 8px; padding: 6px 10px; font-size: 13px; selection-background-color: {css(accent)}; selection-color: {css(on_accent)}; }}
            QLineEdit#field:focus {{ border-color: {css(accent)}; }}
            QComboBox#field {{ background: {css(text, 0.08)}; color: {css(text)}; border: 1px solid {css(text, 0.14)}; border-radius: 8px; padding: 5px 10px; font-size: 13px; }}
            QComboBox#field:focus {{ border-color: {css(accent)}; }}
            QComboBox#field::drop-down {{ border: none; width: 22px; }}
            QComboBox#field QAbstractItemView {{ background: {css(raised)}; color: {css(text)}; selection-background-color: {css(accent)}; selection-color: {css(on_accent)}; border: 1px solid {css(text, 0.14)}; outline: 0; }}
            QLineEdit#field:disabled {{ color: {css(text, 0.4)}; }}
            QPushButton:disabled {{ color: {css(text, 0.35)}; background: {css(text, 0.04)}; }}
            QSlider::groove:horizontal {{ height: 4px; background: {css(text, 0.16)}; border-radius: 2px; }}
            QSlider::sub-page:horizontal {{ background: {css(accent)}; border-radius: 2px; }}
            QSlider::handle:horizontal {{ background: {css(text)}; width: 16px; height: 16px; margin: -6px 0; border-radius: 8px; }}
            QSlider::sub-page:horizontal:disabled {{ background: {css(text, 0.2)}; }}
            QScrollBar:vertical {{ background: transparent; width: 8px; margin: 4px 2px; }}
            QScrollBar::handle:vertical {{ background: {css(text, 0.2)}; border-radius: 3px; min-height: 30px; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
            """
        )

    def show_page(self, key: str) -> None:
        index = [k for k, _ in PAGES].index(key)
        self.page_buttons[key].setChecked(True)
        self.stack.setCurrentIndex(index)

