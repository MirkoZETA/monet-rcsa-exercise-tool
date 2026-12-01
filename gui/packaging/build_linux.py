"""Native Linux x86_64 CPython 3.12 build using existing approved dependencies."""
import argparse
import os
from pathlib import Path
import platform
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    if (sys.platform != 'linux' or platform.machine().lower() not in ('x86_64', 'amd64')
            or sys.version_info[:2] != (3, 12)):
        parser.error('Use native Linux x86_64 with Python 3.12.')
    if not args.output.is_absolute():
        parser.error('--output must be absolute.')
    root = Path(__file__).resolve().parents[2]
    output = args.output
    output.mkdir(parents=True, exist_ok=True)
    environment = output / 'venv'
    subprocess.run([sys.executable, '-m', 'venv', str(environment)], check=True)
    python = environment / 'bin/python'
    lock = root / 'gui/packaging/requirements-linux-x86_64.lock'
    subprocess.run([str(python), '-m', 'pip', 'install', '--isolated',
                    '--index-url', 'https://pypi.org/simple', '--only-binary=:all:',
                    '--require-hashes', '-r', str(lock)], check=True)
    subprocess.run([str(python), '-m', 'pip', 'check'], check=True)
    verification = ('from importlib.metadata import distributions; '
                    'from verify_environment import locked_versions,verify_versions; '
                    'import sys; verify_versions(locked_versions(sys.argv[1]),'
                    '{d.metadata["Name"]:d.version for d in distributions()})')
    subprocess.run([str(python), '-c', verification, str(lock)], cwd=root/'gui/packaging', check=True)
    env = dict(os.environ, PYINSTALLER_CONFIG_DIR=str(output/'pyinstaller-cache'))
    subprocess.run([str(python), '-m', 'PyInstaller', '--noconfirm', '--clean',
                    '--distpath', str(output/'dist'), '--workpath', str(output/'work'),
                    str(root/'gui/packaging/monet_gui_linux.spec')], check=True, env=env)


if __name__ == '__main__':
    main()
