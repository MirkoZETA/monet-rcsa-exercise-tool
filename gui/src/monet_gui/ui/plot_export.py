"""Save existing scientific artists at the current figure size and layout."""
import os
from pathlib import Path
import tempfile

from matplotlib import rc_context


FILTERS = 'SVG (*.svg);;PDF (*.pdf);;PNG (*.png)'
FORMATS = ('svg', 'pdf', 'png')


def export_path(filename, selected_filter='SVG (*.svg)'):
    path = Path(filename)
    suffix = path.suffix.lower().lstrip('.')
    if not suffix:
        suffix = next((fmt for fmt in FORMATS if selected_filter.startswith(fmt.upper())), 'svg')
        path = path.with_suffix('.'+suffix)
    if suffix not in FORMATS:
        raise ValueError('Choose an SVG, PDF or PNG filename.')
    return path, suffix


def save_plot(figure, path, fmt, *, overwrite=False, dpi=300, before_publish=None):
    """Freeze only layout execution; savefig owns/restores its DPI/canvas context.

    Stage complete output beside the target. A new file is published without
    replacement; an existing file is replaced only with explicit authorization.
    """
    path = Path(path)
    if fmt not in FORMATS:
        raise ValueError('Unsupported plot format.')
    if path.exists() and not overwrite:
        raise FileExistsError(str(path))
    temporary = None
    engine = figure.get_layout_engine()
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.monet-plot-', delete=False) as stream:
            temporary = Path(stream.name)
            figure.set_layout_engine('none')
            try:
                with rc_context({'savefig.bbox': None}):
                    figure.savefig(stream, format=fmt, dpi=dpi, bbox_inches=None,
                                   backend='agg' if fmt == 'png' else fmt)
            finally:
                figure.set_layout_engine(engine)
        if before_publish is not None:
            before_publish()
        if overwrite:
            os.replace(temporary, path)
        else:
            os.link(temporary, path)  # Atomic no-clobber publication, including races.
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
