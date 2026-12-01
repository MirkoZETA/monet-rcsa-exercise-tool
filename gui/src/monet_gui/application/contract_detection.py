"""Detection only. Blocking I/O is isolated here for a future worker invocation."""
from dataclasses import dataclass
from http.client import HTTPException
import socket
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, HTTPRedirectHandler, build_opener

from monet_gui.backend_contract import BackendContract, ContractError, UnsupportedSchemaError, parse_contract
from monet_gui.contract_storage import load_active_contract

MAX_BYTES = 1024 * 1024


@dataclass(frozen=True)
class RemoteContractSource:
    url: str | None = None  # No production default until the backend path is agreed.
    timeout: float = 5.0


@dataclass(frozen=True)
class ContractDetection:
    state: str
    current_release: str
    current_image: str
    current_revision: str
    candidate_release: str | None = None
    candidate_image: str | None = None
    candidate_revision: str | None = None
    schema_supported: bool | None = None
    message: str = ''


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # Require the configured final HTTPS endpoint, never a downgrade.


def _retrieve(source):
    if not isinstance(source.url,str): raise ValueError('Remote URL must be a string.')
    url = urlsplit(source.url)
    if (url.scheme != 'https' or not url.hostname or url.username is not None
            or url.password is not None or url.fragment or any(c.isspace() for c in source.url)):
        raise ValueError('Configure an absolute HTTPS URL without credentials or a fragment.')
    if type(source.timeout) not in (int, float) or not 0 < source.timeout <= 30:
        raise ValueError('Timeout must be greater than zero and at most 30 seconds.')
    deadline = time.monotonic() + source.timeout
    request = Request(source.url, headers={'Accept':'application/json', 'Accept-Encoding':'identity',
                                          'User-Agent':'MONet-GUI-Contract-Detection/1'})
    with build_opener(_NoRedirect()).open(request, timeout=source.timeout) as response:
        if response.status != 200:
            raise ValueError(f'Unexpected HTTP status: {response.status}')
        if response.headers.get('Content-Encoding', 'identity').lower() != 'identity':
            raise ValueError('Compressed contract responses are not supported.')
        length = response.headers.get('Content-Length')
        if length is not None and (int(length) < 0 or int(length) > MAX_BYTES):
            raise ContractError('Remote contract exceeds 1 MiB or declares an invalid length.')
        chunks, total = [], 0
        while True:
            if time.monotonic() >= deadline: raise TimeoutError('Contract retrieval deadline exceeded.')
            chunk = response.read1(min(65536, MAX_BYTES + 1 - total))
            if time.monotonic() >= deadline: raise TimeoutError('Contract retrieval deadline exceeded.')
            if not chunk: break
            total += len(chunk)
            if total > MAX_BYTES: raise ContractError('Remote contract exceeds 1 MiB.')
            chunks.append(chunk)
        if length is not None and total != int(length): raise ValueError('Incomplete contract response.')
        return b''.join(chunks)


def _retrieve_validated(source):
    return parse_contract(_retrieve(source), source='remote contract')


def retrieve_candidate(source: RemoteContractSource, *, expected_revision: str) -> BackendContract:
    """Re-fetch the selected revision, without storing it or preparing its image.

    Blocking I/O: a future GUI caller must use a worker. ContractError (including
    UnsupportedSchemaError) reports validation, transport or revision failures.
    """
    if not expected_revision:
        raise ContractError('The selected candidate revision is required.')
    try:
        candidate = _retrieve_validated(source)
    except (OSError, ValueError, HTTPException) as error:
        if isinstance(error, ContractError):
            raise
        raise ContractError(f'Cannot retrieve candidate contract: {error}') from error
    if candidate.revision != expected_revision:
        raise ContractError('Remote candidate changed since detection; check for updates again.')
    return candidate


def detect_contract_change(source=RemoteContractSource(), *, current: BackendContract | None = None):
    """Return immutable metadata; never activate/write a candidate or touch Docker.

    Local validation/storage errors propagate separately from remote outcomes. Pass
    a validated current snapshot from the GUI to avoid doing local bootstrap here.
    """
    current = current if current is not None else load_active_contract()
    base = dict(current_release=current.data['backend']['release'], current_image=current.docker_image,
                current_revision=current.revision)
    if not source.url:
        return ContractDetection('not_configured', **base)
    try:
        candidate = _retrieve_validated(source)
    except UnsupportedSchemaError as error:
        return ContractDetection('unsupported_schema', **base, schema_supported=False, message=str(error))
    except ContractError as error:
        return ContractDetection('invalid_remote_contract', **base, message=str(error))
    except HTTPError as error:
        return ContractDetection('retrieval_error', **base, message=f'HTTP {error.code}')
    except (URLError, TimeoutError, socket.timeout, ConnectionError) as error:
        return ContractDetection('network_unavailable', **base, message=str(error))
    except (OSError, ValueError, HTTPException) as error:
        return ContractDetection('retrieval_error', **base, message=str(error))
    return ContractDetection('no_update' if candidate.revision == base['current_revision'] else 'update_available',
                             **base, candidate_release=candidate.data['backend']['release'],
                             candidate_image=candidate.docker_image, candidate_revision=candidate.revision,
                             schema_supported=True)
