"""Attachment path resolution, metadata computation and limit checks."""

from __future__ import annotations

import hashlib
import mimetypes
import os
import stat
from dataclasses import dataclass

_CHUNK_SIZE = 1024 * 1024


class AttachmentError(Exception):
    """Raised when one or more attachment paths are invalid."""


@dataclass
class Attachment:
    path: str
    name: str
    size: int
    sha256: str
    content_type: str


def _normalize_roots(allowed_roots: list[str] | None, errors: list[str]) -> list[str]:
    if allowed_roots is None:
        return []
    if not isinstance(allowed_roots, (list, tuple)):
        raise AttachmentError("allowed_roots must be a list of paths")
    roots: list[str] = []
    for index, root in enumerate(allowed_roots):
        if not isinstance(root, str) or not root.strip():
            errors.append(f"allowed_roots[{index}]: must be a non-empty string")
            continue
        if not os.path.isabs(root):
            errors.append(f"allowed_roots[{index}]: must be an absolute path: {root}")
            continue
        roots.append(os.path.realpath(root))
    return roots


def _within_root(real_path: str, root: str) -> bool:
    candidate = os.path.normcase(real_path)
    normalized_root = os.path.normcase(root)
    try:
        common = os.path.commonpath([candidate, normalized_root])
    except ValueError:
        return False
    return common == normalized_root


def _hash_file(real_path: str) -> str:
    digest = hashlib.sha256()
    with open(real_path, "rb") as handle:
        while True:
            chunk = handle.read(_CHUNK_SIZE)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def resolve_attachments(
    paths: list[str],
    allowed_roots: list[str] | None = None,
) -> list[Attachment]:
    """Resolve absolute attachment paths to validated metadata records."""
    if not isinstance(paths, (list, tuple)):
        raise AttachmentError("attachment paths must be a list of strings")
    errors: list[str] = []
    roots = _normalize_roots(allowed_roots, errors)

    attachments: list[Attachment] = []
    seen_names: set[str] = set()

    for raw in paths:
        if not isinstance(raw, str) or not raw.strip():
            errors.append("attachment path must be a non-empty string")
            continue
        if not os.path.isabs(raw):
            errors.append(f"attachment path must be absolute: {raw}")
            continue

        real_path = os.path.realpath(raw)
        if roots and not any(_within_root(real_path, root) for root in roots):
            errors.append(
                f"attachment path is outside allowed roots: {raw} (resolved to {real_path})"
            )
            continue

        try:
            info = os.stat(real_path)
        except FileNotFoundError:
            errors.append(f"attachment file not found: {raw}")
            continue
        except OSError as exc:
            errors.append(f"cannot access attachment {raw}: {type(exc).__name__}")
            continue
        if not stat.S_ISREG(info.st_mode):
            if stat.S_ISDIR(info.st_mode):
                errors.append(f"attachment is a directory, not a regular file: {raw}")
            else:
                errors.append(f"attachment is not a regular file: {raw}")
            continue

        name = os.path.basename(real_path)
        if name in seen_names:
            errors.append(f"duplicate attachment basename: {name}")
            continue

        try:
            sha256 = _hash_file(real_path)
        except OSError as exc:
            errors.append(f"cannot read attachment {raw}: {type(exc).__name__}")
            continue
        seen_names.add(name)

        content_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
        attachments.append(
            Attachment(
                path=real_path,
                name=name,
                size=info.st_size,
                sha256=sha256,
                content_type=content_type,
            )
        )

    if errors:
        raise AttachmentError("; ".join(sorted(errors)))
    return attachments


def check_limits(
    attachments: list[Attachment],
    max_file_bytes: int,
    max_total_bytes: int,
) -> list[str]:
    """Return human-readable errors for attachments exceeding byte limits."""
    errors: list[str] = []
    total = 0
    for attachment in attachments:
        total += attachment.size
        if attachment.size > max_file_bytes:
            errors.append(
                f"attachment '{attachment.name}' is {attachment.size} bytes, "
                f"exceeds per-file limit of {max_file_bytes} bytes"
            )
    if total > max_total_bytes:
        errors.append(
            f"attachments total {total} bytes, exceeds total limit of "
            f"{max_total_bytes} bytes"
        )
    return errors
