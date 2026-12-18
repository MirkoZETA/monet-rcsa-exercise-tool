"""MONet GUI package identity."""

from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
import sys
import tomllib


APPLICATION_DISPLAY_NAME = "MONet"


def application_version() -> str:
    """Use the source or bundled project version, or installed wheel metadata."""
    project_dir = Path(sys._MEIPASS) if getattr(sys, 'frozen', False) else Path(__file__).resolve().parents[2]
    try:
        with (project_dir / 'pyproject.toml').open('rb') as project_file:
            project = tomllib.load(project_file).get('project', {})
        if project.get('name') == 'monet-gui':
            return project['version']
    except FileNotFoundError:
        pass
    try:
        return version('monet-gui')
    except PackageNotFoundError:
        return ''
