"""Upload validation: names, sizes, archives and traversal."""

from __future__ import annotations

import hashlib
import io
import zipfile

import pytest
from starlette.datastructures import Headers, UploadFile

from backend.core.files import (
    FileValidationError,
    inspect_archive,
    sanitize_filename,
    save_upload,
    validate_upload_name,
)
from backend.parsers.service import parse_bytes


def _upload(content: bytes, filename: str = "agent.log") -> UploadFile:
    return UploadFile(
        file=io.BytesIO(content),
        filename=filename,
        headers=Headers({"content-type": "text/plain"}),
    )


def _zip(entries: dict[str, bytes], *, symlink: str | None = None) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, payload in entries.items():
            archive.writestr(name, payload)
        if symlink:
            info = zipfile.ZipInfo(symlink)
            info.external_attr = 0o120777 << 16
            archive.writestr(info, "/etc/passwd")
    return buffer.getvalue()


def test_sanitize_filename_strips_directories_and_control_chars():
    assert sanitize_filename("../../etc/passwd") == "passwd"
    assert sanitize_filename("..\\..\\agent.log") == "agent.log"
    assert sanitize_filename("agent\x00.log") == "agent.log"
    with pytest.raises(FileValidationError):
        sanitize_filename("../")


def test_validate_upload_name_enforces_extension():
    assert validate_upload_name("Agent.LOG") == "Agent.LOG"
    with pytest.raises(FileValidationError) as excinfo:
        validate_upload_name("payload.exe")
    assert excinfo.value.status_code == 415


async def test_save_upload_streams_and_hashes(tmp_path):
    content = b"2024-05-01T10:00:00Z INFO hello"
    destination = tmp_path / "nested" / "agent.log"
    size, digest = await save_upload(_upload(content), destination, max_bytes=1024)
    assert size == len(content)
    assert digest == hashlib.sha256(content).hexdigest()
    assert destination.read_bytes() == content


async def test_save_upload_rejects_oversized_file_and_removes_partial(tmp_path):
    destination = tmp_path / "big.log"
    with pytest.raises(FileValidationError) as excinfo:
        await save_upload(_upload(b"x" * 2048), destination, max_bytes=1024)
    assert excinfo.value.status_code == 413
    assert not destination.exists()


def test_archive_accepts_valid_members():
    members = inspect_archive(
        _zip({"a.log": b"hello", "b.txt": b"world"}),
        max_uncompressed_bytes=1024,
        max_compression_ratio=100,
    )
    assert [member.name for member in members] == ["a.log", "b.txt"]


@pytest.mark.parametrize("name", ["../evil.log", "/etc/passwd", "a/../../b.log"])
def test_archive_rejects_path_traversal(name):
    with pytest.raises(FileValidationError):
        inspect_archive(
            _zip({name: b"x"}),
            max_uncompressed_bytes=1024,
            max_compression_ratio=100,
        )


def test_archive_rejects_nested_zip():
    with pytest.raises(FileValidationError):
        inspect_archive(
            _zip({"inner.zip": b"PK\x03\x04"}),
            max_uncompressed_bytes=1024,
            max_compression_ratio=100,
        )


def test_archive_rejects_symlinks():
    with pytest.raises(FileValidationError):
        inspect_archive(
            _zip({"ok.log": b"x"}, symlink="link.log"),
            max_uncompressed_bytes=1024,
            max_compression_ratio=100,
        )


def test_archive_rejects_compression_bombs():
    payload = _zip({"zeros.log": b"\x00" * 500_000})
    with pytest.raises(FileValidationError):
        inspect_archive(
            payload,
            max_uncompressed_bytes=10_000_000,
            max_compression_ratio=10,
        )


def test_archive_rejects_too_many_entries():
    with pytest.raises(FileValidationError):
        inspect_archive(
            _zip({f"{index}.log": b"x" for index in range(5)}),
            max_uncompressed_bytes=1024,
            max_compression_ratio=100,
            max_entries=3,
        )


def test_archive_rejects_empty_and_invalid():
    with pytest.raises(FileValidationError):
        inspect_archive(b"not a zip", max_uncompressed_bytes=1024, max_compression_ratio=100)
    with pytest.raises(FileValidationError):
        inspect_archive(
            _zip({"empty.log": b""}),
            max_uncompressed_bytes=1024,
            max_compression_ratio=100,
        )


def test_parse_bytes_propagates_archive_validation():
    with pytest.raises(FileValidationError):
        parse_bytes(
            _zip({"../evil.log": b"x"}),
            "bundle.zip",
            max_uncompressed_bytes=1024,
            max_compression_ratio=100,
        )
