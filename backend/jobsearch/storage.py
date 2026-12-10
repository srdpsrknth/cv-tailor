"""Profile-scoped YAML documents with optimistic revisions and atomic replacement."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from glob import escape as glob_escape
from hashlib import sha256
import os
from pathlib import Path
import tempfile
from uuid import uuid4

import yaml
from yaml.nodes import MappingNode

from services.profile_store import ProfileStore, UnknownProfileError, validate_profile_id


class RevisionConflict(ValueError):
    """The document changed since the caller read it."""


class _DocumentLoader(yaml.SafeLoader):
    def construct_mapping(self, node: MappingNode, deep: bool = False) -> dict:
        if not isinstance(node, MappingNode):
            raise ValueError("Expected a YAML mapping.")
        mapping = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, str):
                raise ValueError("YAML document keys must be strings.")
            if key in mapping:
                raise ValueError("Duplicate key in YAML document.")
            mapping[key] = self.construct_object(value_node, deep=deep)
        return mapping


def profile_document_path(
    profile_id: str, filename: str, *, store: ProfileStore | str | Path | None = None
) -> Path:
    """Resolve a sidecar of an existing profile without creating the profile."""
    if Path(filename).name != filename or filename in {"", ".", ".."} or "\\" in filename:
        raise ValueError("Expected a plain profile document filename.")
    resolved_id = validate_profile_id(profile_id)
    if store is None:
        from config import Config

        store = ProfileStore.from_config(Config.from_env())
    elif not isinstance(store, ProfileStore):
        store = ProfileStore.at(store)
    if not store.exists(resolved_id):
        raise UnknownProfileError(store.unknown_message(resolved_id))
    # A store may itself be relocated with a symlink. Individual profile
    # directories must still resolve to their own slot under the profiles root.
    profiles_dir = store.profiles_dir.resolve()
    profile_dir = store.profile_dir(resolved_id).resolve()
    if profile_dir != profiles_dir / resolved_id:
        raise ValueError("The profile directory resolves outside its designated location.")
    return profile_dir / filename


def _current_bytes(path: Path) -> bytes | None:
    if path.is_symlink():
        raise ValueError("Profile documents cannot be symbolic links.")
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _revision(data: bytes | None) -> str | None:
    return sha256(data).hexdigest() if data is not None else None


def read_yaml(path: Path) -> tuple[object | None, str | None]:
    """Return parsed content and its original byte revision."""
    raw = _current_bytes(path)
    if raw is None:
        return None, None
    try:
        return yaml.load(raw, Loader=_DocumentLoader), _revision(raw)
    except (yaml.YAMLError, UnicodeError, RecursionError, ValueError):
        raise ValueError("The profile document contains invalid YAML.") from None


@contextmanager
def _write_lock(path: Path) -> Iterator[None]:
    # Keep one lock file for the document so all writers lock the same inode.
    # The operating system releases the lock even if a writer exits abruptly.
    lock_path = path.with_name(f".{path.name}.lock")
    if lock_path.is_symlink():
        raise ValueError("Profile document locks cannot be symbolic links.")
    with lock_path.open("a+b") as handle:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        # Closing the descriptor releases the lock on both platforms.
        yield


def _atomic_write(path: Path, data: bytes) -> None:
    handle = tempfile.NamedTemporaryFile(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False
    )
    temporary = Path(handle.name)
    try:
        with handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


#: Backups kept per document. The store syncs through OneDrive, so they must not grow without limit.
MAX_BACKUPS = 10


def _prune_backups(path: Path) -> None:
    """Delete all but the newest :data:`MAX_BACKUPS` backups of ``path`` (names sort by time)."""
    backups = sorted(path.parent.glob(f"{glob_escape(path.name)}.*.bak"), key=lambda item: item.name)
    for old in backups[: max(0, len(backups) - MAX_BACKUPS)]:
        try:
            old.unlink()
        except OSError:
            pass  # A locked or vanished backup is left for the next save.


def save_yaml(
    path: Path, data: dict, *, expected_revision: str | None
) -> tuple[str, Path | None]:
    """Back up and replace a document if its byte revision still matches."""
    intended = yaml.safe_dump(data, sort_keys=False, allow_unicode=True).encode("utf-8")
    new_revision = sha256(intended).hexdigest()
    with _write_lock(path):
        original = _current_bytes(path)
        if _revision(original) != expected_revision:
            raise RevisionConflict("The profile document changed. Reload it and review the edit.")
        if original == intended:
            return new_revision, None

        backup = None
        if original is not None:
            timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
            backup = path.with_name(f"{path.name}.{timestamp}.{uuid4().hex[:8]}.bak")
            _atomic_write(backup, original)
        _atomic_write(path, intended)
        _prune_backups(path)
        return new_revision, backup
