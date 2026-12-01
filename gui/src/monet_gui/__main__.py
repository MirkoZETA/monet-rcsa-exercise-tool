import sys

from PyQt6.QtWidgets import QApplication

from monet_gui.ui.main_window import MainWindow
from monet_gui.ui.startup_check import StartupCheckWindow
from monet_gui.ui.theme import apply_light_theme
from monet_gui.application.restart import launch_restart


def main() -> None:
    app = QApplication(sys.argv)
    apply_light_theme(app)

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
