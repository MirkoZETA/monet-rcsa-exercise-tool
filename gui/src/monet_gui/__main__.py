import os
import sys
from math import isfinite

from PyQt6.QtCore import QSettings
from PyQt6.QtWidgets import QApplication, QMessageBox

from monet_gui import APPLICATION_DISPLAY_NAME, application_version
from monet_gui.application.restart import launch_restart
from monet_gui.ui.main_window import MainWindow
from monet_gui.ui.startup_check import StartupCheckWindow
from monet_gui.ui.theme import INTERFACE_SIZE_KEY, apply_light_theme, interface_size, interface_size_factor


def create_application(argv):
    """Apply the saved relative size with Qt's native high-DPI machinery."""
    factor = interface_size() / 100
    original = os.environ.get('QT_SCALE_FACTOR')
    if factor != 1:
        try:
            supplied = float(original or '1')
        except ValueError:
            supplied = 1.0
        if not isfinite(supplied) or supplied <= 0:
            supplied = 1.0
        os.environ['QT_SCALE_FACTOR'] = str(supplied * factor)
    try:
        app = QApplication(argv)
    finally:
        # A detached restart or desktop application inherits the caller's
        # environment, so Qt applies the preference exactly once per launch.
        if factor != 1:
            if original is None:
                os.environ.pop('QT_SCALE_FACTOR', None)
            else:
                os.environ['QT_SCALE_FACTOR'] = original
    app.setProperty('monetInterfaceSizeFactor', factor)
    return app


def recover_interface_size(app):
    """Restore the default before an oversized workspace can hide its own menu."""
    if interface_size_factor() <= 1:
        return False
    screen = app.primaryScreen()
    if screen is None:
        return False
    area = screen.availableGeometry()
    # The compact workspace needs about 570 by 285 logical pixels, plus
    # desktop window decorations. Keep the top-level actions reachable.
    if area.width() >= 580 and area.height() >= 320:
        return False
    settings = QSettings('MONet', 'MONet GUI')
    settings.setValue(INTERFACE_SIZE_KEY, 100)
    settings.sync()
    if settings.status() != QSettings.Status.NoError:
        return False
    try:
        launch_restart()
    except (OSError, RuntimeError) as error:
        QMessageBox.warning(None, 'Interface Size',
                            f'Interface size reset. Close and reopen MONet.\n{error}')
    return True


def main() -> None:
    # VS Code Snap's schemas can make GTK abort during Qt's Wayland initialization.
    if (sys.platform == 'linux' and os.environ.get('SNAP_NAME') == 'code'
            and (os.environ.get('WAYLAND_DISPLAY') or os.environ.get('XDG_SESSION_TYPE') == 'wayland')):
        schema_paths = os.environ.get('XDG_DATA_DIRS', '').split(os.pathsep)
        schema_paths.append(os.environ.get('GSETTINGS_SCHEMA_DIR', ''))
        if any('/snap/code/' in path for path in schema_paths):
            os.environ.setdefault('QT_QPA_PLATFORMTHEME', 'generic')

    app = create_application(sys.argv)
    app.setApplicationDisplayName(APPLICATION_DISPLAY_NAME)
    app.setApplicationVersion(application_version())
    apply_light_theme(app)
    if recover_interface_size(app):
        return

    main_window = None
    restarting = False
    startup_window = StartupCheckWindow()

    def open_main_window() -> None:
        nonlocal main_window
        if main_window is not None or startup_window.restart_required:
            return
        main_window = MainWindow(contract=startup_window.contract)
        main_window.show()
        startup_window.close()

    startup_window.ready.connect(open_main_window)

    def restart() -> None:
        nonlocal restarting
        if restarting or main_window is not None or not startup_window.restart_required:
            return
        restarting = True
        try:
            launch_restart()
        except (OSError, RuntimeError) as error:
            restarting = False
            startup_window.restart_failed(str(error))
            return
        startup_window.close()
        app.quit()

    startup_window.restart_requested.connect(restart)

    startup_window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
