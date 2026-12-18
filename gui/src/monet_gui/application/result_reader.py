"""Read verified MONet report structures without Qt, Docker, or metric inference."""

import csv
import os
import re
import stat
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Mapping

from monet_gui.application.saved_runs import SavedRun


# Actual 0.2.1 headers, checked against saved output and backend writers.
# These are parser constraints, not a backend compatibility/version registry.
_CSV_COLUMNS = {
    "connections.csv": "report_period,connection_id,src_id,dst_id,src_label,dst_label,bitrate_gbps,"
                       "is_protected,sla_level,is_sla_compliant,mirror_connection_id,established_time",
    "demands.csv": "report_period,id,src_id,dst_id,src_label,dst_label,required_capacity_gbps,"
                   "allocated_capacity_gbps,underprovisioned_capacity_gbps,is_provisioned",
    "devices.csv": "report_period,device,band,count",
    "fibers.csv": "report_period,link_id,src_id,dst_id,src_label,dst_label,length_km,fiber_idx,"
                  "fiber_type,operational_state,utilization_pct,carried_traffic_gbps,avg_gsnr_db",
    "lightpaths.csv": "report_period,connection_id,src_id,dst_id,src_label,dst_label,lp_type,is_active,"
                      "operational_state,is_feasible,bitrate_gbps,mod_format,central_frequency_thz,"
                      "bandwidth_ghz,num_slots,band,num_hops,power_signal_w,power_ase_w,power_nli_w,"
                      "gsnr_db,gsnr_raw_db,gsnr_raw_margin_db,gsnr_operational_margin_db,route_length_km,"
                      "is_allocated_in_p2p,asociated_p2p_id,link_ids,fiber_indices_per_link,"
                      "core_indices_per_link,mode_indices_per_link",
    "links.csv": "report_period,link_id,src_id,dst_id,src_label,dst_label,length_km,num_spans,"
                 "num_fibers,num_active_fibers,operational_state,utilization_pct,average_utilization_pct",
    "nodes.csv": "report_period,node_id,label,degree,out_fibers,in_fibers,trx_count,wss_count,"
                 "mux_demux_count,operational_state",
    "p2ps.csv": "report_period,id,src_id,dst_id,src_label,dst_label,carried_traffic_gbps,utilization_pct,"
                "mirror_p2p_id,precomputed_capacity_gbps,precomputed_bit_rate_gbps,precomputed_mod_format,"
                "link_indices,fiber_indices",
}

# Unconditional top-level CSV writers in the released v0.3.0 exercise tool.
# Per-node device files are a separate family and have no completion gate.
_V030_COMPLETED_CSVS = (
    "connections", "lightpaths", "links", "fibers", "demands", "nodes", "devices", "p2ps",
)


class ResultReadError(ValueError):
    """A report is missing, unreadable, malformed, or has an unverified structure."""


class InvalidReport(ResultReadError):
    """A confirmed defect in required report data."""


class ReportHeaderError(ResultReadError):
    """The report header cannot be interpreted with the selected schema."""


class MissingReportColumns(ReportHeaderError):
    """Known header names with a required subset missing."""


def csv_relative_path(value):
    """Portable literal path to a CSV within one simulation's reports."""
    if not isinstance(value, str) or not value.isprintable() or '\\' in value or ':' in value:
        raise ResultReadError("Enter a CSV path relative to the reports directory.")
    path = PurePosixPath(value)
    if path.is_absolute() or '..' in path.parts or path.as_posix() != value or path.suffix.lower() != '.csv':
        raise ResultReadError("Enter a CSV path relative to the reports directory.")
    return path


@dataclass(frozen=True)
class CsvReport:
    path: Path
    columns: tuple[str, ...]
    rows: tuple[Mapping[str, str], ...]


