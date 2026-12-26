"""Atomic, secret-free user data backup/restore and privacy-friendly diagnostics export."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
from typing import Any, Dict, List, Optional
import zipfile

from . import __version__
from .logger import redact_sensitive_text

BACKUP_SCHEMA_VERSION = 1
_MAX_RESTORE_UNCOMPRESSED_BYTES = 128 * 1024 * 1024  # 128 MiB zip-bomb ceiling

_ALLOWED_ROOT_FILES = frozenset({
    "user_settings.json",
    "user_models.json",
    "user_glossary.json",
    "read_status.json",
    "resume_cursor.json",
    "arc_translations.json",
    "chapter_titles_cache.json",
    "glossary_sync_state.json",
})

# Never include or overwrite secrets, locks, budgets, journals, or raw logs in backups.
_FORBIDDEN_NAMES = frozenset({
    "gemini_api_key.enc",
    ".gemini_api_key.enc.lock",
    "provider_keys.enc",
    ".provider_keys.enc.lock",
    ".env",
    "config.json",
    ".api-budget.json",
    ".settings-transaction.json",
    ".configuration.lock",
    ".storage-v1.json",
    ".emt-storage.lock",
})


def _sha256_bytes(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


def _is_allowed_backup_member(rel_posix: str) -> bool:
    if not rel_posix or rel_posix.startswith("/") or rel_posix.startswith("\\"):
        return False
    parts = Path(rel_posix).parts
    if not parts or any(p in ("", ".", "..") for p in parts):
        return False
    base = parts[-1].lower()
    if base in _FORBIDDEN_NAMES or base.endswith(".lock") or base.endswith(".tmp") or base.startswith("."):
        return False
    if len(parts) == 1:
        return parts[0] in _ALLOWED_ROOT_FILES
    if len(parts) == 2 and parts[0] == "checkpoints":
        return (
            parts[1].endswith(".json")
            and not parts[1].endswith(".backup.json")
            and parts[1] != "_metadata_index.json"
        )
    if len(parts) == 2 and parts[0] == "output":
        return parts[1].endswith(".epub")
    return False


def create_backup_zip(
    data_root: Path,
    dest_zip: Path,
    *,
    include_epubs: bool = False,
) -> Dict[str, Any]:
    """Create an atomic, SHA-256-verified, secret-free backup archive of user data."""
    root = Path(data_root)
    target = Path(dest_zip)
    target.parent.mkdir(parents=True, exist_ok=True)

    members: List[tuple[str, Path]] = []
    for fname in sorted(_ALLOWED_ROOT_FILES):
        p = root / fname
        if p.is_file():
            members.append((fname, p))

    cp_dir = root / "checkpoints"
    if cp_dir.is_dir():
        for p in sorted(cp_dir.iterdir()):
            rel = f"checkpoints/{p.name}"
            if p.is_file() and _is_allowed_backup_member(rel):
                members.append((rel, p))

    if include_epubs:
        out_dir = root / "output"
        if out_dir.is_dir():
            for p in sorted(out_dir.iterdir()):
                rel = f"output/{p.name}"
                if p.is_file() and _is_allowed_backup_member(rel):
                    members.append((rel, p))

    manifest_files: Dict[str, Dict[str, Any]] = {}
    fd, tmp_name = tempfile.mkstemp(prefix=".emt_backup_", suffix=".tmp", dir=str(target.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for rel, src_path in members:
                raw = src_path.read_bytes()
                manifest_files[rel] = {"sha256": _sha256_bytes(raw), "size": len(raw)}
                zf.writestr(rel, raw)
            manifest = {
                "schema_version": BACKUP_SCHEMA_VERSION,
                "app_version": __version__,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "include_epubs": bool(include_epubs),
                "files": manifest_files,
            }
            zf.writestr("backup_manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"))
        os.replace(tmp_path, target)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass

    return {
        "path": str(target.resolve()),
        "file_count": len(manifest_files),
        "checkpoint_count": sum(1 for k in manifest_files if k.startswith("checkpoints/")),
        "epub_count": sum(1 for k in manifest_files if k.startswith("output/")),
        "size_bytes": int(target.stat().st_size),
    }


def _read_zip_member_limited(
    zf: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    max_bytes: int,
    *,
    label: str,
) -> bytes:
    """Stream-read a ZIP member with a strict uncompressed byte ceiling before allocating RAM."""
    if max_bytes < 0 or info.file_size > max_bytes:
        raise ValueError(f"{label} izin verilen boyut sınırını aşıyor.")
    chunks: List[bytes] = []
    total = 0
    with zf.open(info, "r") as stream:
        while True:
            chunk = stream.read(65536)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise ValueError(f"{label} izin verilen boyut sınırını aşıyor.")
            chunks.append(chunk)
    return b"".join(chunks)


def _validate_restored_json(name: str, parsed: Any) -> None:
    """Validate schema of critical restored JSON files so a corrupt backup cannot brick startup."""
    from .checkpoint import TranslationState
    from .config_schema import model_list, normalize_settings
    from .glossary_sync import _validate_state as validate_glossary_sync
    from .read_status import _validate_state as validate_read_status
    from .resume import _validate as validate_resume_cursor

    if name == "user_settings.json":
        normalize_settings(parsed)
    elif name == "user_models.json":
        model_list(parsed, "user_models")
    elif name == "read_status.json":
        validate_read_status(parsed)
    elif name == "resume_cursor.json":
        validate_resume_cursor(parsed)
    elif name == "glossary_sync_state.json":
        validate_glossary_sync(parsed)
    elif name.startswith("checkpoints/"):
        if not isinstance(parsed, dict) or not isinstance(parsed.get("chapter_id"), str) or not parsed["chapter_id"].strip():
            raise ValueError(f"Geçersiz checkpoint şeması: {name}")
        try:
            TranslationState.from_dict(parsed)
        except Exception as exc:
            raise ValueError(f"Geçersiz checkpoint içeriği ({name}): {exc}") from exc
    elif not isinstance(parsed, dict):
        raise ValueError(f"Beklenmeyen JSON yapısı (sözlük olmalı): {name}")


def restore_backup_zip(data_root: Path, zip_path: Path) -> Dict[str, Any]:
    """Validate and atomically restore user data from an EMT backup archive without touching secrets."""
    root = Path(data_root)
    src = Path(zip_path)
    if not src.is_file():
        raise FileNotFoundError("Yedek dosyası bulunamadı.")

    with zipfile.ZipFile(src, "r") as zf:
        infos = zf.infolist()
        seen_names: set[str] = set()
        manifest_info: Optional[zipfile.ZipInfo] = None
        for info in infos:
            if info.filename in seen_names:
                raise ValueError(f"Yedekte yinelenen dosya girişi reddedildi: {info.filename}")
            seen_names.add(info.filename)
            if info.filename == "backup_manifest.json":
                manifest_info = info

        if manifest_info is None:
            raise ValueError("Geçersiz yedek paketi: backup_manifest.json bulunamadı.")

        manifest_raw = _read_zip_member_limited(
            zf,
            manifest_info,
            2 * 1024 * 1024,
            label="Yedek manifesti",
        )
        manifest = json.loads(manifest_raw.decode("utf-8"))
        if not isinstance(manifest, dict) or int(manifest.get("schema_version") or 0) != BACKUP_SCHEMA_VERSION:
            raise ValueError("Desteklenmeyen yedek şema sürümü.")
        expected_files = manifest.get("files")
        if not isinstance(expected_files, dict) or not expected_files:
            raise ValueError("Yedek manifesti boş veya bozuk.")

        total_uncompressed = 0
        staged_payloads: Dict[str, bytes] = {}
        for info in infos:
            name = info.filename
            if name == "backup_manifest.json" or info.is_dir():
                continue
            # Block symlinks inside ZIP archives (Unix mode S_IFLNK = 0o120000)
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError(f"Yedekte güvenli olmayan sembolik bağlantı reddedildi: {name}")
            if not _is_allowed_backup_member(name):
                raise ValueError(f"Yedekte izin verilmeyen dosya yolu: {name}")
            if name not in expected_files:
                raise ValueError(f"Manifest dışı beklenmeyen dosya: {name}")

            remaining = _MAX_RESTORE_UNCOMPRESSED_BYTES - total_uncompressed
            raw = _read_zip_member_limited(
                zf,
                info,
                remaining,
                label="Yedek dosyası (128 MB sınır)",
            )
            total_uncompressed += len(raw)

            meta = expected_files[name]
            expected_sha = str((meta or {}).get("sha256") or "").strip().lower()
            if not expected_sha or _sha256_bytes(raw) != expected_sha:
                raise ValueError(f"SHA-256 doğrulaması başarısız: {name}")
            if name.endswith(".json"):
                parsed = json.loads(raw.decode("utf-8"))
                _validate_restored_json(name, parsed)
            staged_payloads[name] = raw

        missing = [k for k in expected_files if k not in staged_payloads]
        if missing:
            raise ValueError(f"Yedek eksik dosya içeriyor: {missing[0]}")

    root.mkdir(parents=True, exist_ok=True)
    from .settings_coordinator import configuration_guard

    with configuration_guard(root):
        for rel, raw in staged_payloads.items():
            dst = (root / rel).resolve()
            if not str(dst).startswith(str(root.resolve()) + os.sep):
                raise ValueError(f"Hedef yol güvenlik kontrolünden geçemedi: {rel}")
            dst.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(prefix=f".{dst.name}.", suffix=".tmp", dir=str(dst.parent))
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(raw)
                    handle.flush()
                    try:
                        os.fsync(handle.fileno())
                    except OSError:
                        pass
                os.replace(tmp_name, dst)
            finally:
                if os.path.exists(tmp_name):
                    try:
                        os.unlink(tmp_name)
                    except OSError:
                        pass

        # Invalidate cached checkpoint metadata index so restored checkpoints are indexed cleanly.
        idx_file = root / "checkpoints" / "_metadata_index.json"
        if idx_file.is_file():
            try:
                idx_file.unlink()
            except OSError:
                pass

    return {
        "restored_files": len(staged_payloads),
        "restored_checkpoints": sum(1 for k in staged_payloads if k.startswith("checkpoints/")),
        "restored_epubs": sum(1 for k in staged_payloads if k.startswith("output/")),
        "app_version": str(manifest.get("app_version") or ""),
    }


def _tail_lines(path: Path, max_lines: int) -> str:
    if not path.is_file():
        return "(dosya yok)"
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(lines[-max_lines:]) if lines else "(boş)"
    except OSError as exc:
        return f"(okunamadı: {exc})"


def build_diagnostics_text(
    data_root: Path,
    *,
    device_info: Optional[Dict[str, Any]] = None,
    settings_summary: Optional[Dict[str, Any]] = None,
) -> str:
    """Build a privacy-safe, redacted diagnostics report combining JVM crash log and Python logs."""
    root = Path(data_root)
    logs_dir = root / "logs"
    parts: List[str] = [
        f"=== EMT Translator Tanılama Raporu (v{__version__}) ===",
        f"Oluşturulma (UTC): {datetime.now(timezone.utc).isoformat()}",
    ]
    if device_info:
        parts.append("\n--- Cihaz Bilgisi ---")
        for k, v in sorted(device_info.items()):
            parts.append(f"{k}: {v}")
    if settings_summary:
        parts.append("\n--- Ayar Özeti (Sırsız) ---")
        parts.append(json.dumps(settings_summary, ensure_ascii=False, indent=2))

    parts.append("\n--- Son JVM / Android Çökme Kaydı (crash_last.txt) ---")
    parts.append(_tail_lines(logs_dir / "crash_last.txt", 200))

    parts.append("\n--- Python Hata Kaydı (errors.log, son 250 satır) ---")
    parts.append(_tail_lines(logs_dir / "errors.log", 250))

    latest_daily: Optional[Path] = None
    if logs_dir.is_dir():
        dailies = sorted(logs_dir.glob("emt_*.log"))
        if dailies:
            latest_daily = dailies[-1]
    parts.append(f"\n--- Günlük Kayıt ({latest_daily.name if latest_daily else 'yok'}, son 200 satır) ---")
    parts.append(_tail_lines(latest_daily, 200) if latest_daily else "(dosya yok)")

    return redact_sensitive_text("\n".join(parts))
