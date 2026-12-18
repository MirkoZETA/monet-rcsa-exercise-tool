"""Write complete exports beside their destination before atomic publication."""
import os
from pathlib import Path
import tempfile

from matplotlib import rc_context


FORMATS = ('svg', 'pdf', 'png')
EXPORT_SIZES = ((8, 5), (10, 6), (12, 7))
EXPORT_DPI = (150, 300, 600)


class ExportDestinationExists(FileExistsError):
    """The destination already exists during no-clobber publication."""


def save_plot(figure, path, fmt, *, overwrite=False, dpi=300, before_publish=None):
    """Freeze only layout execution; savefig owns/restores its DPI/canvas context."""
    if fmt not in FORMATS:
        raise ValueError('Unsupported plot format.')
    def write(stream):
        engine = figure.get_layout_engine()
        figure.set_layout_engine('none')
        try:
            with rc_context({'savefig.bbox': None}):
                figure.savefig(stream, format=fmt, dpi=dpi, bbox_inches=None,
                               backend='agg' if fmt == 'png' else fmt)
        finally:
            figure.set_layout_engine(engine)

    return save_export(write, path, overwrite=overwrite, before_publish=before_publish)


def save_export(write, path, *, overwrite=False, before_publish=None):
    """Stage complete output beside the target. Return a cleanup warning, if any."""
    path = Path(path)
    if path.exists() and not overwrite:
        raise ExportDestinationExists(str(path))
    temporary = None
    primary = None
    warning = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.monet-plot-', delete=False) as stream:
            temporary = Path(stream.name)
            write(stream)
        if before_publish is not None:
            before_publish()
        if overwrite:
            os.replace(temporary, path)
            temporary = None  # The staged file is now the destination.
        else:
            try:
                os.link(temporary, path)  # Atomic no-clobber publication, including races.
            except FileExistsError as error:
                raise ExportDestinationExists(str(error)) from error
    except BaseException as error:
        primary = error
        raise
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError as error:
                message = f'Could not remove temporary export file "{temporary}". {error}'
                if primary is None:
                    warning = message
                else:
                    primary.add_note(message)
    return warning
