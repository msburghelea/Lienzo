"""The control panel: everything Lienzo lets you change, in one window.

It never stores anything itself: every control calls the app (``Lienzo``),
and ``sync()`` paints the controls from the app's configuration. The app
calls ``sync()`` after any change, wherever it came from (the panel, the tray
menu, a widget's ×), so the two can never disagree.
"""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QBoxLayout,
    QButtonGroup,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSlider,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..core import autostart
from ..core.color import RGB, luminance, mix
from ..core.config import BACKDROP_BLUR, BACKDROP_TINT, COLORS_FROM_WALLPAPER
from ..core.layouts import KINDS
from ..core.navigation import CORNERS, NAV_STYLES
from ..core.peek import GESTURE_NAMES, GESTURES
from ..core.style import (
    BARE,
    BORDER_ACCENT,
    BORDER_LIGHT,
    BORDER_TEXT,
    CRISTAL,
    DISPLAY_FONTS,
    DOTS,
    GLASS,
    GRAIN,
    GRID,
    HARD_SHADOW,
    MAX_OPACITY,
    MAX_RADIUS,
    MIN_OPACITY,
    NO_SHADOW,
    NO_TEXTURE,
    PAPER,
    SCANLINES,
    SOFT_SHADOW,
    SOLID,
    TEXT_ACCENT,
    TEXT_AUTO,
    ICON_MODE_NAMES,
    UI_FONTS,
    display_font_name,
    ui_font_name,
)
from . import fonts
from .controls import ColorDot, StyleCard, TemplateCard, ToggleSwitch, WrapRow
from .hotkeys import HOTKEYS, hotkey_name
from .painting import css

if TYPE_CHECKING:
    from ..app import Lienzo

PRESET_ACCENTS: tuple[tuple[str, RGB], ...] = (
    # Colours from nature, not from a neon sign
    ("Arena", (214, 184, 138)),
    ("Terracota", (204, 132, 102)),
    ("Salvia", (160, 180, 140)),
    ("Musgo", (150, 162, 108)),
    ("Pizarra", (140, 160, 182)),
    ("Piedra", (186, 178, 166)),
)
DESCRIPTIONS = {
    "calendario": "El mes, con hoy marcado",
    "prevision": "Cinco días de tiempo (usa la ciudad de la barra)",
    "pomodoro": "25 minutos de concentración y 5 de descanso, con aviso",
    "portapapeles": "Lo último que copiaste; un clic lo copia otra vez. No se guarda en disco",
    "red": "Velocidad de bajada y subida en directo",
    "discos": "Espacio libre de cada disco",
    "papelera": "Suelta archivos para borrarlos; ábrela o vacíala con dos clics",
    "musica": "Lo que suena en Spotify o YouTube, con anterior, pausa, siguiente y volumen",
    "analogico": "Un reloj de agujas, con segundero del color de acento",
    "mundial": "La hora en hasta cuatro ciudades (clic derecho para elegirlas)",
    "cuenta": "Los días que faltan para una fecha: vacaciones, un examen, un cumpleaños",
    "frase": "Un refrán distinto cada día",
    "habitos": "Marca cada día lo que quieres convertir en costumbre y mira tu racha",
    "agua": "Cuenta vasos hasta ocho y te lo recuerda cada hora",
    "energia": "Bloquear, suspender, reiniciar o apagar (los tres últimos, con dos clics)",
    "fotos": "Las fotos de una carpeta, una cada 30 segundos",
    "lanzador": "Tus apps y carpetas favoritas en una cuadrícula: arrástralas encima",
    "escritorio": "Tus archivos del escritorio en una ventana fija (el botón de la pantalla de la barra la abre y cierra)",
    "reloj": "Hora y fecha en grande",
    "sistema": "Procesador, memoria y disco",
    "notas": "Una nota siempre a mano",
    "dock": "Tus apps y los programas abiertos",
}
PAGES = (("plantillas", "Plantillas"), ("modulos", "Módulos"), ("apariencia", "Apariencia"), ("estilos", "Crear tu estilo"),
         ("sistema", "Sistema"), ("diagnostico", "Diagnóstico"))  # fmt: skip
