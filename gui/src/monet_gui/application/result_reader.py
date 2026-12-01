"""Read verified MONet report structures without Qt, Docker, or metric inference."""

import csv
import re
from dataclasses import dataclass
from pathlib import Path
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


class ResultReadError(ValueError):
    """A report is missing, unreadable, malformed, or has an unverified structure."""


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
        try:
            directory = source.reports_dir if isinstance(source, SavedRun) else Path(source)
            self.reports_dir = directory.resolve()
        except (OSError, ValueError) as error:
            raise ResultReadError(f"Cannot resolve reports directory: {error}") from error
        self._csv_cache: dict[str, CsvReport] = {}
        self._summary: str | None = None
        self._node_reports: tuple[str, ...] | None = None

    def clear_cache(self) -> None:
        self._csv_cache.clear()
        self._summary = None
        self._node_reports = None

    def _path(self, relative: str) -> Path:
        try:
            path = (self.reports_dir / relative).resolve()
            if not path.is_relative_to(self.reports_dir):
                raise ResultReadError(f"Report path escapes the reports directory: {relative}")
            if not path.is_file():
                raise ResultReadError(f"Missing report or not a regular file: {path}")
            return path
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
            return self._csv_cache[relative]
        return self._parse_csv(relative, expected=tuple(header.split(",")))

    def _parse_csv(self, relative, *, expected=None, fields=None):
        # Shared bounded-path/CSV infrastructure. Mapped callers validate their
        # metadata before supplying field declarations; legacy reads stay strict.
        path = self._path(relative)
        try:
            with path.open("r", encoding="utf-8", newline="") as file:
                reader = csv.reader(file, strict=True)
                columns = next(reader, None)
                if not columns:
                    raise ResultReadError(f"{path}: empty CSV; expected a verified header.")
                if fields is not None:
                    declared = {f['column']: f for f in fields}
                    if (len(columns) != len(set(columns)) or set(columns) - declared.keys()
                            or any(f['required'] and f['column'] not in columns for f in fields)):
                        raise ResultReadError(f'{path}: missing required or unknown CSV columns')
                if expected is not None and tuple(columns) != expected:
                    raise ResultReadError(
                        f"{path}: unsupported CSV header. Expected {expected!r}; got {tuple(columns)!r}."
                    )
                rows = []
                for values in reader:
                    if len(values) != len(columns) or any("\0" in value for value in values):
                        raise ResultReadError(
                            f"{path}: invalid record at line {reader.line_num}; "
                            f"expected {len(columns)} fields without NUL, got {len(values)}."
                        )
                    rows.append(MappingProxyType(dict(zip(columns, values, strict=True))))
        except (OSError, UnicodeError, csv.Error) as error:
            raise ResultReadError(f"Cannot read CSV report {path}: {error}") from error
        report = CsvReport(path, tuple(columns), tuple(rows))
        if fields is None:
            self._csv_cache[relative] = report
        return report

    def read_summary(self) -> str:
        """Return summary.txt verbatim as text; no inferred network metrics."""
        if self._summary is not None:
            return self._summary
        path = self._path("summary.txt")
        try:
            with path.open("r", encoding="utf-8", newline="") as file:
                text = file.read()
            if not text.strip() or "\0" in text:
                raise ResultReadError(f"{path}: summary is empty or contains NUL.")
        except (OSError, UnicodeError) as error:
            raise ResultReadError(f"Cannot read summary {path}: {error}") from error
        self._summary = text
        return text

    def node_device_reports(self) -> tuple[str, ...]:
        """List immediate per-node device reports. A missing optional nodes/ is empty."""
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
            self._node_reports = tuple(
                f"nodes/{path.name}" for path in paths
                if re.fullmatch(r"devices_node_[0-9]+\.csv", path.name)
            )
            return self._node_reports
        except OSError as error:
            raise ResultReadError(f"Cannot list node reports: {error}") from error
