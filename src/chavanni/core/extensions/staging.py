"""Durable staging of statement bytes for manual uploads and extensions (#204/#2)."""

from __future__ import annotations

import hashlib
import os
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from chavanni.core.config import Config
from chavanni.core.db.connect import write_tx
from chavanni.core.permissions import PRIVATE_FILE_MODE, ensure_private_dir, harden_permissions

STAGED_DIRNAME = "staged"


class StagingError(RuntimeError):
    """The file could not be staged durably (disk full, permissions, unreadable)."""


@dataclass(frozen=True, slots=True)
class StagedFile:
    sha256: str
    filename: str
    byte_size: int
    content_type: str
    rel_path: str

    @property
    def path(self) -> str:
        return self.rel_path


def staging_dir(config: Config) -> Path:
    return config.data_dir / STAGED_DIRNAME


def sha256_hex(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _write_atomic_private(path: Path, raw: bytes) -> None:
    ensure_private_dir(path.parent)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
    try:
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, PRIVATE_FILE_MODE)
        try:
            view = memoryview(raw)
            written = 0
            while written < len(view):
                written += os.write(fd, view[written:])
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp, path)
        try:
            dir_fd = os.open(str(path.parent), os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except OSError:
            pass
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def store_staged_bytes(
    config: Config,
    raw: bytes,
    filename: str,
    *,
    content_type: str = "",
) -> StagedFile:
    """Write the original bytes durably before any receipt is returned.

    The file is written with fsync and renamed into place under `imports/staged/<sha256>`, so a
    crash cannot leave a receipt whose bytes were never saved. Disk-full and permission errors are
    reported as `StagingError` with a readable message.
    """
    sha = sha256_hex(raw)
    rel = f"{STAGED_DIRNAME}/{sha}"
    dest = config.data_dir / rel
    clean_name = " ".join(str(filename or "upload.dat").split())[:255] or "upload.dat"
    try:
        if dest.is_symlink():
            raise StagingError("The staging file path is a symbolic link; refusing to write it.")
        if not dest.exists() or dest.read_bytes() != raw:
            _write_atomic_private(dest, raw)
    except OSError as exc:
        reason = "disk is full" if getattr(exc, "errno", None) == 28 else str(exc)
        raise StagingError(
            f"Could not save the uploaded file durably ({reason}). Free some disk space or fix "
            "the data folder permissions and try again."
        ) from exc
    return StagedFile(
        sha256=sha,
        filename=clean_name,
        byte_size=len(raw),
        content_type=content_type or "",
        rel_path=rel,
    )


def record_staged_file(conn: sqlite3.Connection, staged: StagedFile) -> None:
    now = datetime.now(UTC).isoformat()
    with write_tx(conn):
        conn.execute(
            """
            INSERT INTO ext_staged_files (sha256, filename, byte_size, content_type, path, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(sha256) DO UPDATE SET
                filename = excluded.filename,
                byte_size = excluded.byte_size,
                content_type = excluded.content_type,
                path = excluded.path
            """,
            (
                staged.sha256,
                staged.filename,
                staged.byte_size,
                staged.content_type,
                staged.rel_path,
                now,
            ),
        )


def read_staged_bytes(config: Config, sha256: str, rel_path: str | None = None) -> bytes:
    rel = rel_path or f"{STAGED_DIRNAME}/{sha256}"
    path = config.data_dir / rel
    if path.is_symlink():
        raise StagingError("The staged file is a symbolic link; refusing to read it.")
    if not path.is_file():
        raise StagingError(
            "The staged file is no longer on disk. Upload it again or ask the producer to resend it."
        )
    raw = path.read_bytes()
    if sha256_hex(raw) != sha256:
        raise StagingError("The staged file has changed since it was received (hash differs).")
    return raw


def staged_file_row(conn: sqlite3.Connection, sha256: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM ext_staged_files WHERE sha256 = ?", (sha256,)).fetchone()


def store_import_bytes(config: Config, sha256: str, raw_bytes: bytes) -> bool:
    """Save the raw statement before (or independently of) the import transaction.

    Writes atomically with fsync so a crash cannot leave a committed import whose file is missing.
    Called before the commit transaction; the commit itself then never needs the file on disk.
    Returns True when this call wrote a new file (a refused commit can then remove its orphan).
    """
    dest = config.imports_dir / sha256
    if dest.is_symlink():
        raise StagingError("The saved statement path is a symbolic link; refusing to write it.")
    if dest.exists():
        try:
            if sha256_hex(dest.read_bytes()) == sha256:
                return False
        except OSError as exc:
            raise StagingError(f"Could not read the saved statement ({exc}).") from exc
    try:
        _write_atomic_private(dest, raw_bytes)
        harden_permissions(config.imports_dir)
    except OSError as exc:
        reason = "disk is full" if getattr(exc, "errno", None) == 28 else str(exc)
        raise StagingError(
            f"Could not save the statement file ({reason}). Free some disk space and try again."
        ) from exc
    return True


def remove_orphan_import_bytes(conn: sqlite3.Connection, config: Config, sha256: str) -> None:
    """Remove a raw statement file created by a commit that was refused and has no import row."""
    exists = conn.execute(
        "SELECT 1 FROM import_files WHERE sha256 = ? LIMIT 1", (sha256,)
    ).fetchone()
    if exists is not None:
        return
    path = config.imports_dir / sha256
    try:
        if path.is_file() and not path.is_symlink():
            path.unlink()
    except OSError:
        pass


def file_exists_for_sha(config: Config, sha256: str) -> bool:
    path = config.imports_dir / sha256
    return path.is_file() and not path.is_symlink()


def staged_file_exists(config: Config, sha256: str) -> bool:
    path = staging_dir(config) / sha256
    return path.is_file() and not path.is_symlink()


def delete_staged(config: Config, sha256: str) -> None:
    path = staging_dir(config) / sha256
    try:
        if path.is_file() and not path.is_symlink():
            path.unlink()
    except OSError:
        pass


def cleanup_staged_row(conn: sqlite3.Connection, sha256: str) -> None:
    with write_tx(conn):
        conn.execute("DELETE FROM ext_staged_files WHERE sha256 = ?", (sha256,))


def staged_bytes_text(config: Config, sha256: str, rel_path: str | None = None) -> str | None:
    """Text of a staged source document, for word-for-word evidence verification."""
    try:
        raw = read_staged_bytes(config, sha256, rel_path)
        return raw.decode("utf-8", errors="replace")
    except (StagingError, OSError):
        return None


def staging_usage(conn: sqlite3.Connection, extension_id: str) -> dict[str, Any]:
    """Counters used for per-extension limits."""
    day_ago = (
        datetime.now(UTC).isoformat()
    )
    _ = day_ago
    return {
        "pending": int(
            conn.execute(
                "SELECT count(*) FROM review_items WHERE origin = 'extension' AND extension_id = ? "
                "AND status IN ('needs_review', 'needs_info', 'failed', 'recovery')",
                (extension_id,),
            ).fetchone()[0]
        )
    }
