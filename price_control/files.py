"""Durable files for one import volume. Keys stay relative to the storage root."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from uuid import uuid4

MAX_ARTIFACT_BYTES = 64 * 1024 * 1024
ALLOWED_AREAS = frozenset({"raw", "staging", "tmp", "normalized", "results"})


class StorageError(OSError):
    pass


class Storage:
    def __init__(self, root: Path):
        self.root = Path(root)

    def resolve(self, key: str, *areas: str) -> Path:
        if not key or key.startswith(("/", "\\")) or ":" in key[:3]:
            raise ValueError("Ключ файла недопустим")
        parts = Path(key).parts
        if not parts or ".." in parts or parts[0] not in ALLOWED_AREAS:
            raise ValueError("Ключ файла недопустим")
        if areas and parts[0] not in areas:
            raise ValueError("Ключ файла вне разрешённой области")
        root = self.root.resolve()
        path = (root / key).resolve()
        if not path.is_relative_to(root):
            raise ValueError("Ключ файла недопустим")
        current = root
        for part in parts:
            current = current / part
            if current.is_symlink():
                raise ValueError("Символические ссылки запрещены")
        return path

    def write(self, key: str, data: bytes, *areas: str) -> None:
        path = self.resolve(key, *areas)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.parent / f".{path.name}.{uuid4().hex}.tmp"
        try:
            with temporary.open("wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
            _sync_directory(path.parent)
        finally:
            if temporary.exists():
                temporary.unlink(missing_ok=True)

    def read_checked(self, key: str, digest: str, size: int, *areas: str) -> bytes:
        if size < 0 or size > MAX_ARTIFACT_BYTES:
            raise ValueError("Недопустимый размер объекта")
        path = self.resolve(key, *areas)
        if not path.is_file() or path.is_symlink():
            raise ValueError("Объект не найден")
        data = path.read_bytes()
        if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("Контрольная сумма объекта не совпала")
        return data

    def delete_tree(self, key: str) -> None:
        path = self.resolve(key)
        if not path.exists():
            return
        if path.is_file():
            path.unlink()
            return
        for child in sorted(path.rglob("*"), reverse=True):
            if child.is_symlink() or child.is_file():
                child.unlink()
            elif child.is_dir():
                child.rmdir()
        path.rmdir()

    def save_raw(self, job_id, files: dict[str, tuple[str, bytes]]) -> dict:
        staging = f"staging/{job_id}"
        manifest_files = {}
        try:
            for kind, (filename, data) in files.items():
                key = f"{staging}/{kind}"
                self.write(key, data, "staging")
                manifest_files[kind] = _descriptor(key, filename, data)
            published = {}
            for kind, descriptor in manifest_files.items():
                data = self.read_checked(
                    descriptor["key"], descriptor["sha256"], descriptor["size"], "staging"
                )
                final_key = f"raw/{job_id}/{kind}"
                self.write(final_key, data, "raw")
                verified = self.read_checked(
                    final_key, descriptor["sha256"], descriptor["size"], "raw"
                )
                if verified != data:
                    raise StorageError("Сохранённый файл не совпал с принятым")
                published[kind] = _descriptor(final_key, descriptor["filename"], data)
            return {"version": 1, "files": published}
        except Exception:
            try:
                self.delete_tree(f"raw/{job_id}")
            except (ValueError, OSError):
                pass
            raise
        finally:
            try:
                self.delete_tree(staging)
            except (ValueError, OSError):
                pass


def _descriptor(key: str, filename: str, data: bytes) -> dict:
    safe_name = Path(filename).name or "upload"
    return {
        "key": key,
        "sha256": hashlib.sha256(data).hexdigest(),
        "size": len(data),
        "filename": safe_name,
        "suffix": Path(safe_name).suffix.lower(),
    }


def _sync_directory(directory: Path) -> None:
    try:
        fd = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def storage_writable(root: Path) -> bool:
    try:
        folder = root / "tmp"
        folder.mkdir(parents=True, exist_ok=True)
        probe = folder / ".health"
        probe.write_text("ok", encoding="ascii")
        probe.unlink()
        return True
    except OSError:
        return False
