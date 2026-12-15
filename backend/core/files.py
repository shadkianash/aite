"""Upload validation and safe file handling.

Uploaded files are untrusted data. Names are sanitized, extensions are
allow-listed, sizes are enforced while streaming and archives are inspected
before any byte is read from them.
"""

from __future__ import annotations

import hashlib
import io
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fastapi import UploadFile

ALLOWED_EXTENSIONS = frozenset({".log", ".txt", ".csv", ".json", ".jsonl", ".xml", ".zip"})

CHUNK_SIZE = 1024 * 1024
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


class FileValidationError(Exception):
    """A client-visible validation failure with an HTTP status code."""

    def __init__(self, message: str, *, status_code: int = 422) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def sanitize_filename(name: str) -> str:
    """Return a safe basename: no directories, no control characters."""
    candidate = name.replace("\\", "/").split("/")[-1].strip()
    candidate = _CONTROL_CHARS.sub("", candidate)
    candidate = candidate.lstrip(".")
    if not candidate:
        raise FileValidationError("Nombre de archivo inválido.", status_code=422)
    if len(candidate) > 200:
        stem, dot, suffix = candidate.rpartition(".")
        if dot and len(suffix) <= 20:
            candidate = stem[: 200 - len(suffix) - 1] + "." + suffix
        else:
            candidate = candidate[:200]
    return candidate


def validate_upload_name(name: str) -> str:
    safe = sanitize_filename(name)
    extension = Path(safe).suffix.lower()
    if extension not in ALLOWED_EXTENSIONS:
        allowed = ", ".join(sorted(ALLOWED_EXTENSIONS))
        raise FileValidationError(
            f"Extensión no permitida para {safe}. Formatos aceptados: {allowed}.",
            status_code=415,
        )
    return safe


async def save_upload(upload: UploadFile, destination: Path, *, max_bytes: int) -> tuple[int, str]:
    """Stream an upload to disk, enforcing ``max_bytes``.

    Returns ``(size, sha256)``. Partial files are removed on any failure.
    """
    destination.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    size = 0
    try:
        with destination.open("wb") as handle:
            while chunk := await upload.read(CHUNK_SIZE):
                size += len(chunk)
                if size > max_bytes:
                    raise FileValidationError(
                        f"El archivo supera el máximo de {max_bytes} bytes.", status_code=413
                    )
                digest.update(chunk)
                handle.write(chunk)
    except BaseException:
        destination.unlink(missing_ok=True)
        raise
    finally:
        await upload.close()
    return size, digest.hexdigest()


@dataclass(frozen=True, slots=True)
class ArchiveMember:
    name: str
    data: bytes


def _reject(message: str) -> FileValidationError:
    return FileValidationError(message, status_code=422)


def _validate_member_name(name: str) -> None:
    normalized = name.replace("\\", "/")
    path = PurePosixPath(normalized)
    if path.is_absolute() or normalized.startswith("/"):
        raise _reject(f"Ruta absoluta dentro del ZIP: {name}.")
    parts = path.parts
    if any(part in {"..", ""} for part in parts):
        raise _reject(f"Ruta no permitida dentro del ZIP: {name}.")
    if PurePosixPath(normalized).suffix.lower() not in ALLOWED_EXTENSIONS:
        raise _reject(f"Tipo de archivo no permitido dentro del ZIP: {name}.")
    if PurePosixPath(normalized).suffix.lower() == ".zip":
        raise _reject("Los ZIP anidados no están permitidos.")


def inspect_archive(
    data: bytes,
    *,
    max_uncompressed_bytes: int,
    max_compression_ratio: int,
    max_entries: int = 100,
) -> list[ArchiveMember]:
    """Validate and read a ZIP archive without extracting it to disk."""
    if not zipfile.is_zipfile(io.BytesIO(data)):
        raise _reject("El archivo no es un ZIP válido.")
    members: list[ArchiveMember] = []
    seen: set[str] = set()
    total_uncompressed = 0
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        infos = archive.infolist()
        if len(infos) > max_entries:
            raise _reject(f"El ZIP supera el máximo de {max_entries} entradas.")
        for info in infos:
            if info.is_dir():
                continue
            _validate_member_name(info.filename)
            if info.filename in seen:
                raise _reject(f"Entrada duplicada en el ZIP: {info.filename}.")
            seen.add(info.filename)
            if info.flag_bits & 0x1:
                raise _reject("El ZIP contiene entradas cifradas.")
            mode = (info.external_attr >> 16) & 0o170000
            if mode == 0o120000:
                raise _reject("El ZIP contiene enlaces simbólicos.")
            if info.file_size == 0:
                raise _reject(f"Entrada vacía en el ZIP: {info.filename}.")
            total_uncompressed += info.file_size
            if total_uncompressed > max_uncompressed_bytes:
                raise _reject("El ZIP excede el tamaño descomprimido permitido.")
            if info.file_size and not info.compress_size:
                raise _reject(f"Entrada con compresión inválida: {info.filename}.")
            if info.compress_size and info.file_size / info.compress_size > max_compression_ratio:
                raise _reject(f"Posible ZIP bomb en {info.filename}.")
            payload = archive.read(info)
            if len(payload) > info.file_size:
                raise _reject(f"Tamaño inconsistente en {info.filename}.")
            members.append(ArchiveMember(name=info.filename, data=payload))
    if not members:
        raise _reject("El ZIP no contiene archivos permitidos.")
    if len(data) and total_uncompressed / len(data) > max_compression_ratio:
        raise _reject("Posible ZIP bomb: ratio de compresión excesivo.")
    return members


def read_archive_member(
    data: bytes,
    member_name: str,
    *,
    max_bytes: int,
    max_compression_ratio: int,
) -> bytes:
    """Read one validated member from a ZIP already stored on disk."""
    if not zipfile.is_zipfile(io.BytesIO(data)):
        raise _reject("El archivo no es un ZIP válido.")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            try:
                info = archive.getinfo(member_name)
            except KeyError:
                raise FileValidationError(
                    "El archivo solicitado no existe dentro del ZIP.", status_code=404
                ) from None
            if info.is_dir():
                raise _reject("La entrada solicitada es un directorio.")
            _validate_member_name(info.filename)
            if info.flag_bits & 0x1:
                raise _reject("El ZIP contiene entradas cifradas.")
            mode = (info.external_attr >> 16) & 0o170000
            if mode == 0o120000:
                raise _reject("El ZIP contiene enlaces simbólicos.")
            if info.file_size == 0:
                raise _reject("La entrada del ZIP está vacía.")
            if info.file_size > max_bytes:
                raise FileValidationError(
                    "El archivo solicitado supera el tamaño máximo permitido.",
                    status_code=413,
                )
            if info.compress_size and info.file_size / info.compress_size > max_compression_ratio:
                raise _reject("Posible ZIP bomb en la entrada solicitada.")
            payload = archive.read(info)
            if len(payload) != info.file_size:
                raise _reject("Tamaño inconsistente en la entrada solicitada.")
            return payload
    except zipfile.BadZipFile as exc:
        raise _reject("El archivo no es un ZIP válido.") from exc
