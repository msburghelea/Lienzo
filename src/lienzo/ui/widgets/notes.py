"""A note that is always on the desktop. Saved as a plain text file."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QFrame, QLabel, QPlainTextEdit, QVBoxLayout

from ...core.config import notes_path
from ...core.layouts import NOTES
from .. import fonts
from ..painting import css, qcolor
from ..panel import WidgetWindow

SAVE_DELAY_MS = 600


class NotesWidget(WidgetWindow):
    kind = NOTES

    def build(self) -> None:
        self.path: Path = Path(self.cfg.options.get("file") or notes_path())
        self.title = QLabel("NOTAS")
        self.editor = QPlainTextEdit()
        self.editor.setFrameShape(QFrame.NoFrame)
        self.editor.setPlaceholderText("Escribe aquí…")
        self.editor.document().setDocumentMargin(0)
        self.editor.setPlainText(self._read())
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 14, 16)
        layout.setSpacing(8)
        layout.addWidget(self.title)
        layout.addWidget(self.editor, 1)
        self._save_timer = QTimer(self, singleShot=True, interval=SAVE_DELAY_MS, timeout=self.flush)
        self.editor.textChanged.connect(self._save_timer.start)

    def apply_theme(self) -> None:
        theme, style = self.theme, self.theme.style
        self.title.setFont(self.title_font())
        self.title.setStyleSheet(f"color: {css(theme.text, style.dim_alpha)};")
        self.editor.setFont(fonts.make(style.ui_fonts, 14, QFont.Normal))
        self.editor.setStyleSheet(
            f"""
            QPlainTextEdit {{
                background: transparent; border: none; padding: 0 6px 0 0;
                color: {css(theme.text)};
                selection-background-color: {css(theme.accent)};
                selection-color: {css(theme.on_accent)};
            }}
            QScrollBar:vertical {{ background: transparent; width: 6px; margin: 2px 0; }}
            QScrollBar::handle:vertical {{ background: {css(theme.text, 0.28)}; border-radius: 3px; min-height: 24px; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
            """
        )
        palette = self.editor.palette()
        palette.setColor(palette.ColorRole.PlaceholderText, qcolor(theme.text, 0.42))
        self.editor.setPalette(palette)

    def _read(self) -> str:
        try:
            return self.path.read_text(encoding="utf-8")
        except OSError:
            return ""

    def flush(self) -> None:
        """Write the note now (also called when Lienzo closes)."""
        self._save_timer.stop()
        text = self.editor.toPlainText()
        if text == self._read():
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(text, encoding="utf-8")
        except OSError as exc:
            self.message.emit(f"No se ha podido guardar la nota: {exc}")

