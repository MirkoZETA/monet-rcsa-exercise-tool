"""Qt-free local contracts. Activation/rollback require explicit caller decisions."""
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import tempfile
import uuid
import errno
import threading
from monet_gui.backend_contract import BackendContract, ContractError, load_contract, local_contract_path, parse_contract

_MUTATION_THREAD_LOCK = threading.Lock()

def active_contract_path():
    if sys.platform=='win32':
        base=os.environ.get('LOCALAPPDATA')
        if not base: raise ContractError('Windows LOCALAPPDATA is unavailable.')
        root=Path(base)
    elif sys.platform=='darwin': root=Path.home()/'Library/Application Support'
    else: root=Path(os.environ.get('XDG_DATA_HOME',str(Path.home()/'.local/share')))
    if not root.is_absolute(): raise ContractError('Application data path must be absolute.')
    destination=(root/'MONet GUI/contracts/active.json').resolve()
    protected=Path(sys.executable).resolve().parent if getattr(sys,'frozen',False) else Path(__file__).resolve().parents[3]
    if destination.is_relative_to(protected): raise ContractError('Active contract must be outside the application installation.')
    return destination


def _load_active_contract():
    path=active_contract_path()
    if not path.exists():
        initial, _ = _snapshot(local_contract_path())  # Publish the exact validated bundle bytes.
        path.parent.mkdir(parents=True,exist_ok=True)
        with _mutation(path.parent):
            temporary = _stage(initial, path.parent)
            try:
                try: os.link(temporary,path)  # Atomic no-clobber first-install initialization.
                except FileExistsError: pass
            except OSError as error: raise ContractError(f'Cannot initialize active contract: {error}') from error
            finally:
                _discard(temporary)
    return load_contract(path, require_topology=True)  # Invalid active files need explicit recovery.


def load_active_contract():
    try:
        return _load_active_contract()
    except OSError as error:
        raise ContractError(f'Active contract storage unavailable: {error}') from error


@dataclass(frozen=True)
class ContractVersion:
    release: str
    image: str
    revision: str

    @classmethod
    def from_contract(cls, contract):
        return cls(contract.data['backend']['release'], contract.docker_image, contract.revision)


@dataclass(frozen=True)
class ContractChange:
    changed: bool
    active: ContractVersion
    previous: ContractVersion | None


def previous_contract_path():
    return active_contract_path().with_name('previous.json')


def previous_contract_info() -> ContractVersion | None:
    """Read-only recovery discovery; missing is None, invalid/unreadable is an error."""
    path = previous_contract_path()
    try:
        if not path.exists():
            return None
        return ContractVersion.from_contract(load_contract(path, require_topology=True))
    except OSError as error:
        raise ContractError(f'Previous contract storage unavailable: {error}') from error


def _snapshot(path):
    with path.open('rb') as stream:
        raw = stream.read(1024 * 1024 + 1)
    return raw, parse_contract(raw, source=str(path), require_topology=True)


def _stage(raw, directory):
    """Close and flush a private same-filesystem replacement before os.replace."""
    path = None
    try:
        with tempfile.NamedTemporaryFile(dir=directory, prefix='.contract-', suffix='.tmp', delete=False) as stream:
            path = Path(stream.name)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        return path
    except BaseException:
        if path is not None:
            _discard(path)
        raise


def _discard(path):
    # Cleanup must not turn a committed replacement into a reported failed write.
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def _acquire_file_lock(descriptor):
    """Acquire a non-blocking cross-process lock."""
    if os.name == 'nt':
        import msvcrt

        # Windows can lock beyond EOF. Writing to initialize byte zero first
        # would race a process that has already locked that range.
        os.lseek(descriptor, 0, os.SEEK_SET)
        msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _release_file_lock(descriptor):
    """Release the cross-process lock."""
    if os.name == 'nt':
        import msvcrt

        os.lseek(descriptor, 0, os.SEEK_SET)
        msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(descriptor, fcntl.LOCK_UN)


def _is_lock_contention(error):
    winerror = getattr(error, 'winerror', None)
    if winerror is not None:
        return winerror in {32, 33}  # Sharing or byte-range lock violation.
    return error.errno in {errno.EACCES, errno.EAGAIN, errno.EDEADLK}


