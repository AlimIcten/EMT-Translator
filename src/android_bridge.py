"""Pure-Python JSON bridge for the native Jetpack Compose + Chaquopy Android UI.

All methods return JSON strings and never leak raw API keys or secrets.
Designed to be 100% unit-testable on desktop without Kivy or Android runtime.
"""
import asyncio
from datetime import datetime
import errno
import json
import os
import re
import shutil
import socket
import ssl
import threading
import unicodedata
from urllib import error as urllib_error
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from . import __version__
from .api_budget import APIBudget
from .chapter_identity import chapter_sort_key, normalize_chapter_key
from .config import DEFAULT_GEMINI_MODELS
from .epub_builder import build_arc_omnibus_epub, get_epub_path
from .exceptions import EMTBaseError, SecretStorageError, TranslationCancelledError
from .logger import redact_sensitive_text
from .release_tracker import ReleaseTracker
from .session import AppSession
from .translation_controller import TranslationController
from .translator import is_separator_paragraph
from .update_checker import CHECK_INTERVAL_OPTIONS, get_interval_label

_MODEL_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,127}$")
_API_KEY_TOKEN_RE = re.compile(r"^[A-Za-z0-9._-]{16,256}$")
_ERR_CODE_PREFIX_RE = re.compile(r"^\[[A-Z0-9_]+\]\s*")
_NET_ERRNOS = frozenset({
    code for name in (
        "ENETUNREACH", "EHOSTUNREACH", "ECONNREFUSED", "ECONNRESET",
        "ECONNABORTED", "ENETDOWN", "EPIPE", "ETIMEDOUT",
    )
    if (code := getattr(errno, name, None)) is not None
})
_OMNIBUS_FILENAME_RE = re.compile(
    r"^ReZero_(?:(?P<source>WCT|Syosetu)_)?Arc(?P<arc>\d+)_Omnibus\.epub$",
    re.IGNORECASE,
)
_CATEGORY_TR_MAP: Dict[str, str] = {
    "characters": "Karakter",
    "locations": "Mekân",
    "abilities": "Yetenek",
    "terms": "Terim",
    "honorifics": "Hitap",
    "user": "Özel",
    "Özel": "Özel",
}
_GEMINI_MODEL_HINT_RE = re.compile(r"\b(gemini-[a-zA-Z0-9._-]+)\b")


def _json_ok(**payload: Any) -> str:
    data = {"ok": True}
    data.update(payload)
    return json.dumps(data, ensure_ascii=False)


def _json_err(message: str, code: str = "error", **extra) -> str:
    payload = {"ok": False, "code": code, "error": redact_sensitive_text(str(message))}
    payload.update(extra)
    return json.dumps(payload, ensure_ascii=False)


def _friendly_error(exc: Exception, fallback: str = "") -> str:
    """Convert raw network/HTTP/runtime exceptions into concise Turkish user messages."""
    if isinstance(exc, urllib_error.HTTPError):
        code = int(getattr(exc, "code", 0) or 0)
        if code in (401, 403):
            return f"Yetkilendirme veya erişim hatası (HTTP {code})."
        if code == 404:
            return "İstenen kaynak bulunamadı (HTTP 404)."
        if code == 429:
            return "İstek sınırı geçici olarak aşıldı; kısa süre sonra tekrar deneyin."
        if 500 <= code < 600:
            return "Sunucu geçici olarak yanıt veremiyor; daha sonra tekrar deneyin."
        return f"Sunucu hatası (HTTP {code})."
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return "Sunucu yanıt vermedi (zaman aşımı); lütfen tekrar deneyin."
    if isinstance(exc, ssl.SSLError):
        return "Güvenli bağlantı (SSL/TLS) doğrulanamadı; cihaz saatini ve bağlantınızı kontrol edin."
    if isinstance(exc, urllib_error.URLError):
        reason = getattr(exc, "reason", None)
        if isinstance(reason, (TimeoutError, socket.timeout)):
            return "Sunucu yanıt vermedi (zaman aşımı); lütfen tekrar deneyin."
        if isinstance(reason, ssl.SSLError):
            return "Güvenli bağlantı (SSL/TLS) doğrulanamadı; cihaz saatini ve bağlantınızı kontrol edin."
        return "İnternet bağlantısı kurulamadı; bağlantınızı kontrol edip tekrar deneyin."
    if isinstance(exc, (socket.gaierror, ConnectionError)):
        return "İnternet bağlantısı kurulamadı; bağlantınızı kontrol edip tekrar deneyin."
    if isinstance(exc, OSError) and getattr(exc, "errno", None) in _NET_ERRNOS:
        return "İnternet bağlantısı kurulamadı; bağlantınızı kontrol edip tekrar deneyin."
    if isinstance(exc, json.JSONDecodeError):
        return "Sunucudan veya dosyadan beklenen biçimde veri okunamadı."
    if isinstance(exc, EMTBaseError):
        cleaned = _ERR_CODE_PREFIX_RE.sub("", str(exc or "").strip()).strip()
        return cleaned or fallback or "İşlem sırasında bir hata oluştu."
    raw = str(exc or "").strip()
    low = raw.lower()
    if any(tok in low for tok in ("<urlopen error", "name or service not known", "no address associated with hostname", "temporary failure in name resolution", "connection refused", "network is unreachable")):
        return "İnternet bağlantısı kurulamadı; bağlantınızı kontrol edip tekrar deneyin."
    if "timed out" in low or "timeout" in low:
        return "Sunucu yanıt vermedi (zaman aşımı); lütfen tekrar deneyin."
    if "ssl" in low or "certificate verify failed" in low:
        return "Güvenli bağlantı (SSL/TLS) doğrulanamadı; cihaz saatini ve bağlantınızı kontrol edin."
    cleaned = _ERR_CODE_PREFIX_RE.sub("", raw).strip()
    if cleaned:
        return cleaned
    return fallback or "İşlem sırasında beklenmeyen bir hata oluştu."


def _mask_key(key: str) -> str:
    clean = str(key or "").strip()
    if len(clean) <= 8:
        return "••••"
    return f"{clean[:4]}…{clean[-4:]}"


def _norm_search(value: Any) -> str:
    return (
        unicodedata.normalize("NFKC", str(value or ""))
        .casefold()
        .replace("\u0307", "")
        .replace("ı", "i")
    )


def _matches_query(haystack: str, query: str) -> bool:
    terms = _norm_search(query).split()
    if not terms:
        return True
    norm_hay = _norm_search(haystack)
    return all(t in norm_hay for t in terms)


def _format_file_size(size_bytes: int) -> str:
    size = max(0, int(size_bytes or 0))
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MB"
    if size >= 1024:
        return f"{max(1, round(size / 1024))} KB"
    return f"{size} B"


_MAX_EPUB_OPF_BYTES = 1024 * 1024


def _read_epub_title(path: Path) -> str:
    try:
        with zipfile.ZipFile(path, "r") as zf:
            opf_name = next((n for n in zf.namelist() if n.endswith(".opf")), None)
            if not opf_name:
                return ""
            with zf.open(opf_name, "r") as opf_stream:
                raw = opf_stream.read(_MAX_EPUB_OPF_BYTES + 1)
            if len(raw) > _MAX_EPUB_OPF_BYTES:
                return ""
            root = ET.fromstring(raw)
            for elem in root.iter():
                if elem.tag.endswith("}title") or elem.tag == "title":
                    txt = (elem.text or "").strip()
                    if txt:
                        return txt
    except Exception:
        return ""
    return ""


def _parse_range(text: str):
    clean = str(text or "").strip()
    if not clean:
        raise ValueError("Geçersiz bölüm aralığı")
    if "-" in clean:
        s_raw, e_raw = [p.strip() for p in clean.split("-", 1)]
    else:
        s_raw = e_raw = clean
    start, end = normalize_chapter_key(s_raw), normalize_chapter_key(e_raw)
    if chapter_sort_key(end) < chapter_sort_key(start):
        raise ValueError("Bitiş bölümü başlangıçtan küçük olamaz")
    return start, end


