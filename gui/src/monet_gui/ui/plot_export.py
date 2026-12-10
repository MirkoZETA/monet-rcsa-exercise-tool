"""Save existing scientific artists at the current figure size and layout."""
import os
from pathlib import Path
import tempfile

from matplotlib import rc_context


FORMATS = ('svg', 'pdf', 'png')


class ExportDestinationExists(FileExistsError):
    """The destination already exists during no-clobber publication."""


def save_plot(figure, path, fmt, *, overwrite=False, dpi=300, before_publish=None):
    """Freeze only layout execution; savefig owns/restores its DPI/canvas context.

    Stage complete output beside the target. A new file is published without
    replacement; an existing file is replaced only with explicit authorization.
    Return a cleanup warning if the destination was published.
    """
    path = Path(path)
    if fmt not in FORMATS:
        raise ValueError('Unsupported plot format.')
    if path.exists() and not overwrite:
        raise ExportDestinationExists(str(path))
    temporary = None
    primary = None
    warning = None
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