@contextmanager
def _mutation(directory):
    lock = directory / '.activation.lock'
    recovery = directory / '.previous-recovery.json'

    if not _MUTATION_THREAD_LOCK.acquire(blocking=False):
        raise ContractError(
            'Contract storage is busy; another operation is in progress.'
        )

    descriptor = None
    locked = False

    try:
        descriptor = os.open(
            lock,
            os.O_CREAT | os.O_RDWR,
            0o600,
        )

        try:
            _acquire_file_lock(descriptor)
            locked = True
        except OSError as error:
            if _is_lock_contention(error):
                raise ContractError(
                    f'Contract storage is busy; another process is '
                    f'modifying it ({lock}).'
                ) from error
            raise

        if recovery.exists():
            raise ContractError(
                f'Interrupted contract operation: preserved backup at '
                f'{recovery}; inspect before updating.'
            )

        yield recovery

    finally:
        try:
            if descriptor is not None:
                try:
                    if locked:
                        _release_file_lock(descriptor)
                except OSError:
                    pass
                finally:
                    os.close(descriptor)
        finally:
            _MUTATION_THREAD_LOCK.release()


def _expect_revision(contract, expected, description):
    if not expected or contract.revision != expected:
        raise ContractError(f'{description} revision changed or was not supplied; reload before continuing.')


@dataclass(frozen=True)
class ContractRecovery:
    active_sha256: str | None
    previous_sha256: str | None
    replace_active: bool
    archive_previous: bool


def _recovery_snapshot(path):
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None, False
    try:
        parse_contract(raw, source=str(path), require_topology=True)
    except ContractError:
        return raw, True
    return raw, False


def inspect_contract_recovery() -> ContractRecovery | None:
    """Read-only discovery; unreadable files are errors, never replaceable guesses."""
    try:
        active, invalid_active = _recovery_snapshot(active_contract_path())
        previous, invalid_previous = _recovery_snapshot(previous_contract_path())
        if not (invalid_active or invalid_previous):
            return None
        digest = lambda raw: sha256(raw).hexdigest() if raw is not None else None
        return ContractRecovery(digest(active), digest(previous), invalid_active, invalid_previous)
    except OSError as error:
        raise ContractError(f'Cannot inspect stored contracts for recovery: {error}') from error


def recover_contract(plan: ContractRecovery, *, expected_revision: str) -> tuple[Path, ...]:
    """Explicit repair AFTER image preparation. Invalid originals get private backups.

    Replace invalid active with the independently validated bundle; archive invalid
    previous without advertising it as rollback. Valid records are never replaced
    here. Compare both byte fingerprints after image preparation, under the same
    lock/recovery protection as normal activation. No legacy interpretation.
    """
    if not isinstance(plan, ContractRecovery) or not (plan.replace_active or plan.archive_previous):
        raise ContractError('Select an invalid stored contract before recovery.')
    try:
        active, previous = active_contract_path(), previous_contract_path()
        with _mutation(active.parent) as recovery:
            if inspect_contract_recovery() != plan:
                raise ContractError('Stored contracts changed; retry startup before recovery.')
            candidate = load_contract(local_contract_path() if plan.replace_active else active, require_topology=True)
            _expect_revision(candidate, expected_revision, 'Recovery contract')
            raw = json.dumps(candidate.data, ensure_ascii=False, allow_nan=False).encode('utf-8')
            staged, backups = [], []
            previous_moved = False
            try:
                replacement = _stage(raw, active.parent) if plan.replace_active else None
                if replacement is not None:
                    staged.append(replacement)
                for path, invalid in ((active, plan.replace_active), (previous, plan.archive_previous)):
                    if invalid:
                        backup = path.with_name(f'{path.stem}.invalid-{uuid.uuid4().hex}.json')
                        temporary = _stage(path.read_bytes(), active.parent)
                        staged.append(temporary)
                        os.link(temporary, backup)  # Atomic publication; never clobber a backup.
                        backups.append(backup)
                if plan.archive_previous:
                    os.replace(previous, recovery)
                    previous_moved = True
                if replacement is not None:
                    os.replace(replacement, active)
            except OSError as error:
                if previous_moved:
                    try:
                        os.replace(recovery, previous)
                    except OSError as restore_error:
                        raise ContractError(f'Recovery failed; backup restoration failed: {restore_error}. '
                                            f'Preserved original at {recovery}; backups: {backups}.') from error
                raise
            finally:
                for path in staged:
                    _discard(path)
            # Do not announce success without validating the committed active file.
            _expect_revision(load_contract(active, require_topology=True), expected_revision, 'Recovered active contract')
            if previous_moved:
                recovery.unlink()  # Durable invalid-file backup remains, outside rollback.
            return tuple(backups)
    except OSError as error:
        raise ContractError(f'Contract recovery did not complete: {error}. '
                            'Original invalid-file backups, if created, have been preserved.') from error


