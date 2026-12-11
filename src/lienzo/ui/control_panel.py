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
from ..core.style import CRISTAL, GLASS, MAX_OPACITY, MAX_RADIUS, MIN_OPACITY, STYLES, get_style, resolve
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
    "reloj": "Hora y fecha en grande",
    "sistema": "Procesador, memoria y disco",
    "notas": "Una nota siempre a mano",
    "dock": "Tus apps y los programas abiertos",
}
PAGES = (("modulos", "Módulos"), ("apariencia", "Apariencia"), ("sistema", "Sistema"))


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
        builders = {"modulos": self._build_modules, "apariencia": self._build_look, "sistema": self._build_system}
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
        layout.addWidget(self._row("Ocultar los iconos de Windows", "Vuelven al salir de Lienzo", self.icons_switch))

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
        cards = QHBoxLayout()
        cards.setSpacing(12)
        self.style_group = QButtonGroup(self)
        self.style_group.setExclusive(True)
        self.style_cards: dict[str, StyleCard] = {}
        for style in STYLES.values():
            card = StyleCard(style)
            card.clicked.connect(lambda _=False, s=style.id: app.set_style(s))
            self.style_group.addButton(card)
            self.style_cards[style.id] = card
            cards.addWidget(card)
        cards.addStretch(1)
        layout.addLayout(cards)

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
        layout.addStretch(1)
        return page

    def _build_system(self) -> QWidget:
        app = self.lienzo
        page, layout = self._page("Sistema", "")
        self.autostart_switch = self._switch(app.set_autostart)
        layout.addWidget(self._row("Iniciar con Windows", "Lienzo arranca solo al encender el ordenador", self.autostart_switch))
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

            for style_id, card in self.style_cards.items():
                card.setChecked(config.style == style_id)
            following = config.colors_mode == COLORS_FROM_WALLPAPER
            self.wallpaper_switch.setChecked(following)
            wallpaper = app.wallpaper_palette.accent if app.wallpaper_palette else config.palette.accent
            self.wallpaper_dot.set_color(wallpaper)
            self.wallpaper_dot.setChecked(following)
            for dot in self.preset_dots:
                dot.setChecked(not following and dot.color == config.palette.accent)

            style = get_style(config.style)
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
        return f"{visible} de {len(KINDS)} módulos en el escritorio\nEstilo: {get_style(self.lienzo.config.style).name}"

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
        for card in self.style_cards.values():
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

