"""Detached, fitted Network exports and pixel-exact viewport captures."""

from contextlib import contextmanager
from html import escape
from math import ceil

from PyQt6.QtCore import QFile, QIODevice, QMarginsF, QRect, QRectF, QSize, QSizeF, Qt
from PyQt6.QtGui import (
    QColor, QFont, QImage, QLinearGradient, QPageSize, QPainter, QPdfWriter, QPen,
    QTextDocument, QTextOption,
)
from PyQt6.QtSvg import QSvgGenerator

from monet_gui.ui.network_panel import TOPOLOGY_LEGEND_NOTE
from monet_gui.ui.plot_export import EXPORT_DPI, EXPORT_SIZES, FORMATS
from monet_gui.ui.theme import interface_size_factor


_LAYOUT_DPI = 96
_MAX_SIDE = 8192
_MAX_PIXELS = 32_000_000  # At most 128 MB for the 32-bit image, before encoding.
_MODES = {"topology": "Topology", "single": "Single Run", "compare": "Compare", "multi": "Multi-Run"}


def _check_pixels(size):
    width, height = size.width(), size.height()
    if not (0 < width <= _MAX_SIDE and 0 < height <= _MAX_SIDE and width * height <= _MAX_PIXELS):
        raise ValueError("The export dimensions are too large or unavailable. Choose a smaller size or resolution.")


def _set_density(image, x, y):
    image.setDotsPerMeterX(round(x / 0.0254))
    image.setDotsPerMeterY(round(y / 0.0254))


def _capture_viewport(viewport):
    ratio = viewport.devicePixelRatioF()
    _check_pixels(QSize(ceil(viewport.width() * ratio), ceil(viewport.height() * ratio)))
    # QWidget.grab includes visible viewport children at the widget's effective DPR.
    image = viewport.grab().toImage()
    if image.isNull():
        raise ValueError("The Network viewport could not be captured.")
    native_ratio = ratio / interface_size_factor()
    _set_density(image, viewport.logicalDpiX() * native_ratio, viewport.logicalDpiY() * native_ratio)
    return image


def _document(font, width, html, *, pixels=13):
    font = QFont(font)
    font.setPixelSize(pixels)
    doc = QTextDocument()
    doc.setDefaultFont(font)
    doc.setDocumentMargin(0)
    option = QTextOption()
    option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    doc.setDefaultTextOption(option)
    doc.setHtml(html)
    doc.setTextWidth(width)
    return doc


class _Legend:
    """Lay out the live scale and scientific captions beside the fitted map."""

    def __init__(self, panel, width):
        mode = panel.state.mode
        topology = panel.topology_resolver.from_token(panel.network_map.topology.identifier)
        legend = panel.floating_legend
        self.width = width
        self.inner_width = self.width - 28
        font = legend.font()
        title = f"{escape(topology.label)} · {_MODES[mode]}"
        self.heading = _document(font, self.inner_width, f"<b>{title}</b>", pixels=15)
        self.metric = (_document(font, self.inner_width, escape(legend.title.text()))
                       if mode != "topology" else None)
        self.samples = legend.scale_colors
        self.endpoints = (
            self._caption(font, legend.compact_minimum.text()),
            self._caption(font, legend.compact_maximum.text(), align="right"),
        ) if self.samples else ()
        runs = []
        for index, run in enumerate(panel.export_runs):
            appearance = panel.active_runs.appearance(run)
            role = ("Baseline: ", "Target: ")[index] if mode == "compare" else ""
            identity = escape(appearance.display_name)
            if appearance.display_name != run.run_id:
                identity += f" <span style='color:#586b7b'>({escape(run.run_id)})</span>"
            swatch = QColor(appearance.color).name()
            runs.append(f"<p style='margin:0 0 3px'><span style='color:{swatch}'>●</span> {role}{identity}</p>")
        self.runs = _document(font, self.inner_width, "".join(runs)) if runs else None
        note = TOPOLOGY_LEGEND_NOTE if mode == "topology" else legend.note.text()
        self.note = _document(font, self.inner_width, escape(note).replace("\n", "<br>"))
        self.height = 28 + self.heading.size().height() + 10 + self.note.size().height()
        if self.metric:
            self.height += self.metric.size().height() + 8
        if self.endpoints:
            self.height += 17 + max(doc.size().height() for doc in self.endpoints) + 10
        if self.runs:
            self.height += self.runs.size().height() + 10

    def _caption(self, font, text, *, align="left"):
        return _document(font, self.inner_width / 2 - 4, f'<div align="{align}">{escape(text)}</div>')

    @staticmethod
    def _draw_doc(painter, doc, x, y):
        painter.save()
        painter.translate(x, y)
        doc.drawContents(painter)
        painter.restore()
        return doc.size().height()

    def draw(self, painter, x, y):
        painter.setBrush(QColor("#f8fafc"))
        painter.setPen(QPen(QColor("#c9d1d9"), 1))
        painter.drawRoundedRect(QRectF(x, y, self.width, self.height), 7, 7)
        x, y = x + 14, y + 14
        y += self._draw_doc(painter, self.heading, x, y) + 10
        if self.metric:
            y += self._draw_doc(painter, self.metric, x, y) + 8
        if self.endpoints:
            gradient = QLinearGradient(x, y, x + self.inner_width, y)
            for index, color in enumerate(self.samples):
                gradient.setColorAt(index / (len(self.samples) - 1), QColor(color))
            painter.fillRect(QRectF(x, y, self.inner_width, 12), gradient)
            y += 17
            left, right = self.endpoints
            y += max(self._draw_doc(painter, left, x, y),
                     self._draw_doc(painter, right, x + self.inner_width / 2 + 4, y)) + 10
        if self.runs:
            y += self._draw_doc(painter, self.runs, x, y) + 10
        self._draw_doc(painter, self.note, x, y)


