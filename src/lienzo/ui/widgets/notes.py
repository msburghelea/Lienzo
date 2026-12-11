"""A note that is always on the desktop. Saved as a plain text file.

It doubles as a to-do list: a line that starts with ☐ is a task, and a click
on the box (or Ctrl + click anywhere on a line, or Ctrl + Enter) crosses it
out (☑). Still plain text on disk, readable in any editor.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtGui import QFont, QSyntaxHighlighter, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QToolButton, QVBoxLayout

from ...core.config import notes_path
from ...core.layouts import NOTES
from .. import fonts
from ..painting import css, qcolor
from ..panel import WidgetWindow

SAVE_DELAY_MS = 600
BOX, DONE = "☐", "☑"


def toggled_line(text: str, *, add_box: bool) -> str | None:
    """The line after ticking it: ☐ → ☑ → ☐. A line without a box gets one (done if ``add_box`` is False)."""
    if text.startswith(DONE):
        return BOX + text[1:]
    if text.startswith(BOX):
        return DONE + text[1:]
    if not text.strip():
        return None
    return (BOX if add_box else DONE) + " " + text


class _Strike(QSyntaxHighlighter):
    """Done lines crossed out and dimmed; the boxes in the accent colour."""

    def __init__(self, document, widget: "NotesWidget") -> None:  # noqa: ANN001
        super().__init__(document)
        self.widget = widget

    def highlightBlock(self, text: str) -> None:  # noqa: N802
        if not text or text[0] not in (BOX, DONE):
            return
        theme = self.widget.theme
        box = QTextCharFormat()
        box.setForeground(qcolor(theme.accent))
        self.setFormat(0, 1, box)
        if text[0] == DONE:
            done = QTextCharFormat()
            done.setFontStrikeOut(True)
            done.setForeground(qcolor(theme.text, 0.45))
            self.setFormat(1, len(text) - 1, done)


class _Clicks(QObject):
    """A click on a box ticks it; Ctrl + click ticks any line."""

    def __init__(self, widget: "NotesWidget") -> None:
        super().__init__(widget)
        self.widget = widget

    def eventFilter(self, obj, event) -> bool:  # noqa: N802, ANN001
        if event.type() == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
            editor = self.widget.editor
            cursor = editor.cursorForPosition(event.position().toPoint())
            block = cursor.block()
            on_box = block.text()[:1] in (BOX, DONE) and cursor.positionInBlock() <= 1
            if on_box or event.modifiers() & Qt.ControlModifier:
                self.widget.toggle_block(block.blockNumber(), add_box=False)
                return True
        return False


class NotesWidget(WidgetWindow):
    kind = NOTES

    def build(self) -> None:
        self.path: Path = Path(self.cfg.options.get("file") or notes_path())
        self.title = QLabel("NOTAS")
        self.title.setToolTip("☐ hace una tarea; clic en la casilla o Ctrl + clic en una línea para tacharla")
        self.list_button = QToolButton()
        self.list_button.setText("☐ Tarea")
        self.list_button.setCursor(Qt.PointingHandCursor)
        self.list_button.setToolTip("Convierte la línea en una tarea (Ctrl + Intro la tacha)")
        self.list_button.clicked.connect(self.add_box)
        self.editor = QPlainTextEdit()
        self.editor.setFrameShape(QFrame.NoFrame)
        self.editor.setPlaceholderText("Escribe aquí…")
        self.editor.document().setDocumentMargin(0)
        self.editor.setPlainText(self._read())
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 14, 16)
        layout.setSpacing(8)
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.addWidget(self.title)
        header.addStretch(1)
        header.addWidget(self.list_button)
        layout.addLayout(header)
        layout.addWidget(self.editor, 1)
        self._strike = _Strike(self.editor.document(), self)
        self._clicks = _Clicks(self)
        self.editor.viewport().installEventFilter(self._clicks)
        self.editor.installEventFilter(self)
        self._save_timer = QTimer(self, singleShot=True, interval=SAVE_DELAY_MS, timeout=self.flush)
        self.editor.textChanged.connect(self._save_timer.start)

    def apply_theme(self) -> None:
        theme, style = self.theme, self.theme.style
        self.title.setFont(self.title_font())
        self.title.setStyleSheet(f"color: {css(theme.text, style.dim_alpha)};")
        self.editor.setFont(fonts.make(style.ui_fonts, 14, QFont.Normal))
        self.list_button.setFont(fonts.make(style.ui_fonts, 12, QFont.Medium))
        self.list_button.setStyleSheet(
            f"QToolButton {{ color: {css(theme.text, style.dim_alpha)}; background: transparent; border: none; border-radius: 7px; padding: 2px 8px; }}"
            f"QToolButton:hover {{ background: {css(theme.text, 0.12)}; color: {css(theme.text)}; }}"
        )
        if hasattr(self, "_strike"):
            pending = self._save_timer.isActive()
            self.editor.blockSignals(True)  # repainting the marks is not an edit
            self._strike.rehighlight()
            self.editor.blockSignals(False)
            if not pending:
                self._save_timer.stop()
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

    # ------------------------------------------------------------ the to-do list
    def toggle_block(self, number: int, *, add_box: bool) -> None:
        block = self.editor.document().findBlockByNumber(number)
        new = toggled_line(block.text(), add_box=add_box)
        if new is None:
            return
        cursor = QTextCursor(block)
        cursor.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
        cursor.insertText(new)  # one undoable step

    def add_box(self) -> None:
        """Make the current line a task (or start one on an empty line)."""
        cursor = self.editor.textCursor()
        text = cursor.block().text()
        if text.startswith((BOX, DONE)):
            self.editor.setFocus()
            return
        start = QTextCursor(cursor.block())
        start.insertText(BOX + " ")
        self.editor.setFocus()

    def eventFilter(self, obj, event) -> bool:  # noqa: N802, ANN001
        if obj is self.editor and event.type() == QEvent.KeyPress and event.key() in (Qt.Key_Return, Qt.Key_Enter):
            cursor = self.editor.textCursor()
            text = cursor.block().text()
            if event.modifiers() & Qt.ControlModifier:
                self.toggle_block(cursor.blockNumber(), add_box=False)
                return True
            if text.startswith((BOX, DONE)):
                if text[1:].strip() == "":  # an empty task: Enter ends the list
                    line = QTextCursor(cursor.block())
                    line.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
                    line.removeSelectedText()
                    return True
                cursor.insertText("\n" + BOX + " ")  # the next line is a task too
                self.editor.setTextCursor(cursor)
                return True
        return super().eventFilter(obj, event)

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

