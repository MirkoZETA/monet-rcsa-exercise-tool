"""Launch the ordinary entry point once; the caller closes the old application."""
from pathlib import Path
import sys

from PyQt6.QtCore import QProcess, QProcessEnvironment

from monet_gui import APPLICATION_DISPLAY_NAME


def launch_restart():
    """Raise on launch failure. OS launch success is not a child-readiness handshake."""
    process = QProcess()
    environment = QProcessEnvironment.systemEnvironment()
    process.setProgram(sys.executable)
    if getattr(sys, 'frozen', False):
        # A fresh PyInstaller instance, independent of the parent's extraction lifetime.
        environment.insert('PYINSTALLER_RESET_ENVIRONMENT', '1')
        process.setArguments([])
    else:
        source_root = str(Path(__file__).resolve().parents[2])
        from os import pathsep
        existing = environment.value('PYTHONPATH')
        environment.insert('PYTHONPATH', source_root + (pathsep + existing if existing else ''))
        process.setArguments(['-m', 'monet_gui'])
    process.setProcessEnvironment(environment)
    started, _pid = process.startDetached()
    if not started:
        raise RuntimeError(f'Cannot restart {APPLICATION_DISPLAY_NAME}: {process.errorString()}')