class ResultReader:
    """Lazy, read-only snapshot of one run's reports.

    Accept a SavedRun or an explicit reports directory. CSV cells remain exact
    strings: no numeric conversions, missing-value replacements, period
    filtering, route splitting, or scientific calculations are performed.
    Successful reads are cached; clear_cache explicitly starts a fresh snapshot.
    """

    def __init__(self, source: SavedRun | str | Path):
        self.saved_run = source if isinstance(source, SavedRun) else None
        try:
            directory = self.saved_run.reports_dir if self.saved_run is not None else Path(source)
            self.reports_dir = directory.resolve()
        except (OSError, ValueError, RuntimeError) as error:
            raise ResultReadError(f"Cannot resolve reports directory: {error}") from error
        self._csv_cache: dict[str, CsvReport] = {}
        self._summary: str | None = None
        self._node_reports: tuple[str, ...] | None = None

    def check_current(self) -> None:
        if self.saved_run is not None:
            try:
                self.saved_run.check_current(reports=True)
            except OSError as error:
                raise ResultReadError(str(error)) from error

    def clear_cache(self) -> None:
        self._csv_cache.clear()
        self._summary = None
        self._node_reports = None

    def _contained_path(self, relative: str) -> Path:
        try:
            path = (self.reports_dir / relative).resolve()
            if not path.is_relative_to(self.reports_dir):
                raise ResultReadError(f"Report path escapes the reports directory: {relative}")
            return path
        except ResultReadError:
            raise
        except (OSError, RuntimeError, ValueError) as error:
            raise ResultReadError(f"Cannot resolve report {relative}: {error}") from error

    def _path(self, relative: str) -> Path:
        path = self._contained_path(relative)
        try:
            if not stat.S_ISREG(path.stat().st_mode):
                raise InvalidReport(f"Missing report or not a regular file: {path}")
            return path
        except (FileNotFoundError, NotADirectoryError) as error:
            raise InvalidReport(f"Missing report: {relative} (required)") from error
        except ResultReadError:
            raise
        except OSError as error:
            raise ResultReadError(f"Cannot access report {relative}: {error}") from error

    def read_csv(self, relative_path: str | Path) -> CsvReport:
        relative = Path(relative_path).as_posix()
        header = _CSV_COLUMNS.get(relative)
        if re.fullmatch(r"nodes/devices_node_[0-9]+\.csv", relative):
            header = _CSV_COLUMNS["devices.csv"]
        if header is None:
            raise ResultReadError(f"Unsupported report path/format: {relative}")
        if relative in self._csv_cache:
            self.check_current()
            return self._csv_cache[relative]
        return self._parse_csv(relative, expected=tuple(header.split(",")))

    def csv_paths(self):
        self.check_current()
        paths = []
        for directory, folders, filenames in self.reports_dir.walk(follow_symlinks=False):
            folders[:] = [name for name in folders if not (directory / name).is_junction()]
            for name in filenames:
                relative = (directory / name).relative_to(self.reports_dir).as_posix()
                if Path(name).suffix.lower() == '.csv':
                    try:
                        self.exploration_csv_path(relative)
                    except ResultReadError:
                        continue
                    paths.append(relative)
        self.check_current()
        return tuple(sorted(paths, key=lambda path: (path.casefold(), path)))

    def exploration_csv_path(self, relative):
        path = self.reports_dir
        for part in csv_relative_path(relative).parts:
            path /= part
            if path.is_symlink() or path.is_junction():
                raise ResultReadError(f'{relative}: linked report paths are unavailable.')
        return self._path(relative)

    def exploration_records(self, relative):
        """Stream a CSV header and cells without a scientific schema."""
        self.check_current()
        path = self.exploration_csv_path(relative)
        with closing(self._csv_records(path, encoding='utf-8-sig', identity=path.stat())) as records:
            yield from records
        self.check_current()

    def _parse_csv(self, relative, *, expected=None, fields=None):
        # Shared bounded-path/CSV infrastructure. Mapped callers validate their
        # metadata before supplying field declarations; legacy reads stay strict.
        self.check_current()
        path = self._path(relative)
        with closing(self._csv_records(path, expected=expected, fields=fields)) as records:
            columns = next(records)
            rows = tuple(MappingProxyType(dict(zip(columns, values, strict=True)))
                         for values in records)
        self.check_current()
        report = CsvReport(path, columns, rows)
        if fields is None:
            self._csv_cache[relative] = report
        return report

    def _csv_records(self, path, *, expected=None, fields=None, encoding='utf-8', identity=None):
        def open_report(filename, flags):
            return os.open(filename, flags | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0))

        try:
            stream = (path.open("r", encoding=encoding, newline="") if identity is None
                      else open(path, "r", encoding=encoding, newline="", opener=open_report))
            with stream as file:
                if identity is not None:
                    opened = os.fstat(file.fileno())
                    if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(identity, opened):
                        raise InvalidReport(f'{path}: report changed while opening.')
                reader = csv.reader(file, strict=True)
                columns = next(reader, None)
                if not columns:
                    raise InvalidReport(f"{path}: empty CSV; expected a verified header.")
                if len(columns) != len(set(columns)) or any(not column or "\0" in column for column in columns):
                    raise InvalidReport(f"{path}: duplicate or invalid CSV column names.")
                if fields is not None:
                    declared = {f['column']: f for f in fields}
                    missing = tuple(f['column'] for f in fields if f['required'] and f['column'] not in columns)
                    unknown = set(columns) - declared.keys()
                    if unknown:
                        raise ReportHeaderError(f'{path}: missing required or unknown CSV columns. '
                                                f'Unknown: {tuple(sorted(unknown))}.')
                    if missing:
                        raise MissingReportColumns(f'{path}: missing required CSV columns {missing}.')
                if expected is not None and tuple(columns) != expected:
                    raise ReportHeaderError(
                        f"{path}: unsupported CSV header. Expected {expected!r}; got {tuple(columns)!r}."
                    )
                yield tuple(columns)
                for values in reader:
                    if len(values) != len(columns) or any("\0" in value for value in values):
                        raise InvalidReport(
                            f"{path}: invalid record at line {reader.line_num}; "
                            f"expected {len(columns)} fields without NUL, got {len(values)}."
                        )
                    yield values
        except (UnicodeError, csv.Error) as error:
            raise InvalidReport(f"Cannot read CSV report {path}: {error}") from error
        except OSError as error:
            raise ResultReadError(f"Cannot read CSV report {path}: {error}") from error

    def completed_output_issues(self, contract) -> tuple[str, ...]:
        return tuple(str(error) for error in self.completed_output_errors(contract))

    def completed_output_errors(self, contract) -> tuple[ResultReadError, ...]:
        """Check structure for a new run without retaining rows or interpreting fields."""
        issues = []
        try:
            self.check_summary()
        except ResultReadError as error:
            issues.append(error)
        if contract.data["result_profile"] != "monet-reports/0.3.0":
            return tuple(issues)
        outputs = {output["id"]: output for output in contract.outputs}
        for output_id in _V030_COMPLETED_CSVS:
            output = outputs.get(output_id)
            if output is None or output["format"] != "csv" or "mapping" not in output:
                issues.append(ResultReadError(
                    f"{output_id}: missing required CSV output definition in the backend contract."))
                continue
            try:
                path = self._path(output["path"])
                with closing(self._csv_records(path, fields=output["mapping"]["fields"])) as records:
                    for _ in records:
                        pass
            except ReportHeaderError as error:
                # This gate checks the output of the job's own declared contract.
                issues.append(InvalidReport(str(error)))
            except ResultReadError as error:
                issues.append(error)
        return tuple(issues)

    def read_summary(self) -> str:
        """Return summary.txt verbatim as text; no inferred network metrics."""
        self.check_current()
        if self._summary is not None:
            return self._summary
        self._summary = self._read_summary(retain=True)
        return self._summary

    def check_summary(self):
        """Check the summary without retaining the file contents."""
        self.check_current()
        self._read_summary(retain=False)

    def _read_summary(self, *, retain):
        path = self._path("summary.txt")
        chunks = []
        nonblank = False
        try:
            with path.open("r", encoding="utf-8", newline="") as file:
                for chunk in iter(lambda: file.read(65536), ""):
                    if "\0" in chunk:
                        raise InvalidReport(f"{path}: summary contains NUL.")
                    nonblank = nonblank or bool(chunk.strip())
                    if retain:
                        chunks.append(chunk)
            if not nonblank:
                raise InvalidReport(f"{path}: summary is empty or contains NUL.")
        except UnicodeError as error:
            raise InvalidReport(f"Cannot read summary {path}: {error}") from error
        except OSError as error:
            raise ResultReadError(f"Cannot read summary {path}: {error}") from error
        self.check_current()
        return "".join(chunks)

    def node_device_reports(self) -> tuple[str, ...]:
        """List immediate per-node device reports. A missing optional nodes/ is empty."""
        self.check_current()
        if self._node_reports is not None:
            return self._node_reports
        try:
            if not self.reports_dir.is_dir():
                raise ResultReadError(f"Reports directory does not exist: {self.reports_dir}")
            directory = (self.reports_dir / "nodes").resolve()
            if not directory.is_relative_to(self.reports_dir):
                raise ResultReadError("Node report directory escapes the reports directory.")
            if directory.exists() and not directory.is_dir():
                raise ResultReadError(f"Node report path is not a directory: {directory}")
            paths = sorted(directory.glob("devices_node_*.csv"))
            self.check_current()
            self._node_reports = tuple(
                f"nodes/{path.name}" for path in paths
                if re.fullmatch(r"devices_node_[0-9]+\.csv", path.name)
            )
            return self._node_reports
        except OSError as error:
            raise ResultReadError(f"Cannot list node reports: {error}") from error
