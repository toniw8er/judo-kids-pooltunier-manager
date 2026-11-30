"""Gemeinsame Fensteraktionen für Übersicht und Pooldialog."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QStyle, QWidget


def resize_to_screen(widget, width, height, *, screen=None):
    widget.winId()
    screen = screen or widget.screen()
    if screen is None:
        widget.resize(width, height)
        return
    available = screen.availableGeometry()
    frame = widget.windowHandle().frameMargins()
    widget.resize(min(width, available.width() - frame.left() - frame.right()),
                  min(height, available.height() - frame.top() - frame.bottom()))
    if widget.parentWidget() is None:
        positioned = QStyle.alignedRect(Qt.LayoutDirection.LeftToRight, Qt.AlignmentFlag.AlignCenter,
                                        widget.frameGeometry().size(), available)
        # Window.move verschiebt Teilnehmer zwischen Pools.
        QWidget.move(widget, positioned.topLeft())


def add_window_actions(widget, menu_bar):
    menu = menu_bar.addMenu("&Ansicht")
    maximize = menu.addAction("&Maximieren", widget.showMaximized)
    fullscreen = menu.addAction("&Vollbild")
    fullscreen.setCheckable(True)
    fullscreen.setShortcut(QKeySequence("F11"))
    widget.addAction(fullscreen)

    def toggle_fullscreen():
        widget.setWindowState(widget.windowState() ^ Qt.WindowState.WindowFullScreen)

    def update_menu():
        maximize.setEnabled(not widget.isMaximized() or widget.isFullScreen())
        fullscreen.setChecked(widget.isFullScreen())

    fullscreen.triggered.connect(toggle_fullscreen)
    menu.aboutToShow.connect(update_menu)