def activate_contract(candidate: BackendContract, *, expected_revision: str,
                      expected_active_revision: str) -> ContractChange:
    """Activate only AFTER the caller has successfully prepared this candidate's image.

    No Docker check is performed here. Revalidate mutable input and both expected
    revisions. Ordinary failures restore the original previous file; double I/O
    failures retain a recovery copy and block further mutations for inspection.
    Never call automatically during detection. Existing in-memory snapshots stay intact.
    """
    try:
        raw = json.dumps(candidate.data, ensure_ascii=False, allow_nan=False).encode('utf-8')
        validated = parse_contract(raw, source='activation candidate', require_topology=True)
        _expect_revision(validated, expected_revision, 'Candidate')
        active = active_contract_path()
        previous = previous_contract_path()
        with _mutation(active.parent) as recovery:
            current_raw, current = _snapshot(active)
            _expect_revision(current, expected_active_revision, 'Active contract')
            old_previous = _snapshot(previous) if previous.exists() else None
            previous_info = ContractVersion.from_contract(old_previous[1]) if old_previous else None
            if validated.revision == current.revision:
                return ContractChange(False, ContractVersion.from_contract(current), previous_info)
            staged = []
            previous_replaced = False
            try:
                replacement = _stage(raw, active.parent)
                staged.append(replacement)
                backup = _stage(current_raw, active.parent)
                staged.append(backup)
                if old_previous:
                    saved_previous = _stage(old_previous[0], active.parent)
                    staged.append(saved_previous)
                    os.replace(saved_previous, recovery)
                os.replace(backup, previous)
                previous_replaced = True
                os.replace(replacement, active)  # Commit point: atomic, with all handles closed.
            except OSError as error:
                if previous_replaced:
                    try:
                        if old_previous:
                            os.replace(recovery, previous)
                        else:
                            previous.unlink()
                    except OSError as restore_error:
                        raise ContractError(
                            f'Activation failed; active unchanged. Backup restoration failed: {restore_error}. '
                            f'Preserved prior backup: {recovery if old_previous else previous}.') from error
                _discard(recovery)
                raise
            else:
                _discard(recovery)
            finally:
                for path in staged:
                    _discard(path)
            return ContractChange(True, ContractVersion.from_contract(validated), ContractVersion.from_contract(current))
    except (OSError, TypeError, ValueError, UnicodeError, RecursionError) as error:
        if isinstance(error, ContractError):
            raise
        raise ContractError(f'Cannot activate contract: {error}') from error


def rollback_contract(*, expected_revision: str, expected_active_revision: str) -> ContractChange:
    """Explicit offline restore. Keep previous.json unchanged, preventing implicit toggling.

    Startup checks the selected previous image before calling this.
    Missing/invalid previous contracts or preparation/replacement errors leave
    active.json unchanged. No image or result is touched.
    """
    try:
        active = active_contract_path()
        previous = previous_contract_path()
        with _mutation(active.parent):
            _, current = _snapshot(active)
            _expect_revision(current, expected_active_revision, 'Active contract')
            if not previous.exists():
                raise ContractError('No previous contract is available for rollback.')
            raw, saved = _snapshot(previous)
            _expect_revision(saved, expected_revision, 'Previous contract')
            info = ContractVersion.from_contract(saved)
            if saved.revision == current.revision:
                return ContractChange(False, info, info)
            replacement = _stage(raw, active.parent)
            try:
                os.replace(replacement, active)
            finally:
                _discard(replacement)
            return ContractChange(True, info, info)
    except OSError as error:
        raise ContractError(f'Cannot roll back contract: {error}') from error
