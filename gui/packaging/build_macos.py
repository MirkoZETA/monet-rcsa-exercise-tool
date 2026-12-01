"""Native-only macOS build; explicit architecture, isolated environment, existing pins."""
import argparse
import os
from pathlib import Path
import platform
import subprocess
import sys


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--arch',required=True,choices=('arm64','x86_64'))
    parser.add_argument('--output',required=True,type=Path)
    args=parser.parse_args()
    if sys.platform!='darwin' or platform.machine()!=args.arch or sys.version_info[:2]!=(3,12):
        parser.error('Use native matching macOS architecture with Python 3.12.')
    if not args.output.is_absolute():parser.error('--output must be absolute.')
    root=Path(__file__).resolve().parents[2]
    lock=root/f'gui/packaging/requirements-macos-{args.arch}.lock'
    output=args.output;output.mkdir(parents=True,exist_ok=True)
    environment=output/'venv'
    subprocess.run([sys.executable,'-m','venv',str(environment)],check=True)
    python=environment/'bin/python'
    subprocess.run([str(python),'-m','pip','install','--isolated','--index-url','https://pypi.org/simple',
                    '--only-binary=:all:','--require-hashes','-r',str(lock)],check=True)
    subprocess.run([str(python),'-m','pip','check'],check=True)
    env=dict(os.environ,MONET_MACOS_ARCH=args.arch,PYINSTALLER_CONFIG_DIR=str(output/'pyinstaller-cache'))
    subprocess.run([str(python),'-m','PyInstaller','--noconfirm','--clean',
                    '--distpath',str(output/'dist'),'--workpath',str(output/'work'),
                    str(root/'gui/packaging/monet_gui_macos.spec')],check=True,env=env)


if __name__=='__main__':main()