class _FullNetwork:
    def __init__(self, panel, inches, include_legend):
        self.size = QSize(*(dimension * _LAYOUT_DPI for dimension in inches))
        margin = 18
        self.legend = self._fit_legend(panel, margin) if include_legend else None
        self.legend_x = self.size.width() - margin - self.legend.width if self.legend else None
        map_width = self.legend_x - 2 * margin if self.legend else self.size.width() - 2 * margin
        self.map_rect = QRect(margin, margin, map_width, self.size.height() - 2 * margin)
        self.view = panel.network_map.detached_copy(self.map_rect.size())

    def _fit_legend(self, panel, margin):
        for fraction in (0.33, 0.4, 0.5):
            legend = _Legend(panel, round(self.size.width() * fraction))
            if legend.height <= self.size.height() - 2 * margin:
                return legend
        raise ValueError("The legend does not fit this size. Choose a larger Network Size or turn off Include Legend.")

    def draw(self, device):
        painter = QPainter()
        if not painter.begin(device):
            raise OSError("Qt could not start the Network export renderer.")
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
            painter.fillRect(QRectF(0, 0, self.size.width(), self.size.height()), Qt.GlobalColor.white)
            self.view.render(painter, QRectF(self.map_rect), self.view.viewport().rect())
            if self.legend:
                self.legend.draw(painter, self.legend_x, (self.size.height() - self.legend.height) / 2)
        finally:
            finished = painter.end()
        if not finished:
            raise OSError("Qt could not finish rendering the Network export.")


def _write_full(network, target, fmt, inches, pixels, dpi):
    if fmt == "png":
        image = QImage(pixels, QImage.Format.Format_RGB32)
        if image.isNull():
            raise OSError("There is not enough memory to create this Network image.")
        _set_density(image, dpi, dpi)
        image.setDevicePixelRatio(dpi / _LAYOUT_DPI)
        network.draw(image)
        if not image.save(target, "PNG"):
            raise OSError("Qt could not write the Network PNG.")
    elif fmt == "svg":
        svg = QSvgGenerator()
        svg.setOutputDevice(target)
        svg.setSize(network.size)
        svg.setViewBox(QRect(0, 0, network.size.width(), network.size.height()))
        svg.setResolution(_LAYOUT_DPI)
        svg.setTitle("MONet Network")
        network.draw(svg)
    else:
        pdf = QPdfWriter(target)
        pdf.setTitle("MONet Network")
        pdf.setResolution(_LAYOUT_DPI)
        pdf.setPageSize(QPageSize(QSizeF(*inches), QPageSize.Unit.Inch, "",
                                  QPageSize.SizeMatchPolicy.ExactMatch))
        pdf.setPageMargins(QMarginsF())
        network.draw(pdf)


@contextmanager
def prepare_network_export(panel, *, current_view, fmt, size, dpi, include_legend):
    """Prepare once per export attempt, including retries on destination collisions."""
    if current_view:
        if fmt != "png":
            raise ValueError("Current View supports PNG only.")
        capture = _capture_viewport(panel.network_map.viewport())
        network = None
    else:
        if fmt not in FORMATS or size not in EXPORT_SIZES:
            raise ValueError("Choose a valid Network Size and format.")
        pixels = None
        if fmt == "png":
            if dpi not in EXPORT_DPI:
                raise ValueError("Choose a valid resolution.")
            pixels = QSize(*(dimension * dpi for dimension in size))
            _check_pixels(pixels)
        network = _FullNetwork(panel, size, include_legend)

    def write(stream):
        target = QFile()
        if not target.open(stream.fileno(), QIODevice.OpenModeFlag.WriteOnly):
            raise OSError(target.errorString())
        try:
            if network is not None:
                _write_full(network, target, fmt, size, pixels, dpi)
            elif not capture.save(target, "PNG"):
                raise OSError("Qt could not write the Network PNG.")
            if not target.flush() or target.error() != QFile.FileError.NoError:
                raise OSError(target.errorString())
        finally:
            target.close()

    try:
        yield write
    finally:
        if network is not None:
            network.view.deleteLater()
