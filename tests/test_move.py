"""Widgets move by dragging them, with no mode to turn on; the pin keeps them still."""


from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QEnterEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from lienzo.core.config import WidgetConfig
from lienzo.core.geometry import snap_position
from lienzo.core.layouts import CLOCK, PORTAL
from lienzo.ui.widgets.clock import ClockWidget
from lienzo.ui.widgets.portal import PortalWidget

AREA = (0, 0, 1920, 1032)


def drag(widget, start: QPoint, by: QPoint) -> None:
    # One move only: QTest gives positions relative to the widget, which moves under the mouse
    QTest.mousePress(widget, Qt.LeftButton, Qt.NoModifier, start)
    QTest.mouseMove(widget, start + by)
    QTest.mouseRelease(widget, Qt.LeftButton, Qt.NoModifier, start + by - by)


def hover(widget) -> None:
    QApplication.sendEvent(widget, QEnterEvent(QPointF(5, 5), QPointF(5, 5), QPointF(5, 5)))


def test_a_widget_is_dragged_directly_and_snaps(app, theme):
    clock = ClockWidget(WidgetConfig(CLOCK, CLOCK, 400, 300), theme, None, AREA)
    clock.show()
    moved = []
    clock.moved.connect(lambda: moved.append(True))
    drag(clock, QPoint(40, 100), QPoint(203, 97))
    assert moved == [True]
    assert (clock.cfg.x, clock.cfg.y) == (clock.x(), clock.y())
    assert (clock.x(), clock.y()) == snap_position(603, 397, clock.width(), clock.height(), AREA)  # where it was dropped, snapped
    QTest.mouseClick(clock, Qt.LeftButton, Qt.NoModifier, QPoint(40, 100))  # a click is not a move
    assert moved == [True]
    clock.close()


def test_the_pin_keeps_it_still_and_is_saved(app, theme):
    clock = ClockWidget(WidgetConfig(CLOCK, CLOCK, 400, 300), theme, None, AREA)
    clock.show()
    changed = []
    clock.pin_changed.connect(lambda: changed.append(clock.pinned))
    hover(clock)
    assert clock.pin.isVisible() and clock.pin.x() == (clock.width() - clock.pin.width()) // 2
    QTest.mouseClick(clock.pin, Qt.LeftButton)
    assert clock.pinned and clock.cfg.options["fijado"] is True and changed == [True]
    drag(clock, QPoint(40, 100), QPoint(200, 100))
    assert clock.pos() == QPoint(400, 300)
    clock.set_edit_mode(True)  # edit mode can still move it
    assert not clock.pin.isVisible()
    clock.set_edit_mode(False)
    clock.set_pinned(False)
    assert "fijado" not in clock.cfg.options and changed == [True, False]
    clock.leaveEvent(QEvent(QEvent.Leave))
    assert not clock.pin.isVisible()
    clock.close()


def test_dragging_a_portal_does_not_open_it(app, theme, tmp_path):
    folder = tmp_path / "carpeta"
    folder.mkdir()
    portal = PortalWidget(WidgetConfig("portal-1", PORTAL, 100, 100, options={"folder": str(folder)}), theme, None, AREA)
    portal.show()
    start = portal.tile.geometry().center()
    drag(portal, start, QPoint(160, 120))
    assert not portal.is_open and portal.x() > 200
    QTest.mouseClick(portal, Qt.LeftButton, Qt.NoModifier, portal.tile.geometry().center())
    assert portal.is_open or portal.animating
    portal.finish_animation()
    assert not portal.can_move()  # an open portal stays put
    portal.close_portal(animate=False)
    portal.close()


def test_the_bar_as_a_taskbar_does_not_move(app, theme, monkeypatch, tmp_path):
    from PySide6.QtCore import QRect

    from lienzo.core.layouts import DOCK
    from lienzo.ui.widgets import dock as dock_module
    from lienzo.ui.widgets.dock import DockWidget

    monkeypatch.setattr(dock_module, "special_folder", lambda name: tmp_path / "vacio")
    bar = DockWidget(WidgetConfig(DOCK, DOCK, 500, 900, options={"items": []}), theme, None, AREA)
    assert bar.can_move() and not bar.can_pin()  # floating: it can be dragged by a gap
    bar.set_strip(QRect(0, 1032, 1920, 48))
    assert not bar.can_move()
    bar._poll.stop()
    bar.close()