SURFACE_NAMES = {GLASS: "Cristal", SOLID: "Sólido", BARE: "Sin panel"}
CARD_COLUMNS = 4


class ControlPanel(QWidget):
    window_state_changed = Signal()  # shown, hidden, minimised or focused: the bar lists it like any program

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.window_state_changed.emit()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self.window_state_changed.emit()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() in (QEvent.ActivationChange, QEvent.WindowStateChange):
            self.window_state_changed.emit()

    def __init__(self, lienzo: "Lienzo") -> None:
        super().__init__(None, Qt.Window)
        self.lienzo = lienzo
        self.setWindowTitle("Lienzo · Panel de control")
        self.setObjectName("panel")
        self.setMinimumSize(520, 420)
        self._fit_to_screen()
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
            "plantillas": self._build_templates, "modulos": self._build_modules, "apariencia": self._build_look,
            "estilos": self._build_editor, "sistema": self._build_system, "diagnostico": self._build_diagnostics,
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
        self.nav.idClicked.connect(lambda index: self._sync_diagnostics() if PAGES[index][0] == "diagnostico" else None)
        self.page_buttons["plantillas"].setChecked(True)
        sidebar.addStretch(1)
        self.status = self._label("", "dim")
        self.status.setWordWrap(True)
        sidebar.addWidget(self.status)

        side = QFrame()
        side.setObjectName("sidebar")
        side.setFixedWidth(200)
        self.side = side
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
        label.setProperty("role", role)  # the panel's style sheet paints it by role
        self._labels.append((label, role))
        return label

    def _switch(self, handler) -> ToggleSwitch:  # noqa: ANN001
        switch = ToggleSwitch()
        switch.toggled.connect(lambda checked: None if self._syncing else handler(checked))
        self._switches.append(switch)
        return switch

    def _hotkey_box(self, handler) -> QComboBox:  # noqa: ANN001
        box = QComboBox()
        box.setObjectName("field")
        for key, (label, _mods, _vk) in HOTKEYS.items():
            box.addItem(label, key)
        box.currentIndexChanged.connect(lambda _i: None if self._syncing else handler(box.currentData()))
        return box

    def _hotkey_note(self, name: str, wanted: str, enabled: bool) -> str:
        app = self.lienzo
        if not enabled or wanted == "ninguno":
            return ""
        if app.hotkey_failed(name):
            return "Otro programa ya usa este atajo y no quedaba otro libre: elige otro."
        active = app.hotkey_in_use(name, wanted)
        if active != wanted:
            return f"Ese lo usa otro programa: ahora funciona con {hotkey_name(active)}."
        return ""

    def _row(self, title: str, detail: str, control: QWidget) -> QFrame:
        row = QFrame()
        row.setObjectName("row")
        layout = QHBoxLayout(row)
        layout.setContentsMargins(16, 12, 16, 12)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        heading = self._label(title, "strong")
        heading.setWordWrap(True)
        texts.addWidget(heading)
        if detail:
            text = self._label(detail, "dim")
            text.setWordWrap(True)  # long explanations wrap instead of pushing the switch out of sight
            texts.addWidget(text)
        layout.addLayout(texts, 1)
        layout.addSpacing(12)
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
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)  # pages reflow instead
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
    def _build_templates(self) -> QWidget:
        app = self.lienzo
        page, layout = self._page(
            "Plantillas",
            "Un escritorio completo en un clic: estilo, widgets y su sitio, y la forma del menú. "
            "Puedes deshacerlo, y guardar tu escritorio como plantilla para volver a él.",
        )
        self.undo_button = self._button("Deshacer la última plantilla", app.undo_template)
        layout.addWidget(WrapRow(self.undo_button))
        self._section(layout, "Plantillas de Lienzo")
        self.template_grid = QGridLayout()
        self.template_grid.setHorizontalSpacing(14)
        self.template_grid.setVerticalSpacing(14)
        layout.addLayout(self.template_grid)
        self.template_cards: dict[str, TemplateCard] = {}
        self._section(layout, "Tus plantillas")
        note = self._label("Guarda el escritorio tal como está ahora (widgets, sitios, estilo y menú) para volver a él cuando quieras.", "dim")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.own_template_rows = QVBoxLayout()
        self.own_template_rows.setSpacing(8)
        layout.addLayout(self.own_template_rows)
        self._own_templates_key: tuple | None = None
        self._own_template_labels: list[QLabel] = []
        layout.addWidget(WrapRow(self._button("Guardar el escritorio actual…", self._save_template, primary=True)))
        layout.addStretch(1)
        return page

    def _save_template(self) -> None:
        from PySide6.QtWidgets import QInputDialog

        name, ok = QInputDialog.getText(self, "Guardar como plantilla", "Nombre de la plantilla", text="Mi escritorio")
        if ok:
            self.lienzo.save_template(name)
            self.sync()

    def _sync_templates(self) -> None:
        app = self.lienzo
        builtin = [t for t in app.templates() if not t.id.startswith("mia-")]
        own = [t for t in app.templates() if t.id.startswith("mia-")]
        cards = [*builtin, *own]
        key = tuple((t.id, t.name, t.style) for t in cards)
        if key != getattr(self, "_template_cards_key", None):
            self._template_cards_key = key
            for card in self.template_cards.values():
                self.template_grid.removeWidget(card)
                card.deleteLater()
            self.template_cards = {}
            for template in cards:
                card = TemplateCard(template, app.style(template.style if app.config.style_exists(template.style) else app.config.style))
                card.clicked.connect(lambda _=False, t=template.id: (app.apply_template(t), self.sync()))
                self.template_cards[template.id] = card
            self._place_template_cards()
            self._look_key = None
        own_key = tuple((t.id, t.name) for t in own)
        if own_key != self._own_templates_key:
            self._own_templates_key = own_key
            while self.own_template_rows.count():
                item = self.own_template_rows.takeAt(0)
                if item.widget() is not None:
                    item.widget().deleteLater()
            stale = {id(label) for label in self._own_template_labels}
            self._labels = [(label, role) for label, role in self._labels if id(label) not in stale]
            before = len(self._labels)
            for template in own:
                buttons = WrapRow(self._button("Aplicar", lambda _=False, t=template.id: (app.apply_template(t), self.sync()), primary=True),
                                  self._button("Borrar", lambda _=False, t=template.id: app.delete_template(t)))  # fmt: skip
                self.own_template_rows.addWidget(self._row(template.name, template.description, buttons))
            if not own:
                empty = self._label("Todavía no has guardado ninguna.", "dim")
                self.own_template_rows.addWidget(empty)
            self._own_template_labels = [label for label, _ in self._labels[before:]]
            self._look_key = None
        self.undo_button.setEnabled(app.can_undo_template())

    def _place_template_cards(self) -> None:
        content = self.width() - (self.side.width() if hasattr(self, "side") else 200) - 80
        columns = max(1, min(4, (content + 14) // (TemplateCard.WIDTH + 14)))
        for index, card in enumerate(self.template_cards.values()):
            self.template_grid.removeWidget(card)
            self.template_grid.addWidget(card, index // columns, index % columns)
        for column in range(6):
            self.template_grid.setColumnStretch(column, 1 if column == columns else 0)
        self._template_columns = columns

    def _build_diagnostics(self) -> QWidget:
        app = self.lienzo
        page, layout = self._page(
            "Diagnóstico",
            "Comprueba que cada pieza de Lienzo funciona en este equipo. Si algo falla, copia el informe y compártelo.",
        )
        self.diagnostic_rows = QVBoxLayout()
        self.diagnostic_rows.setSpacing(8)
        layout.addLayout(self.diagnostic_rows)
        self._diagnostic_labels: list[QLabel] = []
        layout.addWidget(WrapRow(
            self._button("Volver a comprobar", self._sync_diagnostics, primary=True),
            self._button("Copiar el informe", self._copy_report),
            self._button("Abrir el registro", app.open_log),
            self._button("Abrir la carpeta de configuración", app.open_config_folder),
        ))  # fmt: skip
        layout.addStretch(1)
        return page

    def _sync_diagnostics(self) -> None:
        while self.diagnostic_rows.count():
            item = self.diagnostic_rows.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        stale = {id(label) for label in self._diagnostic_labels}
        self._labels = [(label, role) for label, role in self._labels if id(label) not in stale]
        before = len(self._labels)
        for name, ok, detail in self.lienzo.diagnostics():
            mark = QLabel("✓" if ok else ("✗" if ok is False else "–"))  # not a themed label: it keeps its colour
            mark.setToolTip("Funciona" if ok else ("Falla" if ok is False else "No se usa en este equipo"))
            mark.setStyleSheet(f"color: {'#5fd38d' if ok else ('#ff7a6b' if ok is False else '#9a9a9a')}; font-size: 18px; font-weight: 700;")
            self.diagnostic_rows.addWidget(self._row(name, detail, mark))
        self._diagnostic_labels = [label for label, _ in self._labels[before:]]
        self._look_key = None
        self.restyle()

    def _copy_report(self) -> None:
        from PySide6.QtGui import QGuiApplication

        QGuiApplication.clipboard().setText(self.lienzo.diagnostics_report())
        self.lienzo.notify("Informe copiado")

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
        self.city_edit.setMinimumWidth(150)
        self.city_edit.setMaximumWidth(240)
        self.city_edit.setMaxLength(80)
        self.city_edit.editingFinished.connect(lambda: None if self._syncing else app.set_weather_city(self.city_edit.text()))
        self.weather_status = self._label("", "dim")
        self.weather_status.setWordWrap(True)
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
        dots.setContentsMargins(0, 0, 0, 0)
        dots_holder = QWidget()
        dots_holder.setLayout(dots)
        layout.addWidget(WrapRow(dots_holder, self._button("Otro…", app.choose_accent)))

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
        self.opacity_reset = self._button("Opacidad automática", lambda: app.set_opacity(None))
        self.radius_reset = self._button("Redondeo del estilo", lambda: app.set_radius(None))
        grid.addWidget(self._label("Opacidad", "strong"), 0, 0)
        grid.addWidget(self.opacity_slider, 0, 1)
        grid.addWidget(self.opacity_value, 0, 2)

        grid.addWidget(self._label("Redondeo", "strong"), 1, 0)
        grid.addWidget(self.radius_slider, 1, 1)
        grid.addWidget(self.radius_value, 1, 2)

        grid.setColumnStretch(1, 1)
        grid.setColumnMinimumWidth(2, 90)
        layout.addLayout(grid)
        layout.addWidget(WrapRow(self.opacity_reset, self.radius_reset))
        self.opacity_note = self._label("", "dim")
        self.opacity_note.setWordWrap(True)
        layout.addWidget(self.opacity_note)
        self.blur_switch = self._switch(lambda checked: app.set_backdrop(BACKDROP_BLUR if checked else BACKDROP_TINT))
        layout.addWidget(self._row("Desenfocar lo que hay detrás", "Solo en los estilos de cristal", self.blur_switch))
        self.icon_box = QComboBox()
        self.icon_box.setObjectName("field")
        self.icon_box.addItem("Como diga cada estilo", "estilo")
        for key, name in ICON_MODE_NAMES.items():
            self.icon_box.addItem(name, key)
        self.icon_box.currentIndexChanged.connect(lambda _i: None if self._syncing else app.set_icon_mode(self.icon_box.currentData()))
        layout.addWidget(self._row("Iconos", "Que los iconos de apps, carpetas y archivos combinen con el estilo", self.icon_box))
        self.dim_switch = self._switch(app.set_dim_with_apps)
        layout.addWidget(self._row("Atenuar los widgets mientras usas una app", "Como en macOS: se apagan un poco y vuelven al volver al escritorio", self.dim_switch))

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
        self.editing_box = QComboBox()
        self.editing_box.setObjectName("field")
        self.editing_box.setMinimumWidth(160)
        self.editing_box.currentIndexChanged.connect(self._editing_changed)
        top = WrapRow(self.editing_box, self._button("Nuevo a partir del actual", self._new_style, primary=True), self._button("Importar…", self._import_style))
        layout.addWidget(top)
        self.editor_empty = self._label("Todavía no has creado ningún estilo. Empieza con «Nuevo a partir del actual».", "dim")
        self.editor_empty.setWordWrap(True)
        layout.addWidget(self.editor_empty)

        self.editor = QWidget()
        form = QBoxLayout(QBoxLayout.LeftToRight, self.editor)
        self.editor_form = form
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
            text = self._label(label, "strong")
            text.setWordWrap(True)
            if isinstance(control, QComboBox):  # combos may shrink: the window can be narrow
                control.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
                control.setMinimumContentsLength(10)
            fields.addWidget(text, row, 0)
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
        self.ui_font_box = QComboBox()
        self.ui_font_box.setObjectName("field")
        self.ui_font_box.addItems(list(UI_FONTS))
        self.ui_font_box.currentIndexChanged.connect(lambda _i: self._edit(ui_font=self.ui_font_box.currentText()))
        add("Letra del texto", self.ui_font_box)
        self.choice_boxes: dict[str, QComboBox] = {}
        for key, label, options in (
            ("shadow", "Sombra", {NO_SHADOW: "Ninguna", SOFT_SHADOW: "Suave (macOS)", HARD_SHADOW: "Dura (brutalista)"}),
            ("texture", "Textura", {NO_TEXTURE: "Ninguna", GRAIN: "Grano", SCANLINES: "Líneas de monitor", DOTS: "Puntos", PAPER: "Papel", GRID: "Cuadrícula"}),
            ("border_tint", "Color del borde", {BORDER_LIGHT: "Luz", BORDER_ACCENT: "Acento", BORDER_TEXT: "Como el texto"}),
            ("text_mode", "Color del texto", {TEXT_AUTO: "Automático", TEXT_ACCENT: "Del acento (terminal)"}),
            ("icon_mode", "Iconos", dict(ICON_MODE_NAMES)),
        ):
            box = QComboBox()
            box.setObjectName("field")
            for value, text in options.items():
                box.addItem(text, value)
            box.currentIndexChanged.connect(lambda _i, b=box, k=key: self._edit(**{k: b.currentData()}))
            self.choice_boxes[key] = box
            add(label, box)
        color_row = QHBoxLayout()
        self.panel_color_button = self._button("Elegir…", self._choose_panel_color)
        self.panel_color_auto = self._button("Del fondo", lambda: self._edit(panel_color=""))
        color_row.addWidget(self.panel_color_button)
        color_row.addWidget(self.panel_color_auto)
        color_row.addStretch(1)
        color_holder = QWidget()
        color_holder.setLayout(color_row)
        color_row.setContentsMargins(0, 0, 0, 0)
        add("Color del panel", color_holder)
        self.editor_sliders: dict[str, tuple[QSlider, QLabel, float]] = {}
        for key, label, low, high, factor in (
            ("panel_alpha", "Opacidad del panel", 0, 92, 100.0),
            ("radius", "Redondeo", 0, 40, 1.0),
            ("border_alpha", "Borde", 0, 100, 100.0),
            ("border_width", "Grosor del borde", 0, 40, 10.0),
            ("highlight_alpha", "Brillo de arriba", 0, 50, 100.0),
            ("gloss", "Brillo de cristal (Aero)", 0, 60, 100.0),
            ("glow", "Resplandor (neón)", 0, 100, 100.0),
            ("gradient", "Degradado del acento", 0, 80, 100.0),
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
        self.bevel_switch = self._switch(lambda checked: self._edit(bevel=checked))
        add("Bordes en relieve (retro)", self.bevel_switch)
        self.use_button = self._button("Usar este estilo", lambda: self.editing_id and app.set_style(self.editing_id), primary=True)
        fields.addWidget(WrapRow(self.use_button, self._button("Exportar…", self._export_style), self._button("Borrar", self._delete_style)), row, 0, 1, 3)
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

    def _choose_panel_color(self) -> None:
        if not self.editing_id:
            return
        from PySide6.QtGui import QColor
        from PySide6.QtWidgets import QColorDialog

        current = self.lienzo.style(self.editing_id).panel_color or "#202020"
        color = QColorDialog.getColor(QColor(current), self, "Color del panel")
        if color.isValid():
            self._edit(panel_color=color.name())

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
        self.ui_font_box.setCurrentText(ui_font_name(style))
        for key, box in self.choice_boxes.items():
            box.setCurrentIndex(max(0, box.findData(getattr(style, key))))
        self.panel_color_button.setText(style.panel_color.upper() if style.panel_color else "Elegir…")
        self.panel_color_auto.setEnabled(bool(style.panel_color))
        self.bevel_switch.setChecked(style.bevel)
        for key, (slider, value, factor) in self.editor_sliders.items():
            number = getattr(style, key)
            slider.setValue(round(number * factor))
            if key == "radius":
                value.setText(f"{number} px")
            elif key == "border_width":
                value.setText(f"{number:g} px".replace(".", ","))
            else:
                value.setText(f"{round(number * 100)} %")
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
            self._place_cards()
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
                box.setMinimumWidth(150)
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
            "Búsqueda rápida",
            "Programas, archivos del escritorio y cuentas, desde cualquier sitio",
            self.search_switch,
        ))  # fmt: skip
        self.search_key_box = self._hotkey_box(app.set_search_hotkey)
        self.search_key_note = self._label("", "dim")
        self.search_key_note.setWordWrap(True)
        row = self._row("Atajo de la búsqueda", "", self.search_key_box)
        row.layout().itemAt(0).layout().addWidget(self.search_key_note)
        layout.addWidget(row)
        self._section(layout, "Menú de Lienzo")
        intro = self._label("Todo Lienzo a mano: tus apps, carpetas, widgets, estilos y el sistema. Elige su forma y cómo se abre.", "dim")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.wheel_switch = self._switch(app.set_wheel)
        layout.addWidget(self._row("Menú de Lienzo", "Con un atajo de teclado o llevando el ratón a una esquina", self.wheel_switch))
        self.nav_box = QComboBox()
        self.nav_box.setObjectName("field")
        for key, (name, _detail) in NAV_STYLES.items():
            self.nav_box.addItem(name, key)
        self.nav_box.currentIndexChanged.connect(lambda _i: None if self._syncing else app.set_nav_style(self.nav_box.currentData()))
        self.nav_note = self._label("", "dim")
        self.nav_note.setWordWrap(True)
        row = self._row("Forma", "", self.nav_box)
        row.layout().itemAt(0).layout().addWidget(self.nav_note)
        layout.addWidget(row)
        self.wheel_key_box = self._hotkey_box(app.set_wheel_hotkey)
        self.wheel_key_note = self._label("", "dim")
        self.wheel_key_note.setWordWrap(True)
        row = self._row("Atajo del menú", "", self.wheel_key_box)
        row.layout().itemAt(0).layout().addWidget(self.wheel_key_note)
        layout.addWidget(row)
        self.corner_box = QComboBox()
        self.corner_box.setObjectName("field")
        for key, name in CORNERS.items():
            self.corner_box.addItem(name, key)
        self.corner_box.currentIndexChanged.connect(lambda _i: None if self._syncing else app.set_hot_corner(self.corner_box.currentData()))
        layout.addWidget(self._row("Esquina activa", "Lleva el ratón a esa esquina de la pantalla y el menú se abre", self.corner_box))
        layout.addWidget(WrapRow(self._button("Probar el menú", lambda: app.toggle_menu(None), primary=True)))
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
        layout.addWidget(WrapRow(
            self._button("Volver a tomar los colores del fondo", lambda: app.recapture(force=True)),
            self._button("Abrir la carpeta de configuración", app.open_config_folder),
        ))  # fmt: skip
        self._section(layout, "Acerca de")
        about = self._label(
            f"Lienzo {__version__} · github.com/msburghelea/Lienzo\n"
            "Al salir, la barra y los iconos de Windows vuelven como estaban.",
            "dim",
        )
        about.setWordWrap(True)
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
            self._sync_templates()
            if self.stack.currentIndex() == [k for k, _ in PAGES].index("diagnostico"):
                self._sync_diagnostics()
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
            self.dim_switch.setChecked(config.dim_with_apps)
            self.icon_box.setCurrentIndex(max(0, self.icon_box.findData(config.icon_mode)))
            self.autostart_switch.setChecked(autostart.is_enabled())
            self.search_switch.setChecked(config.quick_search)
            self.search_key_box.setCurrentIndex(max(0, self.search_key_box.findData(config.search_hotkey)))
            self.search_key_box.setEnabled(config.quick_search)
            self.wheel_switch.setChecked(config.wheel)
            self.wheel_key_box.setCurrentIndex(max(0, self.wheel_key_box.findData(config.wheel_hotkey)))
            self.wheel_key_box.setEnabled(config.wheel)
            self.nav_box.setCurrentIndex(max(0, self.nav_box.findData(config.nav_style)))
            self.nav_note.setText(NAV_STYLES.get(config.nav_style, ("", ""))[1])
            self.corner_box.setCurrentIndex(max(0, self.corner_box.findData(config.hot_corner)))
            self.corner_box.setEnabled(config.wheel)
            self.wheel_key_note.setText(self._hotkey_note("rueda", config.wheel_hotkey, config.wheel))
            self.search_key_note.setText(self._hotkey_note("buscar", config.search_hotkey, config.quick_search))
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
        """The panel wears the desktop's style: its colours, light or dark, its fonts and its corners."""
        theme = self.lienzo.theme
        style = theme.style
        radius = theme.custom_radius if theme.custom_radius is not None else theme.radius
        key = (theme.panel, theme.text, theme.accent, style.ui_fonts, style.display_fonts, radius, self.lienzo.config.palette)
        if self._look_key == key:
            return  # nothing to repaint: sliders call sync() many times per second
        self._look_key = key
        text, accent, on_accent = theme.text, theme.accent, theme.on_accent
        light = luminance(theme.panel) > 0.4
        base = theme.panel  # opaque: a window you read in should not show the wallpaper through
        side = mix(base, text, 0.045)
        raised = mix(base, text, 0.06 if light else 0.07)
        track = mix(base, text, 0.22)
        corner = min(radius, 14)
        button = min(radius, 10)
        field = min(radius, 8)
        for switch in self._switches:
            switch.set_colors(accent, track)
        for card in (*self.style_cards.values(), self.editor_preview, *self.template_cards.values()):
            card.set_palette(self.lienzo.config.palette, accent, text)
        for dot in (self.wallpaper_dot, *self.preset_dots):
            dot.ring = text
            dot.update()
        families = style.ui_fonts
        self._paint_title_bar(base, light)
        # One style sheet for every label (by role) instead of one per label: ~100 labels made it slow.
        sizes = {"brand": (22, 700), "title": (26, 600), "section": (11, 600), "strong": (14, 500), "body": (14, 400), "dim": (13, 400)}
        label_rules = []
        for role, (size, weight) in sizes.items():
            family = style.display_fonts if role in ("brand", "title") else families
            names = ", ".join(f'"{name}"' for name in family)
            alpha = {"dim": 0.66, "section": 0.6}.get(role, 1.0)
            spacing = " letter-spacing: 1.4px;" if role == "section" else ""
            label_rules.append(
                f'QLabel[role="{role}"] {{ color: {css(accent if role == "brand" else text, alpha)}; background: transparent;'
                f" font-family: {names}; font-size: {size}px; font-weight: {weight};{spacing} }}"
            )
        labels = "\n".join(label_rules)
        self.setFont(fonts.make(families, 13))
        self.setStyleSheet(
            f"""
            {labels}
            QWidget#panel, QScrollArea, QScrollArea > QWidget > QWidget {{ background: {css(base)}; }}
            QFrame#sidebar {{ background: {css(side)}; border-right: 1px solid {css(text, 0.1)}; }}
            QFrame#row {{ background: {css(raised)}; border-radius: {corner}px; }}
            QFrame#vline {{ background: {css(text, 0.2)}; }}
            QPushButton {{ font-size: 13px; }}
            QPushButton#nav {{ text-align: left; padding: 9px 12px; border: none; border-radius: {button}px; color: {css(text, 0.78)}; background: transparent; font-size: 14px; }}
            QPushButton#nav:hover {{ background: {css(text, 0.07)}; }}
            QPushButton#nav:checked {{ background: {css(text, 0.12)}; color: {css(text)}; font-weight: 600; }}
            QPushButton#primary {{ background: {css(accent)}; color: {css(on_accent)}; border: none; border-radius: {button}px; padding: 8px 16px; font-weight: 600; }}
            QPushButton#primary:hover {{ background: {css(mix(accent, text, 0.12))}; }}
            QPushButton#secondary {{ background: {css(text, 0.09)}; color: {css(text)}; border: none; border-radius: {button}px; padding: 8px 14px; }}
            QPushButton#secondary:hover {{ background: {css(text, 0.16)}; }}
            QLineEdit#field {{ background: {css(text, 0.08)}; color: {css(text)}; border: 1px solid {css(text, 0.14)}; border-radius: {field}px; padding: 6px 10px; font-size: 13px; selection-background-color: {css(accent)}; selection-color: {css(on_accent)}; }}
            QLineEdit#field:focus {{ border-color: {css(accent)}; }}
            QComboBox#field {{ background: {css(text, 0.08)}; color: {css(text)}; border: 1px solid {css(text, 0.14)}; border-radius: {field}px; padding: 5px 10px; font-size: 13px; }}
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

    def _paint_title_bar(self, color: RGB, light: bool) -> None:
        """Windows 11: the title bar takes the panel's colour (and dark mode when the panel is dark)."""
        if sys.platform != "win32":
            return
        try:
            import ctypes

            hwnd = int(self.winId())
            dark = ctypes.c_int(0 if light else 1)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark), ctypes.sizeof(dark))  # immersive dark mode
            red, green, blue = color
            caption = ctypes.c_uint(red | green << 8 | blue << 16)  # COLORREF is 0x00BBGGRR
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(caption), ctypes.sizeof(caption))
            text = ctypes.c_uint(0x1A1A1A if light else 0xF0F0F0)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(text), ctypes.sizeof(text))
        except (AttributeError, OSError):
            pass  # Windows 10: the bar keeps the system colour

    # ------------------------------------------------------------ responsive
    def _fit_to_screen(self) -> None:
        """Open at a size that fits the screen it is on (laptops included)."""
        screen = self.screen() or QGuiApplication.primaryScreen()
        area = screen.availableGeometry() if screen is not None else None
        width, height = 980, 700
        if area is not None:
            width = max(self.minimumWidth(), min(width, int(area.width() * 0.86)))
            height = max(self.minimumHeight(), min(height, int(area.height() * 0.86)))
            self.resize(width, height)
            self.move(area.x() + (area.width() - width) // 2, area.y() + (area.height() - height) // 2)
        else:
            self.resize(width, height)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._reflow()

    def _reflow(self) -> None:
        """Fewer columns, a slimmer sidebar and the editor in one column when the window is narrow."""
        if not hasattr(self, "editor_form"):
            return
        narrow = self.width() < 760
        self.side.setFixedWidth(165 if narrow else 200)
        content = self.width() - self.side.width() - 64 - 16
        columns = max(1, min(6, (content + 12) // (StyleCard.WIDTH + 12)))
        if columns != getattr(self, "_card_columns", None):
            self._card_columns = columns
            self._place_cards()
        template_columns = max(1, min(4, (content + 14) // (TemplateCard.WIDTH + 14)))
        if template_columns != getattr(self, "_template_columns", None) and hasattr(self, "template_cards"):
            self._place_template_cards()
        direction = QBoxLayout.TopToBottom if content < 640 else QBoxLayout.LeftToRight
        if self.editor_form.direction() != direction:
            self.editor_form.setDirection(direction)

    def _place_cards(self) -> None:
        columns = getattr(self, "_card_columns", CARD_COLUMNS)
        for index, card in enumerate(self.style_cards.values()):
            self.cards_grid.removeWidget(card)
            self.cards_grid.addWidget(card, index // columns, index % columns)
        for column in range(8):
            self.cards_grid.setColumnStretch(column, 1 if column == columns else 0)

    def show_page(self, key: str) -> None:
        index = [k for k, _ in PAGES].index(key)
        self.page_buttons[key].setChecked(True)
        self.stack.setCurrentIndex(index)
        if key == "diagnostico":
            self._sync_diagnostics()