class EMTBridge:
    """Thread-safe facade over AppSession for Kotlin/Chaquopy callers."""

    def __init__(self, data_root: str, assets_root: Optional[str] = None):
        self._root = Path(data_root)
        self._root.mkdir(parents=True, exist_ok=True)
        if assets_root:
            self._seed_bundled_assets(Path(assets_root))
            try:
                os.chdir(str(self._root))
            except OSError:
                pass
        self.session = AppSession(root=self._root)
        self._lock = threading.RLock()
        self._cancel_event = threading.Event()
        self._is_running = False
        self._worker: Optional[threading.Thread] = None
        self._recent_logs: List[str] = []
        self._progress: Dict[str, Any] = {
            "is_running": False,
            "status": "Hazır",
            "badge": "HAZIR",
            "percent": 0,
            "detail": "",
            "active_model": (self._current_models() or DEFAULT_GEMINI_MODELS)[0],
            "range_label": "",
            "active_source": "",
            "active_arc": 0,
            "active_range": "",
            "outcome": "",
            "error_category": "",
            "error_summary": "",
            "suggested_action": "",
            "cooldown_seconds": 0,
            "shared_quota_suspected": False,
            "completed_chapters": 0,
            "total_chapters": 0,
        }
        self._event_cb: Optional[Callable[[str], None]] = None
        self._last_release_info: Any = None
        self.session.register_ui_callback(self._append_log)

    def _seed_bundled_assets(self, assets_dir: Path):
        """Ensure bundled read-only data files exist and refresh on app version upgrades."""
        marker = self._root / ".seed_version"
        current_marker = ""
        try:
            if marker.is_file():
                current_marker = marker.read_text(encoding="utf-8").strip()
        except OSError:
            current_marker = ""
        version_changed = current_marker != __version__

        copied_any = False
        glossary_copied = False
        for filename in ("glossary.json", "character_voices.json"):
            src = assets_dir / filename
            dst = self._root / filename
            if not src.is_file():
                continue
            if not dst.exists() or version_changed:
                try:
                    tmp = self._root / f".{filename}.seed.tmp"
                    shutil.copy2(src, tmp)
                    os.replace(tmp, dst)
                    copied_any = True
                    if filename == "glossary.json":
                        glossary_copied = True
                except OSError:
                    pass

        cfg_src = assets_dir / "config.json"
        cfg_dst = self._root / "config.json"
        if cfg_src.is_file() and not cfg_dst.exists():
            try:
                shutil.copy2(cfg_src, cfg_dst)
            except OSError:
                pass

        # Yalnızca gerçekten en az bir seed dosyası kopyalandığında (boş cacheDir/emt-seed değilken!)
        # uzlaştırma yap ve .seed_version yaz.
        if copied_any:
            glossary_dst = self._root / "glossary.json"
            if (version_changed or glossary_copied) and glossary_dst.is_file() and (self._root / "user_glossary.json").is_file():
                try:
                    from .glossary import Glossary
                    gl = Glossary(str(glossary_dst), user_dir=self._root, lazy_patterns=True)
                    gl.reconcile_user_glossary()
                except Exception:
                    pass
            try:
                marker.write_text(__version__, encoding="utf-8")
            except OSError:
                pass

        # Tek seferlik yükseltme temizliği: eski / lite modelle çevrilmiş başlıkları
        # bölüm metinlerine dokunmadan temizle ki zeki modelle yeniden çevrilebilsin.
        title_mig_marker = self._root / ".toc_smart_titles_v1"
        if not title_mig_marker.is_file() and (self._root / "chapter_titles_cache.json").is_file():
            try:
                from .toc_manager import TOCManager
                TOCManager(self._root).reset_translated_titles(legacy_only=True)
                title_mig_marker.write_text(__version__, encoding="utf-8")
            except Exception:
                pass

    def _all_api_keys(self, cfg=None) -> List[str]:
        c = cfg or self.session.get_config(reload=True)
        return [str(entry.key) for entry in getattr(c, "api_keys", ()) if getattr(entry, "key", "")]

    def _active_provider(self, settings: Optional[Dict[str, Any]] = None) -> str:
        from .ai_providers import normalize_provider_id
        s = settings if settings is not None else (self.session.load_user_settings() or {})
        return normalize_provider_id(s.get("ai_provider"))

    def _current_models(self, cfg=None) -> List[str]:
        try:
            from .ai_providers import get_provider_spec
            c = cfg or self.session.get_config(reload=True)
            models = list(getattr(c, "models", None) or [])
            if models:
                return models
            spec = get_provider_spec(getattr(c, "provider", "gemini"))
            return list(spec.default_models)
        except Exception:
            return list(DEFAULT_GEMINI_MODELS)

    def attach_event_listener(self, event_cb: Optional[Callable[[str], None]] = None) -> str:
        with self._lock:
            self._event_cb = event_cb
            prog = dict(self._progress)
            logs = list(self._recent_logs[-120:])
        return _json_ok(attached=event_cb is not None, progress=prog, logs=logs)

    def detach_event_listener(self) -> str:
        with self._lock:
            self._event_cb = None
        return _json_ok(detached=True)

    def _emit(self, event_type: str, **payload: Any):
        cb = self._event_cb
        if cb is None:
            return
        data = json.dumps({"type": event_type, **payload}, ensure_ascii=False)
        try:
            if hasattr(cb, "onEvent"):
                cb.onEvent(data)
            elif callable(cb):
                cb(data)
        except Exception:
            pass

    def _append_log(self, msg: str):
        line = redact_sensitive_text(str(msg or "").strip())
        if not line:
            return
        with self._lock:
            if self._recent_logs and self._recent_logs[-1] == line:
                return
            self._recent_logs.append(line)
            if len(self._recent_logs) > 250:
                self._recent_logs = self._recent_logs[-250:]
        self._emit("log", message=line)

    def clear_logs(self) -> str:
        with self._lock:
            self._recent_logs.clear()
        return _json_ok(cleared=True)

    # ---------------- BOOTSTRAP & RESUME ----------------

    def get_bootstrap_state(self) -> str:
        try:
            settings = self.session.load_user_settings() or {}
            secret_err = ""
            try:
                cfg = self.session.get_config(reload=True)
                key_count = len(self._all_api_keys(cfg))
                default_src = getattr(getattr(cfg, "source", None), "default_source", None) or "syosetu"
            except SecretStorageError as exc:
                cfg = None
                key_count = 0
                default_src = "syosetu"
                secret_err = str(exc)
            source = str(settings.get("ui_selected_source") or default_src).lower()
            if source not in ("wct", "syosetu"):
                source = "syosetu"
            arc = int(settings.get("ui_translate_arc") or settings.get("last_active_arc") or 10)
            toc_source = str(settings.get("ui_toc_source") or source).lower()
            if toc_source not in ("wct", "syosetu"):
                toc_source = source
            toc_arc = int(settings.get("ui_toc_arc") or arc or 10)
            toc_filter = str(settings.get("ui_toc_filter") or "all")
            if toc_filter not in ("all", "done", "pending"):
                toc_filter = "all"
            library_filter = str(settings.get("ui_library_filter") or "all")
            if library_filter not in ("all", "completed", "unread", "incomplete", "omnibus"):
                library_filter = "all"
            gallery_arc = int(settings.get("ui_gallery_arc") or 10)
            raw_gvol = settings.get("ui_gallery_volume")
            gallery_volume = int(raw_gvol) if isinstance(raw_gvol, (int, float)) and int(raw_gvol) > 0 else 0

            resume = self._build_resume_dict(source)
            with self._lock:
                prog = dict(self._progress)
                logs = list(self._recent_logs[-120:])
            from .ai_providers import get_provider_spec
            active_prov = self._active_provider(settings)
            prov_spec = get_provider_spec(active_prov)
            return _json_ok(
                version=__version__,
                secret_storage_error=secret_err,
                ai_provider=active_prov,
                ai_provider_label=prov_spec.label,
                ui_theme=str(settings.get("ui_theme") or "emilia"),
                ui_reader_theme=str(settings.get("ui_reader_theme") or "same"),
                ui_reader_font_size=int(settings.get("ui_reader_font_size") or 16),
                model_mode=str(settings.get("model_mode") or "quality"),
                update_check_interval_hours=int(settings.get("update_check_interval_hours", 0) or 0),
                selected_source=source,
                selected_arc=arc,
                ui_toc_source=toc_source,
                ui_toc_arc=toc_arc,
                ui_toc_filter=toc_filter,
                ui_library_filter=library_filter,
                ui_gallery_arc=gallery_arc,
                ui_gallery_volume=gallery_volume,
                api_key_count=key_count,
                resume=resume,
                progress=prog,
                logs=logs,
                available_arcs=self._available_arcs(source),
            )
        except Exception as exc:
            return _json_err(str(exc))

    def _available_arcs(self, source: str) -> List[int]:
        try:
            arcs = self.session.get_toc_manager().get_available_arcs(source=source)
            return list(arcs) if arcs else list(range(1, 11))
        except Exception:
            return list(range(1, 11))

    def _build_resume_dict(self, source: str) -> Dict[str, Any]:
        try:
            target = self.session.get_resume_target(source=source)
        except SecretStorageError:
            return {
                "source": source,
                "arc": 10,
                "chapter_key": "1",
                "has_history": False,
                "last_completed_arc": None,
                "last_completed_key": None,
                "resume_incomplete": False,
                "all_catalog_completed": False,
                "reason": "API anahtarı yeniden girildiğinde kaldığınız yerden devam edebilirsiniz.",
            }
        active_arc = int(getattr(target, "active_arc", 10) or 10)
        all_completed = bool(getattr(target, "all_catalog_completed", False))
        raw_next = str(getattr(target, "next_chapter_to_translate", "") or "")
        next_key = "" if all_completed else (raw_next or "1")
        has_history = bool(getattr(target, "has_local_progress", False))
        resume_from_arc = int(getattr(target, "resume_from_arc", 0) or 0)
        last_completed = str(getattr(target, "last_completed_chapter", "") or "")
        last_worked = str(getattr(target, "last_worked_chapter", "") or "")
        resume_incomplete = bool(getattr(target, "resume_incomplete", False))

        reason = ""
        if resume_incomplete and last_worked:
            arc_disp = resume_from_arc or active_arc
            reason = f"Yarım kalan bölüm · Arc {arc_disp} Bölüm {last_worked}"
        elif all_completed:
            reason = f"Arc {active_arc} fihristi tamamlandı"
        elif has_history and last_completed and last_completed != "0":
            arc_disp = resume_from_arc or active_arc
            reason = f"Son tamamlanan: Arc {arc_disp} Bölüm {last_completed}"

        return {
            "source": source,
            "arc": active_arc,
            "chapter_key": next_key,
            "has_history": has_history,
            "last_completed_arc": resume_from_arc if resume_from_arc > 0 else None,
            "last_completed_key": last_completed if last_completed and last_completed != "0" else None,
            "resume_incomplete": resume_incomplete,
            "all_catalog_completed": all_completed,
            "reason": reason,
        }

    def get_resume_summary(self, source: str = "syosetu") -> str:
        try:
            src = "wct" if str(source).lower() == "wct" else "syosetu"
            return _json_ok(resume=self._build_resume_dict(src), available_arcs=self._available_arcs(src))
        except Exception as exc:
            return _json_err(str(exc))

    # ---------------- TRANSLATION ----------------

    def start_translation(self, source: str, arc: int, range_text: str, event_cb=None) -> str:
        src = "wct" if str(source).lower() == "wct" else "syosetu"
        try:
            arc_num = int(arc)
            if arc_num < 1:
                raise ValueError("Arc numarası en az 1 olmalıdır.")
            start_key, end_key = _parse_range(range_text)
        except Exception as exc:
            return _json_err(str(exc), code="invalid_range")

        with self._lock:
            if self._is_running:
                return _json_err("Zaten aktif bir çeviri işi var.", code="busy")
            try:
                cfg = self.session.get_config(reload=True)
            except SecretStorageError as exc:
                return _json_err(
                    f"API anahtar deposu okunamadı; Ayarlar'dan anahtarınızı yeniden ekleyin. ({exc})",
                    code="secret_storage_error",
                )
            keys = self._all_api_keys(cfg)
            from .ai_providers import get_provider_spec
            prov_spec = get_provider_spec(getattr(cfg, "provider", "gemini"))
            if not keys:
                return _json_err(f"Önce Ayarlar'dan en az bir {prov_spec.label} API anahtarı ekleyin.", code="no_api_key")
            active_models = self._current_models(cfg)
            if not active_models:
                return _json_err(
                    f"Önce Ayarlar'dan {prov_spec.label} için en az bir model ekleyin.",
                    code="no_model",
                )
            from .api_manager import preflight_api_pool
            preflight = preflight_api_pool(cfg, self._root)
            if not preflight["ok"]:
                return _json_err(
                    preflight["message"],
                    code="api_pool_blocked",
                    category=preflight["category"],
                    suggested_action=preflight["suggested_action"],
                    cooldown_seconds=int(round(float(preflight["min_cooldown_seconds"] or 0.0))),
                )
            if not self.session.translation_lock.acquire(blocking=False):
                return _json_err("Zaten aktif bir çeviri işi var.", code="busy")
            range_disp = f"{start_key}–{end_key}" if end_key != start_key else start_key
            start_status = preflight["message"] or f"Başlatılıyor: Arc {arc_num} · Bölüm {range_disp}"
            self._is_running = True
            self._cancel_event.clear()
            self._event_cb = event_cb
            self._progress.update({
                "is_running": True,
                "status": start_status,
                "badge": "ÇEVRİLİYOR",
                "percent": 0,
                "detail": f"{src.upper()} · Arc {arc_num} · Blm {range_disp}",
                "active_model": active_models[0],
                "range_label": "",
                "active_source": src,
                "active_arc": arc_num,
                "active_range": range_disp,
                "outcome": "",
                "error_category": "",
                "error_summary": "",
                "suggested_action": "",
                "cooldown_seconds": int(round(float(preflight["min_cooldown_seconds"] or 0.0))),
                "shared_quota_suspected": False,
                "completed_chapters": 0,
                "total_chapters": 0,
            })

        self.session.save_user_settings({"ui_selected_source": src, "ui_translate_arc": arc_num})
        self._append_log(f"[Başladı] {src.upper()} · Arc {arc_num} · Bölüm {range_disp}")

        job_state = {
            "had_error": False,
            "zero_completed": False,
            "range_label": "",
            "outcome": None,
        }

        def _on_outcome(outcome):
            job_state["outcome"] = outcome

        def _on_status(text: str, **_kwargs):
            s = str(text or "").strip()
            if not s:
                return
            low = s.lower()
            if low.startswith("hata:") or "başarısız" in low or "hata oluştu" in low:
                job_state["had_error"] = True
            if "işlem bitti: 0/" in low:
                job_state["zero_completed"] = True
            model_match = _GEMINI_MODEL_HINT_RE.search(s)
            with self._lock:
                self._progress["status"] = s
                if model_match:
                    self._progress["active_model"] = model_match.group(1)
                active_m = self._progress["active_model"]
            self._append_log(s)
            self._emit("status", status=s, active_model=active_m)

        def _on_progress(current: int, total: int, info: Any = "", **_kwargs):
            pct = int(round((current / total) * 100)) if total > 0 else 0
            pct = max(0, min(100, pct))
            info_str = str(info or "").strip()
            model_match = _GEMINI_MODEL_HINT_RE.search(info_str)
            prefix = f"{job_state['range_label']} · " if job_state["range_label"] else ""
            if info_str:
                detail = f"{prefix}{current}/{total} prg · {info_str}"
            else:
                detail = f"{prefix}{current} / {total} paragraf"
            with self._lock:
                self._progress["percent"] = pct
                self._progress["detail"] = detail
                if model_match:
                    self._progress["active_model"] = model_match.group(1)
                active_m = self._progress["active_model"]
            self._emit("progress", current=current, total=total, percent=pct, detail=detail, active_model=active_m)

        def _on_range(cur_ch: int, tot_ch: int, label: str = "", **_kwargs):
            r_label = f"[{cur_ch}/{tot_ch} Blm]" if int(tot_ch or 0) > 1 else ""
            job_state["range_label"] = r_label
            with self._lock:
                self._progress["range_label"] = r_label
                if label:
                    self._progress["detail"] = f"{r_label} {label}".strip()
            self._emit("range", current=cur_ch, total=tot_ch, label=str(label or ""), range_label=r_label)

        lock_released = {"done": False}

        def _release_lock():
            with self._lock:
                if lock_released["done"]:
                    return
                lock_released["done"] = True
            try:
                self.session.translation_lock.release()
            except RuntimeError:
                pass

        def _on_finished():
            _release_lock()
            outcome = job_state.get("outcome")
            with self._lock:
                self._is_running = False
                self._progress["is_running"] = False
                if self._cancel_event.is_set() or (outcome is not None and outcome.status == "cancelled"):
                    self._progress["badge"] = "DURDURULDU"
                    self._progress["outcome"] = "cancelled"
                    if outcome is not None and outcome.error_summary:
                        self._progress["status"] = outcome.error_summary
                elif outcome is not None:
                    self._progress["outcome"] = outcome.status
                    self._progress["error_category"] = outcome.error_category
                    self._progress["error_summary"] = outcome.error_summary
                    self._progress["suggested_action"] = outcome.suggested_action
                    self._progress["cooldown_seconds"] = int(outcome.cooldown_seconds)
                    self._progress["shared_quota_suspected"] = bool(outcome.shared_quota_suspected)
                    self._progress["completed_chapters"] = int(outcome.completed_chapters)
                    self._progress["total_chapters"] = int(outcome.total_chapters)
                    if outcome.status == "completed":
                        self._progress["badge"] = "TAMAMLANDI"
                        self._progress["percent"] = 100
                    elif outcome.status == "partial":
                        self._progress["badge"] = "KISMİ"
                        if outcome.error_summary:
                            self._progress["status"] = outcome.error_summary
                    elif outcome.status == "exhausted":
                        self._progress["badge"] = (
                            "KOTA DOLDU"
                            if outcome.error_category in ("daily_quota", "rpm_limit", "exhausted")
                            else "HATA"
                        )
                        if outcome.error_summary:
                            self._progress["status"] = outcome.error_summary
                    else:
                        self._progress["badge"] = "HATA"
                        if outcome.error_summary:
                            self._progress["status"] = outcome.error_summary
                elif job_state["zero_completed"] or job_state["had_error"]:
                    self._progress["badge"] = "HATA"
                    self._progress["outcome"] = "failed"
                else:
                    self._progress["badge"] = "TAMAMLANDI"
                    self._progress["outcome"] = "completed"
                    self._progress["percent"] = 100
                snap = dict(self._progress)
            self._emit("finished", progress=snap)

        controller = TranslationController(
            config_provider=lambda: self.session.get_config(reload=True),
            pipeline_factory=lambda **kw: self.session.create_pipeline(**kw),
            cancel_event=self._cancel_event,
            status_callback=_on_status,
            progress_callback=_on_progress,
            range_callback=_on_range,
            log_callback=self._append_log,
            release_job=_release_lock,
            on_finished=_on_finished,
            outcome_callback=_on_outcome,
        )

        # Pass ALL keys comma-separated so TranslationController keeps multi-key rotation intact
        all_keys_joined = ",".join(keys)

        def _run():
            try:
                controller.run(
                    all_keys_joined,
                    active_models,
                    src,
                    arc_num,
                    start_key,
                    end_key,
                )
            except TranslationCancelledError:
                self._append_log("[İptal] Çeviri durduruldu; ilerleme kaydedildi.")
            except Exception as exc:
                job_state["had_error"] = True
                safe_err = redact_sensitive_text(str(exc))
                self._append_log(f"[Hata] {safe_err}")
                with self._lock:
                    self._progress["status"] = safe_err
                    self._progress["badge"] = "HATA"
                self._emit("error", message=safe_err)
            finally:
                _release_lock()
                with self._lock:
                    if self._is_running:
                        self._is_running = False
                        self._progress["is_running"] = False

        self._worker = threading.Thread(target=_run, name="emt-bridge-translate", daemon=True)
        self._worker.start()
        return _json_ok(started=True, source=src, arc=arc_num, start_key=start_key, end_key=end_key)

    def stop_translation(self) -> str:
        self._cancel_event.set()
        with self._lock:
            self._progress["status"] = "Durduruluyor…"
            self._progress["badge"] = "DURDURULUYOR"
        self._emit("status", status="Durduruluyor…", badge="DURDURULUYOR")
        return _json_ok(cancelling=True)

    def cancel_translation(self) -> str:
        return self.stop_translation()

    def get_translation_progress(self) -> str:
        with self._lock:
            return _json_ok(progress=dict(self._progress), logs=list(self._recent_logs[-120:]))

    def reset_chapters(self, source: str = "syosetu", arc: int = 10, range_text: str = "", reset_all: bool = False) -> str:
        with self._lock:
            if self._is_running:
                return _json_err("Aktif çeviri sürerken bölümler sıfırlanamaz.", code="busy")
        try:
            cp_mgr = self.session.checkpoint_manager()
            summaries = cp_mgr.list_summaries()
            removed = 0
            if reset_all:
                for s in summaries:
                    if cp_mgr.delete(s.chapter_id):
                        removed += 1
                return _json_ok(removed=removed, mode="all")

            src = "wct" if str(source).lower() == "wct" else "syosetu"
            arc_num = int(arc)
            start_key, end_key = _parse_range(range_text)
            start_sk = chapter_sort_key(start_key)
            end_sk = chapter_sort_key(end_key)
            for s in summaries:
                if s.source_type != src or int(s.arc_number) != arc_num:
                    continue
                sk = chapter_sort_key(s.chapter_key)
                if start_sk <= sk <= end_sk:
                    if cp_mgr.delete(s.chapter_id):
                        removed += 1
            return _json_ok(removed=removed, mode="range")
        except Exception as exc:
            return _json_err(str(exc))

    # ---------------- TOC (BÖLÜMLER) ----------------

    def get_toc_chapters(self, source: str = "syosetu", arc: int = 10, filter_mode: str = "all", query: str = "") -> str:
        return self.get_toc_entries(source=source, arc=arc, filter_mode=filter_mode, query=query)

    def get_toc_entries(self, source: str = "syosetu", arc: int = 10, filter_mode: str = "all", query: str = "") -> str:
        try:
            src = "wct" if str(source).lower() == "wct" else "syosetu"
            arc_num = int(arc)
            toc = self.session.get_toc_manager()
            entries = toc.get_cached_entries(src, arc_num) or []
            arc_title = toc.get_arc_title_tr(arc_num)
            cp_mgr = self.session.checkpoint_manager()
            read_store = self.session.get_read_status_store()
            summaries = sorted(
                cp_mgr.list_summaries(),
                key=lambda s: (int(s.arc_number), chapter_sort_key(s.chapter_key)),
                reverse=True,
            )
            done_keys = {}
            for s in summaries:
                if s.arc_number == arc_num and s.source_type == src:
                    done_keys[str(s.chapter_key)] = s

            items = []
            done_count = 0
            untranslated_titles = 0
            read_ids, _ = read_store.snapshot()
            for e in entries:
                key = str(e.chapter_key)
                summ = done_keys.get(key)
                is_done = bool(summ and summ.is_complete)
                pct = int(round(summ.progress_percent)) if summ else 0
                status = "completed" if is_done else ("partial" if summ else "pending")
                is_read = bool(summ and summ.chapter_id in read_ids)
                if is_done:
                    done_count += 1
                orig_title = str(getattr(e, "original_title", "") or "")
                tr_title = str(getattr(e, "translated_title", "") or "")
                if orig_title and not tr_title:
                    untranslated_titles += 1
                if filter_mode == "done" and not is_done:
                    continue
                if filter_mode == "pending" and is_done:
                    continue
                title = tr_title or orig_title or f"Bölüm {key}"
                haystack = f"{key} {title} {orig_title}"
                if not _matches_query(haystack, query):
                    continue
                items.append({
                    "chapter_key": key,
                    "title": title,
                    "original_title": orig_title,
                    "is_interlude": bool(getattr(e, "is_interlude", False)),
                    "status": status,
                    "is_done": is_done,
                    "is_read": is_read,
                    "progress_percent": pct,
                    "chapter_id": summ.chapter_id if summ else "",
                })
            return _json_ok(
                source=src,
                arc=arc_num,
                arc_title=arc_title,
                total_count=len(entries),
                done_count=done_count,
                pending_count=max(0, len(entries) - done_count),
                untranslated_title_count=untranslated_titles,
                available_arcs=self._available_arcs(src),
                items=items,
            )
        except Exception as exc:
            return _json_err(str(exc))

    def refresh_toc(self, source: str = "syosetu", arc: int = 10) -> str:
        try:
            src = "wct" if str(source).lower() == "wct" else "syosetu"
            arc_num = int(arc)
            toc = self.session.get_toc_manager()
            coro = toc.fetch_and_merge_toc(src, arc_num)
            entries = asyncio.run(coro) if asyncio.iscoroutine(coro) else coro
            return _json_ok(fetched=len(entries or []))
        except Exception as exc:
            return _json_err(_friendly_error(exc, "Bölüm listesi alınamadı."))

    def translate_toc_titles(self, source: str = "syosetu", arc: int = 10) -> str:
        with self._lock:
            if self._is_running:
                return _json_err("Aktif çeviri sürerken bölüm başlıkları çevrilemez.", code="busy")
        try:
            src = "wct" if str(source).lower() == "wct" else "syosetu"
            arc_num = int(arc)
            toc = self.session.get_toc_manager()
            coro = toc.translate_missing_titles(src, arc_num)
            count = asyncio.run(coro) if asyncio.iscoroutine(coro) else coro
            return _json_ok(translated=int(count or 0))
        except SecretStorageError as exc:
            return _json_err(
                f"API anahtar deposu okunamadı; Ayarlar'dan anahtarınızı yeniden ekleyin. ({exc})",
                code="secret_storage_error",
            )
        except Exception as exc:
            return _json_err(_friendly_error(exc, "Başlıklar çevrilemedi."))

    def reset_toc_titles(self, source: str = "syosetu", arc: int = 10, reset_all: bool = False) -> str:
        with self._lock:
            if self._is_running:
                return _json_err("Aktif çeviri sürerken başlıklar sıfırlanamaz.", code="busy")
        try:
            toc = self.session.get_toc_manager()
            if reset_all:
                cleared = toc.reset_translated_titles(source=None, arc_number=None, legacy_only=False)
                return _json_ok(cleared=int(cleared), mode="all")
            src = "wct" if str(source).lower() == "wct" else "syosetu"
            arc_num = int(arc)
            cleared = toc.reset_translated_titles(source=src, arc_number=arc_num, legacy_only=False)
            return _json_ok(cleared=int(cleared), mode="arc", source=src, arc=arc_num)
        except Exception as exc:
            return _json_err(str(exc))

    # ---------------- LIBRARY & OMNIBUS & READER ----------------

    def get_library_entries(self, filter_mode: str = "all", query: str = "") -> str:
        try:
            cp_mgr = self.session.checkpoint_manager()
            read_store = self.session.get_read_status_store()
            summaries = sorted(
                cp_mgr.list_summaries(),
                key=lambda s: (int(s.arc_number), chapter_sort_key(s.chapter_key)),
                reverse=True,
            )

            all_items = []
            completed_count = 0
            unread_count = 0
            incomplete_count = 0
            completed_by_source_arc: Dict[str, Dict[int, int]] = {"syosetu": {}, "wct": {}}

            read_ids, positions = read_store.snapshot()
            for s in summaries:
                is_read = s.chapter_id in read_ids
                pos = positions.get(s.chapter_id)
                read_pct = int(round(float(pos.get("progress", 0.0)) * 100)) if isinstance(pos, dict) else 0
                if s.is_complete:
                    completed_count += 1
                    src_bucket = "wct" if s.source_type == "wct" else "syosetu"
                    completed_by_source_arc[src_bucket][int(s.arc_number)] = (
                        completed_by_source_arc[src_bucket].get(int(s.arc_number), 0) + 1
                    )
                    if not is_read:
                        unread_count += 1
                else:
                    incomplete_count += 1

                title = str(s.translated_chapter_title or s.chapter_title or f"Bölüm {s.chapter_key}")
                source_label = "WCT" if s.source_type == "wct" else "Syosetu"
                error_badge = ""
                for field, label in (
                    ("title_status", "Başlık hatası"),
                    ("arc_title_status", "Arc başlığı hatası"),
                    ("epub_status", "EPUB hatası"),
                ):
                    if getattr(s, field, "") == "failed":
                        error_badge = label
                        break
                if not error_badge and getattr(s, "status", "") == "failed":
                    error_badge = "Hata"

                if filter_mode == "unread" and (is_read or not s.is_complete):
                    continue
                if filter_mode == "completed" and not s.is_complete:
                    continue
                if filter_mode == "incomplete" and s.is_complete:
                    continue

                haystack = f"{title} {s.chapter_title} {s.chapter_key} arc {s.arc_number} {source_label} {s.chapter_id}"
                if not _matches_query(haystack, query):
                    continue

                epub_file = get_epub_path(
                    s,
                    output_dir=str(self._root / "output"),
                    relative_chapter_number=s.chapter_key or None,
                )
                all_items.append({
                    "chapter_id": s.chapter_id,
                    "chapter_key": str(s.chapter_key),
                    "arc_number": int(s.arc_number),
                    "source_type": s.source_type,
                    "source_label": source_label,
                    "title": title,
                    "is_complete": bool(s.is_complete),
                    "is_read": is_read,
                    "read_percent": read_pct,
                    "progress_percent": int(round(s.progress_percent)),
                    "current_index": int(s.current_index),
                    "total_paragraphs": int(s.total_paragraphs),
                    "epub_path": str(epub_file) if epub_file.is_file() else "",
                    "error_badge": error_badge,
                    "speaker_count": int(getattr(s, "speaker_count", 0) or 0),
                })

            omnibus_all = self._list_omnibus()
            omnibus_filtered = [
                rec for rec in omnibus_all
                if _matches_query(f"{rec['name']} {rec['subtitle']} arc {rec['arc_number']} {rec['source_label']} omnibus", query)
            ]
            return _json_ok(
                total_count=len(summaries),
                completed_count=completed_count,
                unread_count=unread_count,
                incomplete_count=incomplete_count,
                omnibus_count=len(omnibus_all),
                omnibus_arc_counts=completed_by_source_arc,
                items=omnibus_filtered if filter_mode == "omnibus" else all_items,
            )
        except Exception as exc:
            return _json_err(str(exc))

    def _list_omnibus(self) -> List[Dict[str, Any]]:
        out_dir = self._root / "output"
        if not out_dir.is_dir():
            return []
        records = []
        for p in sorted(out_dir.glob("*_Omnibus.epub"), key=lambda f: f.stat().st_mtime, reverse=True):
            try:
                st = p.stat()
            except OSError:
                continue
            if st.st_size <= 0:
                continue
            m = _OMNIBUS_FILENAME_RE.match(p.name)
            src_raw = (m.group("source") if m and m.group("source") else "").lower()
            source_type = "wct" if src_raw == "wct" else ("syosetu" if src_raw == "syosetu" else "syosetu")
            source_label = "WCT" if source_type == "wct" else "Syosetu"
            arc_number = int(m.group("arc")) if m else 0
            title = _read_epub_title(p) or (
                f"Re:Zero Arc {arc_number} · Omnibus ({source_label})" if arc_number > 0 else p.stem.replace("_", " ")
            )
            size_text = _format_file_size(st.st_size)
            date_text = datetime.fromtimestamp(st.st_mtime).strftime("%d.%m.%Y") if st.st_mtime > 0 else ""
            subtitle = f"{source_label} · {size_text}" + (f" · {date_text}" if date_text else "")
            records.append({
                "kind": "omnibus",
                "name": title,
                "subtitle": subtitle,
                "epub_path": str(p),
                "source_type": source_type,
                "source_label": source_label,
                "arc_number": arc_number,
                "size_text": size_text,
                "size_mb": round(st.st_size / (1024 * 1024), 2),
            })
        return records

    def get_reader_chapter(self, chapter_id: str) -> str:
        try:
            cp_mgr = self.session.checkpoint_manager()
            state = cp_mgr.load(chapter_id)
            if state is None:
                return _json_err("Bölüm kaydı bulunamadı.", code="not_found")
            read_store = self.session.get_read_status_store()
            settings = self.session.load_user_settings() or {}
            show_speakers = bool(settings.get("ui_reader_show_speakers", True))
            show_original = bool(settings.get("ui_reader_show_original", False))
            is_read = bool(read_store.is_read(state.chapter_id))
            pos = read_store.get_position(state.chapter_id) or {}
            speakers_map = state.paragraph_speakers if isinstance(state.paragraph_speakers, dict) else {}
            orig_list = list(state.original_paragraphs or [])
            speaker_count = 0
            blocks = []
            for p_idx, p in enumerate(state.translated_paragraphs or []):
                clean = str(p or "").strip()
                if not clean or clean == "[MERGED]":
                    continue
                kind = "sep" if is_separator_paragraph(clean) else "text"
                orig_text = str(orig_list[p_idx] or "").strip() if (kind == "text" and p_idx < len(orig_list)) else ""
                sp_entry = speakers_map.get(str(p_idx)) if kind == "text" else None
                sp_name = ""
                sp_conf = 0.0
                sp_reason = ""
                sp_status = ""
                if isinstance(sp_entry, dict):
                    sp_name = str(sp_entry.get("speaker") or "").strip()
                    sp_conf = float(sp_entry.get("confidence", 0.0) or 0.0)
                    sp_reason = str(sp_entry.get("reason") or "").strip()
                    sp_status = str(sp_entry.get("status") or "suggested")
                    if sp_name and sp_status != "rejected":
                        speaker_count += 1
                blocks.append({
                    "kind": kind,
                    "text": "*   *   *" if kind == "sep" else clean,
                    "original_text": orig_text,
                    "paragraph_index": p_idx,
                    "speaker": sp_name,
                    "speaker_confidence": round(sp_conf, 2),
                    "speaker_reason": sp_reason,
                    "speaker_status": sp_status,
                })

            prev_id = ""
            next_id = ""
            same_arc = [
                s for s in cp_mgr.list_summaries()
                if s.arc_number == state.arc_number and s.source_type == state.source_type and s.is_complete
            ]
            same_arc.sort(key=lambda s: chapter_sort_key(s.chapter_key))
            for i, s in enumerate(same_arc):
                if s.chapter_id == state.chapter_id:
                    if i > 0:
                        prev_id = same_arc[i - 1].chapter_id
                    if i + 1 < len(same_arc):
                        next_id = same_arc[i + 1].chapter_id
                    break

            epub_file = get_epub_path(
                state,
                output_dir=str(self._root / "output"),
                relative_chapter_number=state.chapter_key or None,
            )
            return _json_ok(
                chapter_id=state.chapter_id,
                chapter_key=str(state.chapter_key),
                arc_number=int(state.arc_number),
                source_type=state.source_type,
                title=str(state.translated_chapter_title or state.chapter_title or f"Bölüm {state.chapter_key}"),
                is_read=is_read,
                saved_block_index=int(pos.get("block_index", 0) or 0),
                saved_progress=float(pos.get("progress", 0.0) or 0.0),
                prev_chapter_id=prev_id,
                next_chapter_id=next_id,
                epub_path=str(epub_file) if epub_file.is_file() else "",
                speaker_count=speaker_count,
                show_speakers=show_speakers,
                show_original=show_original,
                blocks=blocks,
            )
        except Exception as exc:
            return _json_err(str(exc))

    def tag_chapter_speakers(self, chapter_id: str, force: bool = False) -> str:
        with self._lock:
            if self._is_running:
                return _json_err("Aktif çeviri sürerken konuşmacı tespiti başlatılamaz.", code="busy")
        try:
            from .speaker_tagger import tag_chapter_speakers as _run_tagger
            cp_mgr = self.session.checkpoint_manager()
            state = cp_mgr.load(chapter_id)
            if state is None:
                return _json_err("Bölüm kaydı bulunamadı.", code="not_found")
            try:
                cfg = self.session.get_config(reload=True)
            except SecretStorageError as exc:
                return _json_err(
                    f"API anahtar deposu okunamadı; Ayarlar'dan anahtarınızı yeniden ekleyin. ({exc})",
                    code="secret_storage_error",
                )
            if not self._all_api_keys(cfg):
                return _json_err("Konuşmacı tespiti için Ayarlar'dan Gemini API anahtarı ekleyin.", code="no_api_key")
            settings = self.session.load_user_settings() or {}
            result = asyncio.run(
                _run_tagger(
                    state,
                    config=cfg,
                    checkpoint_manager=cp_mgr,
                    rate_limiter=self.session.rate_limiter,
                    data_dir=self._root,
                    post=getattr(self.session, "post_json", None),
                    log=self.session.logger,
                    force=bool(force),
                    window_size=int(settings.get("speaker_window_size") or 80),
                    thinking_level=str(
                        settings.get("speaker_thinking_level")
                        or settings.get("translation_thinking_level")
                        or "low"
                    ),
                )
            )
            if bool(settings.get("include_speakers_in_epub", True)) and state.is_complete:
                out_dir = str(self._root / "output")
                existing = get_epub_path(state, output_dir=out_dir, relative_chapter_number=state.chapter_key or None)
                if existing.is_file():
                    self.session.build_epub_from_state(
                        state,
                        output_dir=out_dir,
                        relative_chapter_number=state.chapter_key or None,
                        include_speakers=True,
                    )
            return _json_ok(**result)
        except Exception as exc:
            return _json_err(_friendly_error(exc, "Konuşmacı tespiti başarısız."))

    def update_paragraph_speaker(
        self,
        chapter_id: str,
        paragraph_index: int,
        action: str,
        speaker_name: str = "",
    ) -> str:
        with self._lock:
            if self._is_running:
                return _json_err("Aktif çeviri sürerken konuşmacı etiketi güncellenemez.", code="busy")
        try:
            cp_mgr = self.session.checkpoint_manager()
            state = cp_mgr.load(chapter_id)
            if state is None:
                return _json_err("Bölüm kaydı bulunamadı.", code="not_found")
            idx = int(paragraph_index)
            if idx < 0 or idx >= len(state.translated_paragraphs or []):
                return _json_err("Geçersiz paragraf indeksi.", code="invalid_index")
            if not isinstance(state.paragraph_speakers, dict):
                state.paragraph_speakers = {}
            key = str(idx)
            existing = dict(state.paragraph_speakers.get(key) or {})
            act = str(action or "").strip().lower()
            if act == "reject":
                existing["status"] = "rejected"
                state.paragraph_speakers[key] = existing
            elif act == "approve":
                name = str(existing.get("speaker") or speaker_name or "").strip()
                if not name:
                    return _json_err("Onaylanacak konuşmacı adı boş.", code="invalid")
                existing["speaker"] = name[:80]
                existing["status"] = "approved"
                state.paragraph_speakers[key] = existing
            elif act == "change":
                name = str(speaker_name or "").strip().rstrip(": ")
                if not name:
                    return _json_err("Konuşmacı adı boş olamaz.", code="invalid")
                existing["speaker"] = name[:80]
                existing["confidence"] = 1.0
                existing["status"] = "approved"
                state.paragraph_speakers[key] = existing
            else:
                return _json_err("Geçersiz konuşmacı işlemi.", code="invalid")
            cp_mgr.save(state)
            settings = self.session.load_user_settings() or {}
            if bool(settings.get("include_speakers_in_epub", True)) and state.is_complete:
                out_dir = str(self._root / "output")
                existing_epub = get_epub_path(state, output_dir=out_dir, relative_chapter_number=state.chapter_key or None)
                if existing_epub.is_file():
                    self.session.build_epub_from_state(
                        state,
                        output_dir=out_dir,
                        relative_chapter_number=state.chapter_key or None,
                        include_speakers=True,
                    )
            return _json_ok(
                chapter_id=state.chapter_id,
                paragraph_index=idx,
                speaker=str(existing.get("speaker") or ""),
                speaker_status=str(existing.get("status") or ""),
            )
        except Exception as exc:
            return _json_err(str(exc))

    def update_paragraph_translation(
        self,
        chapter_id: str,
        paragraph_index: int,
        new_text: str,
    ) -> str:
        with self._lock:
            if self._is_running:
                return _json_err("Aktif çeviri sürerken paragraf düzenlenemez.", code="busy")
        try:
            cp_mgr = self.session.checkpoint_manager()
            state = cp_mgr.load(chapter_id)
            if state is None:
                return _json_err("Bölüm kaydı bulunamadı.", code="not_found")
            idx = int(paragraph_index)
            if idx < 0 or idx >= len(state.translated_paragraphs or []):
                return _json_err("Geçersiz paragraf indeksi.", code="invalid_index")
            cleaned = str(new_text or "").strip()
            if not cleaned:
                return _json_err("Paragraf metni boş olamaz.", code="invalid")
            if len(cleaned) > 10000:
                return _json_err("Paragraf metni çok uzun.", code="invalid")
            state.translated_paragraphs[idx] = cleaned
            state.epub_status = "pending"
            state.export_status = "pending"
            cp_mgr.save(state)
            return _json_ok(
                chapter_id=state.chapter_id,
                paragraph_index=idx,
                text=cleaned,
            )
        except Exception as exc:
            return _json_err(_friendly_error(exc, "Paragraf kaydedilemedi."))

    def retranslate_paragraph(self, chapter_id: str, paragraph_index: int) -> str:
        with self._lock:
            if self._is_running:
                return _json_err("Aktif çeviri sürerken paragraf yeniden çevrilemez.", code="busy")
        try:
            cp_mgr = self.session.checkpoint_manager()
            state = cp_mgr.load(chapter_id)
            if state is None:
                return _json_err("Bölüm kaydı bulunamadı.", code="not_found")
            idx = int(paragraph_index)
            originals = list(state.original_paragraphs or [])
            translated = list(state.translated_paragraphs or [])
            if idx < 0 or idx >= len(originals) or idx >= len(translated):
                return _json_err("Geçersiz paragraf indeksi.", code="invalid_index")
            orig_text = str(originals[idx] or "").strip()
            if not orig_text or is_separator_paragraph(orig_text):
                return _json_err("Bu satır yeniden çevrilemez.", code="invalid")

            before_ctx = [
                str(translated[i]).strip()
                for i in range(max(0, idx - 2), idx)
                if str(translated[i] or "").strip() and not is_separator_paragraph(str(translated[i]))
            ]
            after_ctx = [
                str(translated[i]).strip()
                for i in range(idx + 1, min(len(translated), idx + 3))
                if str(translated[i] or "").strip() and not is_separator_paragraph(str(translated[i]))
            ]
            sp_entry = (state.paragraph_speakers or {}).get(str(idx)) if isinstance(state.paragraph_speakers, dict) else None
            sp_hint = ""
            if isinstance(sp_entry, dict) and str(sp_entry.get("status") or "") != "rejected":
                sp_hint = str(sp_entry.get("speaker") or "").strip()

            cfg = self.session.get_config(reload=True)
            translator = self.session.create_translator(cfg)
            result = asyncio.run(
                translator.retranslate_single_paragraph(
                    orig_text,
                    source_type=state.source_type,
                    before_context=before_ctx,
                    after_context=after_ctx,
                    speaker_hint=sp_hint,
                    cancel_event=self.session.cancel_event,
                )
            )
            state.translated_paragraphs[idx] = result.translated
            state.total_tokens = int(state.total_tokens or 0) + int(result.tokens_used or 0)
            state.epub_status = "pending"
            state.export_status = "pending"
            cp_mgr.save(state)
            return _json_ok(
                chapter_id=state.chapter_id,
                paragraph_index=idx,
                text=result.translated,
                model_used=result.model_used,
            )
        except Exception as exc:
            return _json_err(_friendly_error(exc, "Paragraf yeniden çevrilemedi."))

    def export_bilingual_epub(self, chapter_id: str) -> str:
        try:
            from .epub_builder import build_epub_from_state as _build_epub_direct
            cp_mgr = self.session.checkpoint_manager()
            state = cp_mgr.load(chapter_id)
            if state is None:
                return _json_err("Bölüm bulunamadı.", code="not_found")
            if not state.is_complete:
                return _json_err("Yarım kalmış bölümden çift dilli EPUB oluşturulamaz.", code="incomplete")
            out_dir = str(self._root / "output")
            settings = self.session.load_user_settings() or {}
            include_speakers = bool(settings.get("include_speakers_in_epub", True))
            path = _build_epub_direct(
                state,
                output_dir=out_dir,
                relative_chapter_number=state.chapter_key or None,
                log=self.session.logger,
                include_speakers=include_speakers,
                bilingual=True,
            )
            return _json_ok(epub_path=str(Path(path).resolve()))
        except Exception as exc:
            return _json_err(_friendly_error(exc, "Çift dilli EPUB oluşturulamadı."))

    def toggle_read(self, chapter_id: str) -> str:
        try:
            store = self.session.get_read_status_store()
            new_val = bool(store.toggle_read(chapter_id))
            return _json_ok(chapter_id=chapter_id, is_read=new_val)
        except Exception as exc:
            return _json_err(str(exc))

    def save_reader_position(self, chapter_id: str, block_index: int, progress: float) -> str:
        try:
            store = self.session.get_read_status_store()
            store.set_position(chapter_id, block_index=max(0, int(block_index)), progress=max(0.0, min(1.0, float(progress))))
            return _json_ok(saved=True)
        except Exception as exc:
            return _json_err(str(exc))

    def delete_chapter(self, chapter_id: str) -> str:
        with self._lock:
            if self._is_running:
                return _json_err("Aktif çeviri sürerken bölüm silinemez.", code="busy")
        try:
            cp_mgr = self.session.checkpoint_manager()
            cp_mgr.delete(chapter_id)
            return _json_ok(deleted=chapter_id)
        except Exception as exc:
            return _json_err(str(exc))

    def delete_omnibus(self, epub_path: str) -> str:
        try:
            out_dir = (self._root / "output").resolve()
            target = Path(str(epub_path or "")).resolve()
            if target.parent != out_dir or target.suffix.lower() != ".epub":
                return _json_err("Geçersiz Omnibus dosya yolu.", code="invalid_path")
            if target.is_file():
                target.unlink()
            return _json_ok(deleted=str(target))
        except Exception as exc:
            return _json_err(str(exc))

    def export_epub(self, chapter_id: str) -> str:
        return self.rebuild_epub(chapter_id)

    def rebuild_epub(self, chapter_id: str, force: bool = False) -> str:
        try:
            cp_mgr = self.session.checkpoint_manager()
            state = cp_mgr.load(chapter_id)
            if state is None:
                return _json_err("Bölüm bulunamadı.", code="not_found")
            if not state.is_complete:
                return _json_err("Yarım kalmış bölümden EPUB oluşturulamaz; önce çeviriyi tamamlayın.", code="incomplete")
            out_dir = str(self._root / "output")
            rel_key = state.chapter_key or None
            existing = get_epub_path(state, output_dir=out_dir, relative_chapter_number=rel_key)
            if existing.is_file() and not force:
                return _json_ok(epub_path=str(existing))
            settings = self.session.load_user_settings() or {}
            include_speakers = bool(settings.get("include_speakers_in_epub", True))
            path = self.session.build_epub_from_state(
                state,
                output_dir=out_dir,
                relative_chapter_number=rel_key,
                include_speakers=include_speakers,
            )
            return _json_ok(epub_path=str(Path(path).resolve()))
        except Exception as exc:
            return _json_err(str(exc))

    def _find_arc_cover(self, arc_num: int) -> Optional[str]:
        try:
            repo = self.session.get_illustration_repository()
            cache = self.session.get_illustration_cache()
            catalog = repo.get_cached_arc(arc_num)
            items = list(getattr(catalog, "items", None) or [])
            covers = [it for it in items if str(getattr(it, "kind", "")) == "cover"]
            for it in (covers + items)[:4]:
                for tier, attr in (("full", "full_url"), ("thumb", "thumb_url")):
                    url = getattr(it, attr, "")
                    if url:
                        cached = cache.get_cached_path(url, tier=tier)
                        if cached and Path(cached).is_file():
                            return str(cached)
        except Exception:
            pass
        return None

    def build_omnibus(self, source: Any = "syosetu", arc: Any = 10) -> str:
        try:
            if isinstance(source, int) and isinstance(arc, str):
                arc_num = int(source)
                src = "wct" if arc.lower() == "wct" else "syosetu"
            else:
                src = "wct" if str(source).lower() == "wct" else "syosetu"
                arc_num = int(arc)
            cp_mgr = self.session.checkpoint_manager()
            states = [
                cp_mgr.load(s.chapter_id)
                for s in cp_mgr.list_summaries()
                if s.arc_number == arc_num and s.source_type == src and s.is_complete
            ]
            states = [st for st in states if st is not None]
            if not states:
                return _json_err("Bu Arc için tamamlanmış bölüm bulunamadı.", code="empty")
            cover_path = self._find_arc_cover(arc_num)
            settings = self.session.load_user_settings() or {}
            include_speakers = bool(settings.get("include_speakers_in_epub", True))
            out_path = build_arc_omnibus_epub(
                states,
                output_dir=str(self._root / "output"),
                arc_number=arc_num,
                source_type=src,
                cover_path=cover_path,
                include_speakers=include_speakers,
            )
            return _json_ok(epub_path=str(out_path), chapters=len(states))
        except Exception as exc:
            return _json_err(str(exc))

    # ---------------- GALLERY ----------------

    def get_gallery_state(self, arc: int = 10, volume: Optional[int] = None) -> str:
        try:
            repo = self.session.get_illustration_repository()
            cache = self.session.get_illustration_cache()
            arc_num = int(arc)
            vol_filter = int(volume) if (volume is not None and int(volume) > 0) else None
            available_arcs = repo.get_available_arcs() or list(range(1, 11))
            catalog = repo.get_cached_arc(arc_num)
            volumes = list(getattr(catalog, "volumes", None) or repo.get_known_volumes(arc_num) or [])
            raw_items = list(getattr(catalog, "items", None) or [])
            if vol_filter is not None:
                raw_items = [it for it in raw_items if int(getattr(it, "volume", 0)) == vol_filter]

            # Disambiguate duplicate captions within the same volume (e.g. Kapak 1 / Kapak 2)
            pair_totals: Dict[tuple, int] = {}
            for it in raw_items:
                k = (int(getattr(it, "volume", 0) or 0), str(getattr(it, "title", "") or "").strip())
                pair_totals[k] = pair_totals.get(k, 0) + 1
            pair_seen: Dict[tuple, int] = {}

            items = []
            for idx, it in enumerate(raw_items):
                thumb = cache.get_cached_path(it.thumb_url, tier="thumb") if getattr(it, "thumb_url", "") else None
                full = cache.get_cached_path(it.full_url, tier="full") if getattr(it, "full_url", "") else None
                vol_num = int(getattr(it, "volume", 0) or 0)
                base_title = str(getattr(it, "title", "") or "").strip()
                pk = (vol_num, base_title)
                if base_title and pair_totals.get(pk, 0) > 1:
                    pair_seen[pk] = pair_seen.get(pk, 0) + 1
                    display_title = f"{base_title} ({pair_seen[pk]})"
                else:
                    display_title = base_title
                items.append({
                    "id": str(getattr(it, "filename", "") or f"img_{idx}"),
                    "volume": f"Cilt {vol_num}" if vol_num > 0 else "",
                    "volume_number": vol_num,
                    "caption": display_title,
                    "title": display_title,
                    "kind": str(getattr(it, "kind", "illustration")),
                    "thumb_url": str(getattr(it, "thumb_url", "") or ""),
                    "full_url": str(getattr(it, "full_url", "") or ""),
                    "thumb_path": str(thumb) if thumb else "",
                    "full_path": str(full) if full else "",
                })
            stats = cache.stats()
            raw_partials = list(getattr(catalog, "partial_volumes", None) or [])
            if vol_filter is not None:
                raw_partials = [p for p in raw_partials if int(p.get("volume", 0)) == vol_filter]
            return _json_ok(
                arc=arc_num,
                volume=vol_filter or 0,
                available_arcs=available_arcs,
                volumes=volumes,
                cache_files=stats.file_count,
                cache_size_text=_format_file_size(stats.total_bytes),
                partial_volumes=raw_partials,
                needs_refresh=bool(getattr(catalog, "needs_refresh", False)),
                items=items,
            )
        except Exception as exc:
            return _json_err(str(exc))

    def refresh_gallery(self, arc: int = 10, volume: Optional[int] = None, force: bool = True) -> str:
        try:
            repo = self.session.get_illustration_repository()
            repo.refresh_arc(int(arc), force=bool(force))
            return self.get_gallery_state(int(arc), volume=volume)
        except Exception as exc:
            return _json_err(_friendly_error(exc, "Galeri yenilenemedi."))

    def ensure_gallery_image(self, url: str, tier: str = "thumb") -> str:
        try:
            cache = self.session.get_illustration_cache()
            path = cache.fetch_to_cache(url, tier="full" if tier == "full" else "thumb")
            return _json_ok(path=str(path) if path else "")
        except Exception as exc:
            return _json_err(_friendly_error(exc, "Görsel indirilemedi."))

    def clear_gallery_cache(self) -> str:
        try:
            cache = self.session.get_illustration_cache()
            removed = cache.clear()
            return _json_ok(removed=int(removed or 0))
        except Exception as exc:
            return _json_err(str(exc))

    # ---------------- GLOSSARY ----------------

    def get_glossary_entries(
        self,
        filter_mode: str = "all",
        query: str = "",
        limit: int = 300,
        offset: int = 0,
        category: str = "",
    ) -> str:
        try:
            gl = self.session.get_glossary(path=str(self._root / "glossary.json"), lazy_patterns=True)
            all_rows = gl.search(query or "", limit=10000)
            custom_count = sum(1 for _, _, cat in all_rows if cat == "Özel")
            base_count = len(all_rows) - custom_count
            cat_filter = str(category or "").strip().lower()
            filtered = []
            for src_term, tr_term, cat in all_rows:
                is_custom = (cat == "Özel")
                if filter_mode == "custom" and not is_custom:
                    continue
                if filter_mode == "base" and is_custom:
                    continue
                if cat_filter and cat_filter != "all" and cat.lower() != cat_filter:
                    continue
                filtered.append({
                    "src": src_term,
                    "tr": tr_term,
                    "category": cat,
                    "category_label": _CATEGORY_TR_MAP.get(cat, cat),
                    "is_custom": is_custom,
                })
            total = len(filtered)
            start = max(0, int(offset))
            page_size = max(1, int(limit))
            page_items = filtered[start: start + page_size]
            return _json_ok(
                total=total,
                total_all=len(all_rows),
                custom_count=custom_count,
                base_count=base_count,
                has_more=(start + len(page_items)) < total,
                items=page_items,
            )
        except Exception as exc:
            return _json_err(str(exc))

    def upsert_glossary_term(self, src: str, tr: str, category: str = "terms", previous_src: str = "") -> str:
        try:
            gl = self.session.get_glossary(path=str(self._root / "glossary.json"), lazy_patterns=True)
            s, t = str(src or "").strip(), str(tr or "").strip()
            prev = str(previous_src or "").strip()
            if not s or not t:
                return _json_err("Kaynak ve Türkçe karşılık boş olamaz.", code="invalid")
            gl._refresh_user_terms()
            if (not prev or prev == s) and s not in gl.user_custom_terms:
                base_entry = getattr(gl, "_base_jp_to_tr", {}).get(s)
                if base_entry is not None and str(base_entry[0]).strip() == t:
                    return _json_ok(src=s, tr=t, unchanged=True)
            added = gl.add_user_terms([(s, t)], strict_auto=False)
            if not added:
                return _json_err("Geçersiz terim formatı (çok kısa/uzun veya geçersiz karakterler).", code="invalid")
            if prev and prev != s:
                gl.remove_user_term(prev)
            return _json_ok(src=s, tr=t)
        except Exception as exc:
            return _json_err(_friendly_error(exc, "Terim kaydedilemedi."))

    def delete_glossary_term(self, src: str) -> str:
        try:
            gl = self.session.get_glossary(path=str(self._root / "glossary.json"), lazy_patterns=True)
            removed = gl.remove_user_term(str(src or "").strip())
            return _json_ok(removed=bool(removed))
        except Exception as exc:
            return _json_err(str(exc))

    def export_user_glossary_json(self) -> str:
        try:
            gl = self.session.get_glossary(path=str(self._root / "glossary.json"), lazy_patterns=True)
            gl._refresh_user_terms()
            payload = {
                "schema_version": 1,
                "terms": dict(sorted(gl.user_custom_terms.items(), key=lambda kv: kv[0].lower())),
            }
            return _json_ok(
                count=len(payload["terms"]),
                json_text=json.dumps(payload, ensure_ascii=False, indent=2),
            )
        except Exception as exc:
            return _json_err(str(exc))

    def import_user_glossary_json(self, raw_json: str) -> str:
        try:
            gl = self.session.get_glossary(path=str(self._root / "glossary.json"), lazy_patterns=True)
            raw = json.loads(str(raw_json or ""))
            if isinstance(raw, dict) and isinstance(raw.get("terms"), dict):
                mapping = raw["terms"]
            elif isinstance(raw, dict):
                mapping = raw
            else:
                return _json_err("Sözlük JSON biçimi geçersiz.", code="invalid")
            pairs = [
                (str(k).strip(), str(v).strip())
                for k, v in mapping.items()
                if isinstance(k, str) and isinstance(v, str) and k.strip() and v.strip()
            ]
            if not pairs:
                return _json_err("İçe aktarılacak geçerli terim bulunamadı.", code="empty")
            added = gl.add_user_terms(pairs, strict_auto=False)
            return _json_ok(imported=len(added))
        except Exception as exc:
            return _json_err(str(exc))

    def audit_user_glossary(self) -> str:
        try:
            from .glossary_audit import audit_user_glossary as _run_audit
            from .model_discovery import build_smart_api_manager

            gl = self.session.get_glossary(path=str(self._root / "glossary.json"), lazy_patterns=True)
            cfg = self.session.get_config(reload=True)
            api_mgr = None
            if self._all_api_keys(cfg):
                try:
                    api_mgr, _ = build_smart_api_manager(
                        cfg, self._root, log=self.session.logger, purpose="Özel sözlük denetimi"
                    )
                except Exception:
                    api_mgr = None
            report = asyncio.run(
                _run_audit(
                    gl,
                    api_mgr=api_mgr,
                    rate_limiter=self.session.rate_limiter,
                    post=getattr(self.session, "post_json", None),
                    log=self.session.logger,
                )
            )
            return _json_ok(**report.to_dict())
        except Exception as exc:
            return _json_err(_friendly_error(exc, "Sözlük denetimi başarısız."))

    def apply_glossary_audit(self, actions_json: str) -> str:
        try:
            from .glossary_audit import apply_audit_actions

            gl = self.session.get_glossary(path=str(self._root / "glossary.json"), lazy_patterns=True)
            raw = json.loads(str(actions_json or "[]"))
            if not isinstance(raw, list):
                return _json_err("Denetim işlem listesi geçersiz.", code="invalid")
            res = apply_audit_actions(gl, raw)
            return _json_ok(**res, custom_count=len(gl.user_custom_terms))
        except Exception as exc:
            return _json_err(str(exc))

    def get_glossary_sync_status(self) -> str:
        try:
            mgr = self.session.get_glossary_sync_manager()
            st = mgr.get_status()
            countdown = str(getattr(st, "countdown_text", "") or "").strip()
            summary = getattr(st, "last_summary", None)
            parts = []
            detail_parts = []
            if isinstance(summary, dict):
                added = int(summary.get("added_terms", 0) or 0)
                conflicts = int(summary.get("resolved_conflicts", 0) or 0)
                voices = int(summary.get("updated_voices", 0) or 0)
                err = str(summary.get("error", "") or "").strip()
                if err:
                    parts.append(f"Son hata: {err}")
                else:
                    if added > 0:
                        parts.append(f"+{added} terim")
                    if conflicts > 0:
                        parts.append(f"{conflicts} çakışma")
                    if voices > 0:
                        parts.append(f"{voices} karakter")
                wct_cur = summary.get("wct_cursor")
                syo_cur = summary.get("syosetu_cursor")
                if isinstance(wct_cur, dict) and wct_cur.get("arc"):
                    detail_parts.append(f"WCT Arc {wct_cur.get('arc')}/{wct_cur.get('chapter_key', '?')}")
                if isinstance(syo_cur, dict) and syo_cur.get("arc"):
                    detail_parts.append(f"Syosetu Arc {syo_cur.get('arc')}/{syo_cur.get('chapter_key', '?')}")
            if countdown:
                parts.append(countdown)
            label = " · ".join(parts) if parts else "Otomatik tarama hazır"
            detail = " · ".join(detail_parts)
            return _json_ok(status={
                "label": label,
                "detail": detail,
                "is_due": bool(getattr(st, "is_due", False)),
                "countdown_text": countdown,
            })
        except Exception as exc:
            return _json_err(str(exc))

    def sync_glossary_now(self, force: bool = True) -> str:
        try:
            mgr = self.session.get_glossary_sync_manager()
            res = mgr.sync_now(force=bool(force))
            err = str(getattr(res, "error", "") or "").strip()
            if err:
                return _json_err(_friendly_error(RuntimeError(err), "Tarama başarısız."))
            summary = str(getattr(res, "summary_text", "") or "").strip() or "Sözlük taraması tamamlandı"
            return _json_ok(
                summary=summary,
                added_terms=int(getattr(res, "added_terms", 0) or 0),
                updated_voices=int(getattr(res, "updated_voices", 0) or 0),
            )
        except Exception as exc:
            return _json_err(_friendly_error(exc, "Tarama başarısız."))

    # ---------------- SETTINGS & UPDATES ----------------

    def _model_rpms(self, models: List[str], global_rpm: Optional[int] = None) -> Dict[str, int]:
        from .model_discovery import effective_model_rpm
        if global_rpm is None:
            try:
                settings = self.session.load_user_settings() or {}
                global_rpm = int(settings.get("rpm", 12) or 12)
            except Exception:
                global_rpm = 12
        return {m: effective_model_rpm(m, global_rpm) for m in models}

    def get_settings_snapshot(self) -> str:
        try:
            from .ai_providers import get_provider_spec, provider_options_payload
            from .model_discovery import classify_model_tier
            settings = self.session.load_user_settings() or {}
            active_prov = self._active_provider(settings)
            prov_spec = get_provider_spec(active_prov)
            secret_err = ""
            try:
                cfg = self.session.get_config(reload=True)
                entries = [e for e in getattr(cfg, "api_keys", ()) if getattr(e, "key", "")]
            except SecretStorageError as exc:
                cfg = None
                entries = []
                secret_err = str(exc)
            models = self._current_models(cfg)
            usage_by_key = self.session.get_api_keys_usage_summaries(
                [str(entry.key) for entry in entries],
                models,
            )
            masked_keys = []
            for idx, entry in enumerate(entries, start=1):
                k = str(entry.key)
                usage = usage_by_key.get(k) or {}
                limit = int(getattr(entry, "daily_limit", 2000) or 2000)
                daily_reqs = int(usage.get("daily_requests", usage.get("requests", 0)) or 0)
                daily_toks = int(usage.get("daily_tokens", 0) or 0)
                total_reqs = int(usage.get("total_requests", daily_reqs) or 0)
                total_toks = int(usage.get("total_tokens", usage.get("tokens", 0)) or 0)
                masked_keys.append({
                    "index": idx - 1,
                    "label": f"Anahtar #{idx} · {_mask_key(k)}",
                    "requests": daily_reqs,
                    "daily_limit": limit,
                    "tokens": total_toks,
                    "daily_requests": daily_reqs,
                    "daily_tokens": daily_toks,
                    "total_requests": total_reqs,
                    "total_tokens": total_toks,
                    "failed_requests": int(usage.get("failed_requests", 0) or 0),
                    "unknown_requests": int(usage.get("unknown_requests", 0) or 0),
                    "is_disabled": bool(usage.get("is_disabled", False)),
                    "cooldown_seconds": int(usage.get("cooldown_seconds", 0) or 0),
                    "effective_cooldown_seconds": int(usage.get("effective_cooldown_seconds", 0) or 0),
                    "blocked_models_count": int(usage.get("blocked_models_count", 0) or 0),
                    "block_reason": str(usage.get("block_reason") or ""),
                    "status_code": str(usage.get("status_code") or "active"),
                    "status_label": str(usage.get("status_label") or "Aktif"),
                })
            interval_hours = int(settings.get("update_check_interval_hours", 0) or 0)
            rpm_val = int(settings.get("rpm", getattr(getattr(cfg, "rate_limit", None), "rpm", 12)) or 12)
            model_mode = str(settings.get("model_mode") or "quality").lower()
            if model_mode not in ("quality", "quota", "custom"):
                model_mode = "quality"
            disc_mgr = self.session.get_model_discovery_manager()
            tr_think = str(settings.get("translation_thinking_level") or "low")
            spk_think = str(settings.get("speaker_thinking_level") or tr_think or "low")
            return _json_ok(
                version=__version__,
                secret_storage_error=secret_err,
                ai_provider=active_prov,
                ai_provider_label=prov_spec.label,
                custom_api_base_url=str(settings.get("custom_api_base_url") or ""),
                provider_options=provider_options_payload(),
                ui_theme=str(settings.get("ui_theme") or "emilia"),
                ui_reader_theme=str(settings.get("ui_reader_theme") or "same"),
                ui_reader_font_size=int(settings.get("ui_reader_font_size") or 16),
                rpm=rpm_val,
                update_check_interval_hours=interval_hours,
                update_check_interval_label=get_interval_label(interval_hours),
                interval_options=[{"hours": h, "label": lbl} for h, lbl in CHECK_INTERVAL_OPTIONS],
                api_keys=masked_keys,
                models=models,
                model_mode=model_mode,
                auto_update_models=bool(settings.get("auto_update_models", True)),
                auto_tag_speakers=bool(settings.get("auto_tag_speakers", False)),
                include_speakers_in_epub=bool(settings.get("include_speakers_in_epub", True)),
                include_bilingual_epub=bool(settings.get("include_bilingual_epub", False)),
                advanced_quality_mode=bool(settings.get("advanced_quality_mode", False)),
                layer_c_pre_speaker=bool(settings.get("layer_c_pre_speaker", True)),
                layer_c_selective_polish=bool(settings.get("layer_c_selective_polish", True)),
                translation_thinking_level=tr_think,
                speaker_thinking_level=spk_think,
                translation_batch_chars=int(settings.get("translation_batch_chars") or 5000),
                translation_chunk_size=int(settings.get("translation_chunk_size") or 18),
                speaker_window_size=int(settings.get("speaker_window_size") or 80),
                model_tiers={m: classify_model_tier(m) for m in models},
                model_rpms=self._model_rpms(models, rpm_val),
                models_last_discovered_at=disc_mgr.get_last_checked_iso(),
            )
        except Exception as exc:
            return _json_err(str(exc))

    def set_ai_provider(self, provider: str) -> str:
        with self._lock:
            if self._is_running:
                return _json_err("Aktif çeviri sürerken yapay zeka sağlayıcısı değiştirilemez.", code="busy")
        try:
            from .ai_providers import PROVIDERS
            norm = str(provider or "").strip().lower()
            if norm not in PROVIDERS:
                return _json_err("Geçersiz sağlayıcı seçimi.", code="invalid")
            if not self.session.save_user_setting("ai_provider", norm):
                return _json_err("Sağlayıcı kaydedilemedi.", code="save_failed")
            cfg = self.session.get_config(reload=True)
            models = self._current_models(cfg)
            with self._lock:
                if not self._is_running:
                    self._progress["active_model"] = models[0] if models else ""
            return self.get_settings_snapshot()
        except Exception as exc:
            return _json_err(str(exc))

    def save_setting(self, key: str, value_json: str) -> str:
        try:
            val = json.loads(value_json)
            k = str(key)
            if k == "rpm":
                ok = self.session.save_user_rpm(int(val))
            else:
                ok = self.session.save_user_setting(k, val)
            if not ok:
                return _json_err("Ayar kaydedilemedi.", code="save_failed")
            return _json_ok(key=k, value=val)
        except Exception as exc:
            return _json_err(str(exc))

    def add_api_key(self, key: str) -> str:
        try:
            raw_parts = re.split(r"[,\n\r]+", str(key or ""))
            incoming = [p.strip() for p in raw_parts if p.strip()]
            if not incoming:
                return _json_err("API anahtarı boş olamaz.", code="invalid")
            for item in incoming:
                if not _API_KEY_TOKEN_RE.fullmatch(item):
                    return _json_err(
                        "Geçersiz API anahtarı biçimi. Anahtar 16–128 karakter olmalı; boşluk, bağlantı veya özel sembol içermemelidir.",
                        code="invalid",
                    )
            try:
                cfg = self.session.get_config(reload=True)
                existing = list(self._all_api_keys(cfg))
            except SecretStorageError:
                existing = []
            merged = list(existing)
            added = 0
            for item in incoming:
                if item not in merged:
                    merged.append(item)
                    added += 1
            if added == 0:
                return _json_err("Bu API anahtarı zaten kayıtlı.", code="duplicate")
            provider = self._active_provider()
            ok = self.session.save_provider_api_keys(provider, ",".join(merged))
            if not ok:
                return _json_err("API anahtarı kaydedilemedi.", code="save_failed")
            return self.get_settings_snapshot()
        except Exception as exc:
            return _json_err(str(exc))

    def delete_api_key(self, index: int) -> str:
        try:
            provider = self._active_provider()
            try:
                cfg = self.session.get_config(reload=True)
                keys = list(self._all_api_keys(cfg))
            except SecretStorageError:
                ok = bool(self.session.clear_provider_api_keys(provider))
                if not ok:
                    return _json_err("Bozuk API anahtarı dosyası temizlenemedi.", code="clear_failed")
                return self.get_settings_snapshot()
            idx = int(index)
            if idx < 0 or idx >= len(keys):
                return _json_err("Geçersiz anahtar sırası.", code="invalid_index")
            remaining = [k for i, k in enumerate(keys) if i != idx]
            if remaining:
                ok = self.session.save_provider_api_keys(provider, ",".join(remaining))
                if not ok:
                    return _json_err("API anahtarı güncellenemedi.", code="save_failed")
            else:
                ok = bool(self.session.clear_provider_api_keys(provider))
                if not ok:
                    return _json_err("API anahtarı silinemedi.", code="clear_failed")
            return self.get_settings_snapshot()
        except Exception as exc:
            return _json_err(str(exc))

    def reenable_api_blocks(self, clear_cooldowns: bool = True) -> str:
        try:
            cfg = self.session.get_config(reload=True)
            keys = self._all_api_keys(cfg)
            models = self._current_models(cfg)
            all_models = list(dict.fromkeys(models))
            if self._active_provider() == "gemini":
                try:
                    from .config import DEFAULT_GEMINI_MODELS
                    from .model_discovery import ModelDiscoveryManager, select_smart_models
                    cached = ModelDiscoveryManager(self._root).get_cached_models()
                    smart_models = select_smart_models(
                        all_models, cached_models=cached, defaults=DEFAULT_GEMINI_MODELS
                    )
                    for sm in smart_models:
                        if sm not in all_models:
                            all_models.append(sm)
                except Exception:
                    pass
            candidates = [(k, m) for k in keys for m in all_models]
            if not candidates:
                return _json_err("Kayıtlı API anahtarı bulunamadı.", code="empty")
            budget = APIBudget(self._root)
            reopened = budget.reenable(candidates, clear_cooldowns=bool(clear_cooldowns))
            return _json_ok(reopened=int(reopened), cleared_cooldowns=bool(clear_cooldowns))
        except Exception as exc:
            return _json_err(str(exc))

    def test_api_key(self, index: int, *, http_request=None) -> str:
        """Lightweight 0-generation-quota probe verifying a stored API key."""
        with self._lock:
            if self._is_running:
                return _json_err("Aktif çeviri sürerken anahtar test edilemez.", code="busy")
        try:
            provider = self._active_provider()
            cfg = self.session.get_config(reload=True)
            keys = self._all_api_keys(cfg)
            idx = int(index)
            if idx < 0 or idx >= len(keys):
                return _json_err("Geçersiz anahtar sırası.", code="invalid_index")
            key = keys[idx]
            models = self._current_models(cfg)
            if provider == "gemini":
                url = "https://generativelanguage.googleapis.com/v1beta/models"
                headers = {"x-goog-api-key": key, "Accept": "application/json"}
            elif provider == "deepseek":
                url = "https://api.deepseek.com/v1/models"
                headers = {"Authorization": f"Bearer {key}", "Accept": "application/json"}
            else:
                url = "https://openrouter.ai/api/v1/auth/key"
                headers = {"Authorization": f"Bearer {key}", "Accept": "application/json"}

            if http_request is None:
                from .http_pool import pooled_request_bytes
                req_fn = pooled_request_bytes
            else:
                req_fn = http_request

            status, _resp_headers, _raw = req_fn("GET", url, headers=headers, body=None, timeout=15.0)
            budget = APIBudget(self._root)
            if 200 <= status < 300:
                if models:
                    budget.reenable([(key, m) for m in models], clear_cooldowns=True)
                else:
                    budget.reenable([(key, "__key__")], clear_cooldowns=True)
                return _json_ok(valid=True, status_code="active", message="Anahtar geçerli ve kullanıma hazır.")
            if status in (401, 403):
                budget.block(key, models[0] if models else "__key__", disabled=True, whole_key=True, reason="auth_invalid")
                return _json_ok(
                    valid=False,
                    category="auth_invalid",
                    status_code="auth_invalid",
                    message=f"Anahtar geçersiz veya yetkisiz (HTTP {status}).",
                )
            if status == 402:
                budget.block(key, models[0] if models else "__key__", seconds=1800.0, whole_key=True, reason="billing_empty")
                return _json_ok(
                    valid=False,
                    category="billing_empty",
                    status_code="billing_empty",
                    message="Hesap bakiyesi yetersiz (HTTP 402).",
                )
            if status == 429:
                return _json_ok(
                    valid=True,
                    category="rpm_limit",
                    status_code="cooldown",
                    message="Anahtar geçerli ancak şu an hız/kota sınırında (HTTP 429).",
                )
            return _json_err(f"Sağlayıcı beklenmeyen bir yanıt döndürdü (HTTP {status}).", code="http_error")
        except SecretStorageError as exc:
            return _json_err(
                f"API anahtar deposu okunamadı; Ayarlar'dan anahtarınızı yeniden ekleyin. ({exc})",
                code="secret_storage_error",
            )
        except Exception as exc:
            return _json_err(_friendly_error(exc, "Bağlantı kurulamadı."))

    def save_models(self, models_json: str) -> str:
        with self._lock:
            if self._is_running:
                return _json_err("Aktif çeviri sürerken model listesi değiştirilemez.", code="busy")
        try:
            from .model_discovery import classify_model_tier
            models = json.loads(models_json)
            if not isinstance(models, list) or not models:
                return _json_err("En az bir model gerekli.", code="invalid")
            cleaned = []
            for m in models:
                s = str(m).strip()
                if not s:
                    continue
                if not _MODEL_NAME_RE.match(s):
                    return _json_err(f"Geçersiz model adı: {s}", code="invalid")
                if s not in cleaned:
                    cleaned.append(s)
            if not cleaned:
                return _json_err("En az bir model gerekli.", code="invalid")
            provider = self._active_provider()
            ok = self.session.save_provider_models(provider, cleaned)
            if not ok:
                return _json_err("Model listesi kaydedilemedi.", code="save_failed")
            with self._lock:
                if not self._is_running and cleaned:
                    self._progress["active_model"] = cleaned[0]
            self.session.save_user_setting("model_mode", "custom")
            return _json_ok(
                models=cleaned,
                model_mode="custom",
                model_tiers={m: classify_model_tier(m) for m in cleaned},
                model_rpms=self._model_rpms(cleaned),
            )
        except Exception as exc:
            return _json_err(str(exc))

    def set_model_mode(self, mode: str) -> str:
        with self._lock:
            if self._is_running:
                return _json_err("Aktif çeviri sürerken model modu değiştirilemez.", code="busy")
        try:
            from .model_discovery import classify_model_tier, sort_models_for_mode
            norm_mode = str(mode or "").strip().lower()
            if norm_mode not in ("quality", "quota", "custom"):
                return _json_err("Geçersiz model modu.", code="invalid")
            provider = self._active_provider()
            models = self._current_models()
            if norm_mode in ("quality", "quota") and provider == "gemini" and models:
                models = sort_models_for_mode(models, norm_mode)
                if not self.session.save_user_models(models):
                    return _json_err("Model sırası kaydedilemedi.", code="save_failed")
            with self._lock:
                if not self._is_running:
                    self._progress["active_model"] = models[0] if models else ""
            self.session.save_user_setting("model_mode", norm_mode)
            return _json_ok(
                models=models,
                model_mode=norm_mode,
                model_tiers={m: classify_model_tier(m) for m in models},
                model_rpms=self._model_rpms(models),
            )
        except Exception as exc:
            return _json_err(str(exc))

    def discover_models(self, force: bool = True) -> str:
        with self._lock:
            if self._is_running:
                return _json_err("Aktif çeviri sürerken modeller taranamaz.", code="busy")
        try:
            from .model_discovery import classify_model_tier
            provider = self._active_provider()
            if provider != "gemini":
                return _json_err(
                    "Otomatik model taraması yalnızca Google Gemini için desteklenir; bu sağlayıcıda 'Model Ekle' ile model ekleyebilirsiniz.",
                    code="unsupported_provider",
                )
            try:
                cfg = self.session.get_config(reload=True)
            except SecretStorageError as exc:
                return _json_err(
                    f"API anahtar deposu okunamadı; Ayarlar'dan anahtarınızı yeniden ekleyin. ({exc})",
                    code="secret_storage_error",
                )
            keys = self._all_api_keys(cfg)
            if not keys:
                return _json_err("Modelleri taramak için önce en az bir Gemini API anahtarı ekleyin.", code="no_api_key")
            settings = self.session.load_user_settings() or {}
            mode = str(settings.get("model_mode") or "quality").lower()
            current_models = self._current_models(cfg)
            disc_mgr = self.session.get_model_discovery_manager()
            res = disc_mgr.discover_and_merge(keys, current_models, mode=mode, force=bool(force))
            if res.get("error") and not res.get("updated"):
                return _json_err(str(res["error"]), code="no_models")
            models = list(res.get("models") or current_models)
            if res.get("updated"):
                self.session.save_user_models(models)
                try:
                    budget = APIBudget(self._root)
                    budget.reenable([(k, m) for k in keys for m in models], clear_cooldowns=False)
                except Exception:
                    pass
                with self._lock:
                    if not self._is_running and models:
                        self._progress["active_model"] = models[0]
            return _json_ok(
                updated=bool(res.get("updated")),
                models=models,
                model_mode=mode,
                model_tiers={m: classify_model_tier(m) for m in models},
                model_rpms=self._model_rpms(models),
                probed_count=int(res.get("probed_count") or 0),
                selected_count=int(res.get("selected_count") or 0),
                last_checked_at=str(res.get("last_checked_at") or ""),
            )
        except Exception as exc:
            return _json_err(_friendly_error(exc, "Modeller taranamadı."))

    def auto_refresh_models_if_due(self) -> str:
        with self._lock:
            if self._is_running:
                return _json_ok(updated=False, skipped="busy")
        try:
            settings = self.session.load_user_settings() or {}
            if self._active_provider(settings) != "gemini":
                return _json_ok(updated=False, skipped="non_gemini_provider")
            if not bool(settings.get("auto_update_models", True)):
                return _json_ok(updated=False, skipped="disabled")
            disc_mgr = self.session.get_model_discovery_manager()
            if not disc_mgr.is_due():
                return _json_ok(updated=False, skipped="fresh", last_checked_at=disc_mgr.get_last_checked_iso())
            try:
                cfg = self.session.get_config(reload=True)
            except SecretStorageError:
                return _json_ok(updated=False, skipped="secret_error")
            if not self._all_api_keys(cfg):
                return _json_ok(updated=False, skipped="no_api_key")
            return self.discover_models(force=False)
        except Exception as exc:
            return _json_err(str(exc))

    def add_model(self, model_name: str) -> str:
        with self._lock:
            if self._is_running:
                return _json_err("Aktif çeviri sürerken model eklenemez.", code="busy")
        try:
            from .model_discovery import classify_model_tier
            provider = self._active_provider()
            clean = str(model_name or "").strip()
            if not clean or not _MODEL_NAME_RE.match(clean):
                sample = (
                    "deepseek/deepseek-chat"
                    if provider == "openrouter"
                    else ("deepseek-flash" if provider == "deepseek" else "gemini-2.5-flash")
                )
                return _json_err(f"Geçerli bir model adı girin (ör: {sample}).", code="invalid")
            models = self._current_models()
            if clean in models:
                return _json_err("Bu model zaten listede var.", code="duplicate")
            updated = models + [clean]
            if not self.session.save_provider_models(provider, updated):
                return _json_err("Model kaydedilemedi.", code="save_failed")
            with self._lock:
                if not self._is_running and updated:
                    self._progress["active_model"] = updated[0]
            self.session.save_user_setting("model_mode", "custom")
            return _json_ok(
                models=updated,
                model_mode="custom",
                model_tiers={m: classify_model_tier(m) for m in updated},
                model_rpms=self._model_rpms(updated),
            )
        except Exception as exc:
            return _json_err(str(exc))

    def delete_model(self, model_name: str) -> str:
        with self._lock:
            if self._is_running:
                return _json_err("Aktif çeviri sürerken model silinemez.", code="busy")
        try:
            from .model_discovery import classify_model_tier
            provider = self._active_provider()
            clean = str(model_name or "").strip()
            models = self._current_models()
            if clean not in models:
                return _json_err("Model listede bulunamadı.", code="not_found")
            if len(models) <= 1 and provider != "openrouter":
                return _json_err("En az bir model listede kalmalıdır.", code="last_model")
            updated = [m for m in models if m != clean]
            if not self.session.save_provider_models(provider, updated):
                return _json_err("Model silinemedi.", code="save_failed")
            with self._lock:
                if not self._is_running:
                    self._progress["active_model"] = updated[0] if updated else ""
            return _json_ok(
                models=updated,
                model_tiers={m: classify_model_tier(m) for m in updated},
                model_rpms=self._model_rpms(updated),
            )
        except Exception as exc:
            return _json_err(str(exc))

    def reset_models(self) -> str:
        with self._lock:
            if self._is_running:
                return _json_err("Aktif çeviri sürerken modeller sıfırlanamaz.", code="busy")
        try:
            from .ai_providers import get_provider_spec
            from .model_discovery import classify_model_tier, sort_models_for_mode
            settings = self.session.load_user_settings() or {}
            provider = self._active_provider(settings)
            mode = str(settings.get("model_mode") or "quality").lower()
            target_mode = mode if mode in ("quality", "quota") else "quality"
            if provider == "gemini":
                defaults = sort_models_for_mode(DEFAULT_GEMINI_MODELS, target_mode)
            else:
                defaults = list(get_provider_spec(provider).default_models)
            if not self.session.save_provider_models(provider, defaults):
                return _json_err("Varsayılan modeller kaydedilemedi.", code="save_failed")
            with self._lock:
                if not self._is_running:
                    self._progress["active_model"] = defaults[0] if defaults else ""
            if mode == "custom":
                self.session.save_user_setting("model_mode", "quality")
            return _json_ok(
                models=defaults,
                model_mode=target_mode,
                model_tiers={m: classify_model_tier(m) for m in defaults},
                model_rpms=self._model_rpms(defaults),
            )
        except Exception as exc:
            return _json_err(str(exc))

    def check_new_chapters_now(self) -> str:
        try:
            res = self.session.check_for_new_chapters()
            has_wct = bool(getattr(res, "has_new_wct", False))
            has_syo = bool(getattr(res, "has_new_syosetu", False))
            pending = int(getattr(res, "pending_count", 0) or 0)
            wct_latest = str(getattr(res, "wct_latest", "0") or "0")
            syo_latest = str(getattr(res, "syosetu_latest", "0") or "0")
            wct_arc = int(getattr(res, "wct_arc", 0) or getattr(res, "arc_number", 0) or 0)
            syo_arc = int(getattr(res, "syosetu_arc", 0) or getattr(res, "arc_number", 0) or 0)
            notif_title = str(getattr(res, "notification_title", "") or "")
            notif_body = str(getattr(res, "notification_body", "") or "")
            warnings = list(getattr(res, "catalog_warnings", ()) or ())

            new_count = pending
            if new_count == 0:
                new_count = (1 if has_wct else 0) + (1 if has_syo else 0)

            parts = []
            if has_wct:
                parts.append(f"WCT Arc {wct_arc} Blm {wct_latest}")
            if has_syo:
                parts.append(f"Syosetu Arc {syo_arc} Blm {syo_latest}")

            src_names = {"wct": "WCT", "syosetu": "Syosetu"}
            if parts:
                summary = "Yeni bölüm: " + " · ".join(parts)
            elif new_count > 0:
                summary = f"{new_count} yeni bölüm bulundu!"
            elif warnings:
                warn_labels = [src_names.get(str(w).lower(), str(w).upper()) for w in warnings]
                warn_txt = " ve ".join(warn_labels) + " kaynağına erişilemedi."
                if "syosetu" not in [str(w).lower() for w in warnings] and syo_arc > 0 and syo_latest != "0":
                    summary = f"Syosetu güncel (Arc {syo_arc} Blm {syo_latest}). {warn_txt}"
                elif "wct" not in [str(w).lower() for w in warnings] and wct_arc > 0 and wct_latest != "0":
                    summary = f"WCT güncel (Arc {wct_arc} Blm {wct_latest}). {warn_txt}"
                else:
                    summary = f"Kontrol uyarısı: {warn_txt}"
            else:
                summary = "Yeni bölüm bulunamadı."

            return _json_ok(
                summary=summary,
                new_count=new_count,
                has_new=bool(has_wct or has_syo or new_count > 0),
                notification_title=notif_title,
                notification_body=notif_body,
            )
        except Exception as exc:
            return _json_err(_friendly_error(exc, "Yeni bölüm kontrolü başarısız."))

    def ack_new_chapter_notifications(self) -> str:
        try:
            tracker = ReleaseTracker(self._root)
            pending_before = len(tracker.pending())
            delivered = bool(tracker.deliver(lambda _title, _body: True))
            return _json_ok(acked=pending_before if delivered else 0)
        except Exception as exc:
            return _json_err(str(exc))

    def check_app_update_now(self, force: bool = True) -> str:
        try:
            mgr = self.session.get_app_update_manager()
            res = mgr.check_for_update(__version__, force=bool(force))
            if res is None:
                return _json_ok(has_update=False, dismissed=False, current_version=__version__)
            err = str(getattr(res, "error", "") or "").strip()
            raw_has_upd = bool(getattr(res, "update_available", False))
            is_dismissed = bool(getattr(res, "dismissed", False))
            has_upd = bool(raw_has_upd and (bool(force) or not is_dismissed))
            if err and not has_upd:
                return _json_err(_friendly_error(RuntimeError(err), "Güncelleme kontrol edilemedi."))
            rel = getattr(res, "release", None)
            if rel is not None:
                self._last_release_info = rel
            return _json_ok(
                has_update=has_upd,
                dismissed=is_dismissed,
                current_version=__version__,
                latest_version=str(getattr(rel, "version", "") or getattr(rel, "tag_name", "") or ""),
                release_url=str(getattr(rel, "html_url", "") or ""),
                apk_url=str(getattr(rel, "apk_url", "") or ""),
                notes=str(getattr(rel, "body", "") or ""),
            )
        except Exception as exc:
            return _json_err(_friendly_error(exc, "Güncelleme kontrol edilemedi."))

    def download_app_update(self, progress_cb=None) -> str:
        try:
            mgr = self.session.get_app_update_manager()
            rel = self._last_release_info
            if rel is None:
                cached = mgr.get_cached_result(__version__)
                rel = getattr(cached, "release", None)
            if rel is None or not getattr(rel, "apk_url", ""):
                return _json_err("İndirilebilir APK bağlantısı bulunamadı.", code="no_apk")

            last_pct = {"val": -1}

            def _on_prog(downloaded: int, total: int):
                pct = int(round((downloaded / total) * 100)) if total > 0 else 0
                pct = max(0, min(100, pct))
                if pct == last_pct["val"] and pct < 100:
                    return
                last_pct["val"] = pct
                payload = json.dumps({
                    "percent": pct,
                    "downloaded_mb": round(downloaded / (1024 * 1024), 1),
                    "total_mb": round(total / (1024 * 1024), 1) if total > 0 else 0.0,
                })
                if progress_cb is not None:
                    try:
                        if hasattr(progress_cb, "onEvent"):
                            progress_cb.onEvent(payload)
                        elif callable(progress_cb):
                            progress_cb(payload)
                    except Exception:
                        pass

            apk_path, sha_verified = mgr.download_apk(
                rel,
                self._root / "updates",
                progress_callback=_on_prog,
            )
            return _json_ok(apk_path=str(Path(apk_path).resolve()), sha256_verified=bool(sha_verified))
        except Exception as exc:
            return _json_err(_friendly_error(exc, "APK indirilemedi."))

    def dismiss_app_update(self, version: str) -> str:
        try:
            mgr = self.session.get_app_update_manager()
            mgr.dismiss_version(str(version or "").strip())
            return _json_ok(dismissed=str(version or "").strip())
        except Exception as exc:
            return _json_err(str(exc))

    # ---------------- BACKUP, RESTORE & DIAGNOSTICS ----------------

    def create_backup_archive(self, include_epubs: bool = False) -> str:
        try:
            from .backup_manager import create_backup_zip
            backups_dir = self._root / "backups"
            backups_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            dest = backups_dir / f"EMT_Backup_v{__version__}_{stamp}.zip"
            info = create_backup_zip(self._root, dest, include_epubs=bool(include_epubs))
            # Keep only the latest 3 backup files in app storage to avoid disk bloat.
            old_files = sorted(backups_dir.glob("EMT_Backup_*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
            for stale in old_files[3:]:
                try:
                    stale.unlink()
                except OSError:
                    pass
            return _json_ok(**info)
        except Exception as exc:
            return _json_err(str(exc))

    def restore_backup_archive(self, zip_path: str) -> str:
        try:
            from .backup_manager import restore_backup_zip
            with self._lock:
                if self._is_running:
                    return _json_err("Aktif çeviri sürerken yedek geri yüklenemez.", code="busy")
                if not self.session.translation_lock.acquire(blocking=False):
                    return _json_err("Aktif çeviri sürerken yedek geri yüklenemez.", code="busy")
            try:
                info = restore_backup_zip(self._root, Path(str(zip_path or "")))
                # Refresh in-memory glossary/TOC/config caches after restore
                try:
                    self.session.get_config(reload=True)
                except Exception:
                    pass
                return _json_ok(**info)
            finally:
                self.session.translation_lock.release()
        except Exception as exc:
            return _json_err(str(exc))

    def export_diagnostics_report(self, device_info_json: str = "") -> str:
        try:
            from .backup_manager import build_diagnostics_text
            device_info: Dict[str, Any] = {}
            if str(device_info_json or "").strip():
                try:
                    parsed = json.loads(device_info_json)
                    if isinstance(parsed, dict):
                        device_info = parsed
                except Exception:
                    pass
            settings = self.session.load_user_settings() or {}
            safe_settings = {
                k: v for k, v in settings.items()
                if "key" not in str(k).lower() and "secret" not in str(k).lower() and "token" not in str(k).lower()
            }
            text = build_diagnostics_text(
                self._root,
                device_info=device_info,
                settings_summary=safe_settings,
            )
            return _json_ok(text=text, length=len(text))
        except Exception as exc:
            return _json_err(str(exc))

    def close(self):
        self._cancel_event.set()
        with self._lock:
            self._event_cb = None
            worker = self._worker
        if worker is not None and worker.is_alive() and worker is not threading.current_thread():
            worker.join(timeout=1.5)
        try:
            self.session.unregister_ui_callback(self._append_log)
        except Exception:
            pass
        self.session.close()


_GLOBAL_BRIDGE: Optional[EMTBridge] = None
_GLOBAL_LOCK = threading.Lock()


def get_bridge(data_root: str, assets_root: Optional[str] = None) -> EMTBridge:
    global _GLOBAL_BRIDGE
    with _GLOBAL_LOCK:
        if _GLOBAL_BRIDGE is None or str(_GLOBAL_BRIDGE._root) != str(Path(data_root)):
            if _GLOBAL_BRIDGE is not None:
                try:
                    _GLOBAL_BRIDGE.close()
                except Exception:
                    pass
            _GLOBAL_BRIDGE = EMTBridge(data_root=data_root, assets_root=assets_root)
        return _GLOBAL_BRIDGE
