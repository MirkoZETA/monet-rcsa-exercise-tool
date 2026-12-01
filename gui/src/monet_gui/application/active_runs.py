"""Ordered session-only run selection; no filesystem operations."""

import re
import unicodedata
from dataclasses import dataclass, replace
from pathlib import Path

from PyQt6.QtCore import QObject, pyqtSignal

from monet_gui.application.saved_runs import SavedRun


@dataclass(frozen=True)
class RunAppearance:
    display_name: str
    color: str
    visible: bool = True


class ActiveRuns(QObject):
    changed = pyqtSignal()
    PALETTE = ("#0072b2", "#d55e00", "#009e73", "#cc79a7",
               "#e69f00", "#56b4e9", "#f0e442", "#333333")

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._runs: dict[Path, SavedRun] = {}
        self._appearances: dict[Path, RunAppearance] = {}

    @property
    def runs(self) -> tuple[SavedRun, ...]:
        """The ordered selection shared by future visualization components."""
        return tuple(self._runs.values())

    @property
    def visible_runs(self) -> tuple[SavedRun, ...]:
        return tuple(run for run in self.runs if self.appearance(run).visible)

    def appearance(self, run: SavedRun) -> RunAppearance:
        """Read-only session state. Use setters to update it and notify views."""
        return self._appearances[run.directory]

    def validate_display_name(self, name: str, run: SavedRun | None = None) -> str:
        """Validate a user assignment; legacy session state can remain readable."""
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Display names must not be empty.")
        name = name.strip()
        if run is not None and run.directory in self._appearances:
            if name == self.appearance(run).display_name:
                return name  # An unchanged legacy duplicate is a valid no-op.
        def key(value):
            return unicodedata.normalize("NFKC", value.strip()).casefold()
        if any((run is None or directory != run.directory)
               and key(appearance.display_name) == key(name)
               for directory, appearance in self._appearances.items()):
            raise ValueError("That Display Name is already active. Choose a unique name "
                             "(ignoring case, surrounding whitespace and Unicode variants).")
        return name

    def set_display_name(self, run: SavedRun, name: str, *, validate_unique: bool = False) -> bool:
        """Assign session appearance; GUI edits validate, legacy restoration may not."""
        if validate_unique:
            name = self.validate_display_name(name, run)
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Display names must not be empty.")
        return self._update(run, display_name=name.strip())

    def set_color(self, run: SavedRun, color: str) -> bool:
        if not isinstance(color, str) or re.fullmatch(r"#[0-9a-fA-F]{6}", color) is None:
            raise ValueError("Colors must use #RRGGBB format.")
        return self._update(run, color=color.lower())

    def set_visible(self, run: SavedRun, visible: bool) -> bool:
        if type(visible) is not bool:
            raise ValueError("Visibility must be a boolean.")
        return self._update(run, visible=visible)

    def _update(self, run: SavedRun, **changes) -> bool:
        current = self.appearance(run)
        updated = replace(current, **changes)
        if updated == current:
            return False
        self._appearances[run.directory] = updated
        self.changed.emit()
        return True

    def add(self, run: SavedRun, *, display_name: str | None = None) -> bool:
        """Add an eligible saved run once; return whether the selection changed."""
        key = run.directory
        if run.status != "completed" or key in self._runs:
            return False
        name = (run.run_id if display_name is None
                else self.validate_display_name(display_name))
        used = {appearance.color for appearance in self._appearances.values()}
        color = next((color for color in self.PALETTE if color not in used),
                     self.PALETTE[len(self._runs) % len(self.PALETTE)])
        self._runs[key] = run
        self._appearances[key] = RunAppearance(name, color)
        self.changed.emit()
        return True

    def remove(self, run: SavedRun) -> bool:
        """Remove only the selection entry. Saved files are never touched."""
        if self._runs.pop(run.directory, None) is None:
            return False
        self._appearances.pop(run.directory)
        self.changed.emit()
        return True
