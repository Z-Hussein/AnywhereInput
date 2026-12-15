"""Tray application entry point for the admin GUI."""

import sys as _sys

try:
    from PyQt6.QtWidgets import QApplication, QSystemTrayIcon, QMenu
    from PyQt6.QtGui import QIcon, QPalette, QColor
    from PyQt6.QtCore import Qt

    QT_AVAILABLE = True
except ImportError:
    QT_AVAILABLE = False
    QApplication = None  # type: ignore
    QSystemTrayIcon = None  # type: ignore
    QMenu = None  # type: ignore
    QIcon = None  # type: ignore
    QPalette = None  # type: ignore
    QColor = None  # type: ignore
    Qt = None  # type: ignore

from ._utils import is_first_run, mark_setup_completed

_cleaned_up = False


def _cleanup_and_quit(window, tray_icon=None):
    """Stop server, timers, and quit the application."""
    global _cleaned_up
    if _cleaned_up:
        return
    _cleaned_up = True
    thread = window._server_thread
    if thread and thread.isRunning():
        thread.stop()
        thread.quit()
        if not thread.wait(5000):
            # Last resort at exit: a running QThread destroyed with its
            # wrapper aborts the process. Terminate, then wait briefly.
            thread.terminate()
            thread.wait(1000)
    from .main_window import stop_auto_refresh

    stop_auto_refresh(window)
    if tray_icon:
        tray_icon.hide()
    QApplication.instance().quit()


def run_admin_app():
    """Entry point for `anywhereinput --app`."""
    if not QT_AVAILABLE:
        from anywhereinput.logging_config import get_logger

        get_logger(__name__).error(
            "PyQt6 required for admin app. Install via: pip install anywhereinput[app]"
        )
        return

    from PyQt6.QtWidgets import QApplication, QSystemTrayIcon, QMenu
    from PyQt6.QtGui import QIcon

    from ._main_window import MainWindow, _get_icon_path

    app = QApplication(_sys.argv)
    app.setStyle("Fusion")

    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(24, 32, 48))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(226, 232, 240))
    palette.setColor(QPalette.ColorRole.Base, QColor(30, 41, 59))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor(30, 41, 59))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(30, 41, 59))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor(226, 232, 240))
    palette.setColor(QPalette.ColorRole.Text, QColor(226, 232, 240))
    palette.setColor(QPalette.ColorRole.Button, QColor(30, 41, 59))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(226, 232, 240))
    palette.setColor(QPalette.ColorRole.BrightText, QColor(255, 255, 255))
    palette.setColor(QPalette.ColorRole.Link, QColor(96, 165, 250))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(59, 130, 246))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor(255, 255, 255))
    app.setPalette(palette)

    icon_path = _get_icon_path()
    if icon_path:
        app.setWindowIcon(QIcon(icon_path))

    window = MainWindow()

    # First-run wizard
    if is_first_run():
        from ._welcome_wizard import WelcomeWizard

        wizard = WelcomeWizard()
        try:
            accepted = wizard.exec()
        except KeyboardInterrupt:
            return
        if accepted == 1:
            port = wizard.result_port
            tunnel = wizard.result_tunnel
            window.settings_panel.port_spin.setValue(port)
            idx = window.settings_panel.tunnel_combo.findData(tunnel)
            if idx >= 0:
                window.settings_panel.tunnel_combo.setCurrentIndex(idx)
            mark_setup_completed()

    tray_icon = QSystemTrayIcon(QIcon(icon_path) if icon_path else QIcon(), app)
    tray_menu = QMenu()
    show_action = tray_menu.addAction("Show")
    show_action.triggered.connect(window.show)
    show_action.triggered.connect(window.raise_)
    show_action.triggered.connect(window.activateWindow)
    quit_action = tray_menu.addAction("Quit")
    quit_action.triggered.connect(lambda: _cleanup_and_quit(window, tray_icon))
    tray_icon.setContextMenu(tray_menu)
    tray_icon.setToolTip("AnywhereInput Admin")
    tray_icon.activated.connect(
        lambda reason: (
            window.show()
            if reason == QSystemTrayIcon.ActivationReason.DoubleClick
            else None
        )
    )
    tray_icon.show()

    window._tray_icon = tray_icon

    # Ctrl+C in the console should close the app, not print a traceback.
    # Qt's event loop is C code, so a short timer gives Python a chance to
    # run the signal handler.
    import signal

    from PyQt6.QtCore import QTimer

    def _on_sigint(*_args):
        _cleanup_and_quit(window, tray_icon)

    signal.signal(signal.SIGINT, _on_sigint)
    _sigint_timer = QTimer()
    _sigint_timer.timeout.connect(lambda: None)
    _sigint_timer.start(200)

    def close_event(event):
        _cleanup_and_quit(window, tray_icon)
        event.accept()

    window.closeEvent = close_event

    app.aboutToQuit.connect(lambda: _cleanup_and_quit(window, tray_icon))

    window.show()
    try:
        exit_code = app.exec()
    except KeyboardInterrupt:
        # Fallback if the signal handler could not run in time.
        _cleanup_and_quit(window, tray_icon)
        exit_code = 0
    _sys.exit(exit_code)
