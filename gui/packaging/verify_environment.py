"""Reject wrong interpreters or unexpected packages in the dedicated build venv."""
import re
import struct
import sys
import platform
from importlib.metadata import distributions
from pathlib import Path


def normalized(name):
    return re.sub(r'[-_.]+', '-', name).lower()


def locked_versions(path):
    return {normalized(match[1]): match[2] for line in Path(path).read_text().splitlines()
            if (match := re.match(r'^([\w.-]+)==([^\s]+)\s+--hash=sha256:[a-f0-9]{64}$', line))}


def verify_versions(expected, installed):
    actual = {normalized(name): version for name, version in installed.items()
              if normalized(name) != 'pip'}  # pip is supplied by the Python venv.
    if not expected or actual != expected:
        raise ValueError('Build environment differs from the lock; rerun build_windows.ps1 -Clean.')


def main():
    if (sys.platform != 'win32' or sys.version_info[:2] != (3, 12)
            or struct.calcsize('P') != 8 or platform.machine().upper() not in ('AMD64', 'X86_64')):
        raise SystemExit('Use Windows Python 3.12 x64.')
    verify_versions(locked_versions(sys.argv[1]),
                    {d.metadata['Name']: d.version for d in distributions()})
    print('Build interpreter and exact locked dependencies verified.')


if __name__ == '__main__':
    main()
