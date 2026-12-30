"""Zero-dependency Gemini model discovery, ranking, mode sorting, and persistent cache."""

from __future__ import annotations

import concurrent.futures
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
import urllib.parse

from .config import DEFAULT_GEMINI_MODELS, _atomic_write_json, _settings_write_lock
from .http_pool import pooled_request_bytes

MODELS_LIST_URL = "https://generativelanguage.googleapis.com/v1beta/models"
GENERATE_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
CATALOG_CACHE_FILENAME = "model_catalog_cache.json"
CATALOG_SCHEMA_VERSION = 1
MODEL_DISCOVERY_INTERVAL_SECONDS = 7 * 24 * 3600

_EXCLUDED_SUBSTRINGS = (
    "tts",
    "image",
    "nano-banana",
    "transcribe",
    "robotics",
    "computer-use",
    "embedding",
    "aqa",
    "customtools",
    "live",
    "audio",
    "veo",
    "imagen",
    "omni",
    "-latest",
    "-exp",
)

# Tier weights inside the same generation (higher = smarter / preferred for literary translation)
_TIER_WEIGHTS = (
    ("ultra", 90),
    ("pro", 85),
    ("neon", 84),
    ("argon", 82),
    ("carbon", 80),
    ("helium", 76),
    ("hydrogen", 74),
    ("flash-lite", 50),
    ("lite", 50),
    ("flash", 68),
)

# Gemini 4 element-named models that may omit the generation digit in their official API ID (e.g. gemini-helium)
_ELEMENT_GENERATION_MAJOR = {
    "helium": 4,
    "hydrogen": 4,
    "neon": 4,
    "carbon": 4,
    "argon": 4,
}

# Legacy alias normalization (e.g. saved configs that still reference gemini-4-helium)
_LEGACY_GEMINI_MODEL_ALIASES = {
    "gemini-4-helium": "gemini-helium",
}


def normalize_gemini_model_name(model_name: str) -> str:
    cleaned = str(model_name or "").strip()
    if not cleaned:
        return ""
    return _LEGACY_GEMINI_MODEL_ALIASES.get(cleaned.lower(), cleaned)


def default_model_rpm(model_name: str) -> Optional[int]:
    """Return exact AI Studio Free-Tier per-(key, model) RPM cap, or None for synthetic non-Gemini names."""
    name = (model_name or "").strip().lower()
    if not name.startswith("gemini-"):
        return None
    if "lite" in name:
        return 15
    return 5


def effective_model_rpm(model_name: str, global_rpm: int = 12) -> int:
    """Return per-key RPM cap shown in UI (5 for smart/flash, 15 for lite, else global)."""
    cap = default_model_rpm(model_name)
    if cap is not None:
        return cap
    try:
        return max(1, int(global_rpm or 12))
    except (TypeError, ValueError):
        return 12


def _validate_gemini_url(url: str) -> str:
    parsed = urllib.parse.urlsplit(str(url or "").strip())
    if (
        parsed.scheme != "https"
        or (parsed.hostname or "").lower() != "generativelanguage.googleapis.com"
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port not in (None, 443)
    ):
        raise ValueError(f"İzin verilmeyen Gemini API URL'si: {url}")
    return url


def _matches_element_model(name: str) -> Optional[int]:
    for token, major in _ELEMENT_GENERATION_MAJOR.items():
        if name == f"gemini-{token}" or name.startswith(f"gemini-{token}-"):
            return major
    return None


def is_translation_candidate_model(model_name: str) -> bool:
    name = (model_name or "").strip().lower()
    if not name.startswith("gemini-"):
        return False
    if any(bad in name for bad in _EXCLUDED_SUBSTRINGS):
        return False
    # Exclude legacy Gemini 2.x Flash-Lite models from auto-discovery
    if re.search(r"gemini-2(?:\.\d+)?-.*lite", name):
        return False
    if not re.search(r"gemini-\d", name) and _matches_element_model(name) is None:
        return False
    return True


def score_gemini_model(model_name: str) -> Tuple[int, int, int, int, str]:
    """Return sortable tuple (non_lite, version_score, tier_weight, stability, name) — higher is newer & smarter."""
    name = (model_name or "").strip().lower()
    m = re.search(r"gemini-(\d+)(?:\.(\d+))?", name)
    if m:
        major = int(m.group(1))
        minor = int(m.group(2)) if m.group(2) is not None else 0
    else:
        major = _matches_element_model(name) or 0
        minor = 0
    version_score = major * 100 + minor * 10

    tier_weight = 60
    for token, weight in _TIER_WEIGHTS:
        if token in name:
            tier_weight = weight
            break

    non_lite = 0 if "lite" in name else 1
    stability = 0 if "preview" in name else 1
    return (non_lite, version_score, tier_weight, stability, name)


def classify_model_tier(model_name: str) -> str:
    """Return 'smart', 'balanced', or 'lite' for UI badges and mode sorting."""
    name = (model_name or "").strip().lower()
    if "lite" in name:
        return "lite"
    if any(tok in name for tok in ("ultra", "pro", "neon", "argon", "carbon", "hydrogen", "helium")):
        return "smart"
    return "balanced"


def is_smart_model(model_name: str) -> bool:
    return "lite" not in (model_name or "").strip().lower()


def sort_models_for_mode(models: Sequence[str], mode: str) -> List[str]:
    """Sort models cleanly for 'quality', 'quota', or 'custom' mode."""
    deduped = list(dict.fromkeys(str(m).strip() for m in models if str(m).strip()))
    norm_mode = str(mode or "quality").strip().lower()
    if norm_mode == "custom":
        return deduped
    if norm_mode == "quota":
        tier_order = {"lite": 0, "balanced": 1, "smart": 2}
        return sorted(
            deduped,
            key=lambda m: (tier_order.get(classify_model_tier(m), 1), tuple(-x if isinstance(x, int) else x for x in score_gemini_model(m)[:4]), m),
        )
    # Default: quality (smartest & newest first, lite at bottom as fallback)
    return sorted(deduped, key=score_gemini_model, reverse=True)


def select_smart_models(
    configured_models: Sequence[str],
    cached_models: Optional[Sequence[str]] = None,
    defaults: Optional[Sequence[str]] = None,
) -> List[str]:
    """Return strictly non-lite models, preferring configured smart models then cached/default smart models."""
    cfg_clean = list(dict.fromkeys(str(m).strip() for m in (configured_models or ()) if str(m).strip()))
    if cfg_clean and not any(m.lower().startswith("gemini-") for m in cfg_clean):
        return [m for m in cfg_clean if is_smart_model(m)]

    seen: set[str] = set()
    configured_smart: List[str] = []
    for name in cfg_clean:
        if is_smart_model(name) and name not in seen:
            seen.add(name)
            configured_smart.append(name)
    configured_smart.sort(key=score_gemini_model, reverse=True)

    fallback_smart: List[str] = []
    fallback_defaults = defaults if defaults is not None else DEFAULT_GEMINI_MODELS
    for group in (cached_models or (), fallback_defaults):
        for raw in group:
            name = str(raw or "").strip()
            if not name or name in seen:
                continue
            if is_smart_model(name):
                seen.add(name)
                fallback_smart.append(name)
    fallback_smart.sort(key=score_gemini_model, reverse=True)
    return configured_smart + fallback_smart


def build_smart_api_manager(
    config: Any,
    data_dir: Path,
    *,
    log=None,
    purpose: str = "Bu işlem",
):
    """Build an APIKeyManager restricted STRICTLY to non-lite smart models with key rotation."""
    from .ai_providers import get_provider_spec, normalize_provider_id
    from .api_budget import APIBudget
    from .api_manager import APIKeyManager, APIKeySlot
    from .exceptions import TranslationError

    provider = normalize_provider_id(getattr(config, "provider", "gemini"))
    custom_base_url = str(getattr(config, "custom_base_url", "") or "").strip()
    spec = get_provider_spec(provider)

    entries = [e for e in getattr(config, "api_keys", ()) if getattr(e, "key", "")]
    if not entries:
        raise TranslationError("NO_API_KEY", f"{purpose} için en az bir {spec.label} API anahtarı gerekli.")

    configured = list(getattr(config, "models", None) or ())
    if not configured and entries:
        configured = list(getattr(entries[0], "models", None) or ())

    if provider == "gemini":
        cached_models: List[str] = []
        try:
            cached_models = ModelDiscoveryManager(data_dir).get_cached_models()
        except Exception:
            cached_models = []

        smart_models = select_smart_models(
            configured,
            cached_models=cached_models,
            defaults=DEFAULT_GEMINI_MODELS,
        )
        if not smart_models:
            raise TranslationError(
                "NO_SMART_MODEL",
                f"{purpose} için lite olmayan zeki bir Gemini modeli bulunamadı.",
            )
    else:
        smart_models = [str(m).strip() for m in configured if str(m).strip()] or list(spec.default_models)
        if not smart_models:
            raise TranslationError(
                "NO_MODEL",
                f"{purpose} için Ayarlar'dan en az bir {spec.label} modeli ekleyin.",
            )

    slots = [
        APIKeySlot(
            key=entry.key,
            models=list(smart_models),
            daily_limit=getattr(entry, "daily_limit", 2000),
        )
        for entry in entries
    ]
    budget = APIBudget(
        Path(data_dir),
        getattr(getattr(config, "rate_limit", None), "rpm", 12),
        getattr(getattr(config, "rate_limit", None), "delay_between_requests", 2.0),
    )
    mgr = APIKeyManager(
        slots,
        budget=budget,
        log=log,
        rotate_keys=True,
        provider=provider,
        custom_base_url=custom_base_url,
    )
    limits = {entry.key: getattr(entry, "model_daily_limits", {}) for entry in entries}
    for pair in mgr.model_configs:
        pair.daily_limit = limits.get(pair.key, {}).get(pair.model_name, pair.slot.daily_limit)
    mgr._update_active_configs()
    return mgr, smart_models


def _default_http_request(
    method: str,
    url: str,
    headers: Dict[str, str],
    body: Optional[bytes] = None,
    timeout: float = 15.0,
) -> Tuple[int, Dict[str, str], bytes]:
    _validate_gemini_url(url)
    return pooled_request_bytes(method, url, headers=headers, body=body, timeout=timeout, max_bytes=4 * 1024 * 1024)


def list_candidate_models_from_api(
    api_key: str,
    timeout: float = 15.0,
    http_request: Optional[Callable[..., Tuple[int, Dict[str, str], bytes]]] = None,
) -> List[Dict[str, str]]:
    req_fn = http_request or _default_http_request
    url = f"{MODELS_LIST_URL}?pageSize=200"
    status, _headers, raw = req_fn("GET", url, {"x-goog-api-key": api_key, "Accept": "application/json"}, None, timeout)
    if not 200 <= status < 300:
        raise RuntimeError(f"Gemini model listesi alınamadı (HTTP {status})")
    data = json.loads(raw.decode("utf-8", errors="replace"))
    raw_models = data.get("models") if isinstance(data, dict) else []
    candidates: List[Dict[str, str]] = []
    seen: set[str] = set()
    for item in (raw_models or []):
        if not isinstance(item, dict):
            continue
        methods = item.get("supportedGenerationMethods") or []
        if "generateContent" not in methods:
            continue
        name = str(item.get("name") or "").replace("models/", "").strip()
        if not name or name in seen or not is_translation_candidate_model(name):
            continue
        seen.add(name)
        candidates.append({"model_name": name, "display_name": str(item.get("displayName") or name)})
    candidates.sort(key=lambda x: score_gemini_model(x["model_name"]), reverse=True)
    return candidates


def probe_single_model(
    api_key: str,
    model_name: str,
    timeout: float = 15.0,
    http_request: Optional[Callable[..., Tuple[int, Dict[str, str], bytes]]] = None,
) -> Tuple[str, int]:
    """Probe model accessibility via generateContent.

    Returns HTTP status code, or -1 on TimeoutError (model accepted request and started thinking).
    """
    req_fn = http_request or _default_http_request
    encoded = urllib.parse.quote(model_name, safe="")
    url = GENERATE_URL.format(model=encoded)
    body = json.dumps({
        "contents": [{"role": "user", "parts": [{"text": "ok"}]}],
        "generationConfig": {"maxOutputTokens": 4},
    }).encode("utf-8")
    try:
        status, _headers, _raw = req_fn(
            "POST",
            url,
            {"x-goog-api-key": api_key, "Content-Type": "application/json"},
            body,
            timeout,
        )
        return model_name, int(status)
    except TimeoutError:
        return model_name, -1
    except Exception:
        return model_name, 0


def discover_active_free_tier_models(
    api_keys: Any,
    *,
    top_n: int = 8,
    max_probe: int = 18,
    http_request: Optional[Callable[..., Tuple[int, Dict[str, str], bytes]]] = None,
) -> Dict[str, Any]:
    """Fetch Gemini models, rank newest/smartest first, live-probe Free Tier availability."""
    if isinstance(api_keys, str):
        keys = [k.strip() for k in api_keys.split(",") if k.strip()]
    else:
        keys = [str(k).strip() for k in (api_keys or ()) if str(k).strip()]
    if not keys:
        raise ValueError("Modelleri taramak için en az bir Gemini API anahtarı gerekli.")

    last_error: Optional[Exception] = None
    for key in keys:
        try:
            candidates = list_candidate_models_from_api(key, http_request=http_request)
        except Exception as exc:
            last_error = exc
            continue
        to_probe = candidates[:max_probe]
        statuses: Dict[str, int] = {}
        if to_probe:
            workers = min(6, len(to_probe))
            with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
                for name, code in ex.map(
                    lambda c: probe_single_model(key, c["model_name"], http_request=http_request),
                    to_probe,
                ):
                    statuses[name] = code

        selected: List[Dict[str, Any]] = []
        skipped: List[Dict[str, Any]] = []
        for c in to_probe:
            name = c["model_name"]
            code = statuses.get(name, 0)
            entry = {"model_name": name, "display_name": c["display_name"], "status_code": code}
            if code in {200, 503, -1}:
                selected.append(entry)
            else:
                skipped.append(entry)

        if selected:
            return {
                "selected": selected[:top_n],
                "probed_count": len(to_probe),
                "total_candidates": len(candidates),
                "skipped": skipped,
            }

    if last_error is not None:
        raise RuntimeError(f"Gemini model listesi alınamadı: {last_error}") from last_error
    return {"selected": [], "probed_count": 0, "total_candidates": 0, "skipped": []}


class ModelDiscoveryManager:
    """Thread-safe persistent cache and weekly auto-updater for Gemini models."""

    def __init__(
        self,
        data_dir: Path,
        *,
        http_request: Optional[Callable[..., Tuple[int, Dict[str, str], bytes]]] = None,
        clock: Optional[Callable[[], float]] = None,
    ):
        self.data_dir = Path(data_dir)
        self.cache_path = self.data_dir / CATALOG_CACHE_FILENAME
        self._http_request = http_request
        self._clock = clock or time.time
        self._lock = threading.RLock()

    def load_cache(self) -> Dict[str, Any]:
        with self._lock:
            if not self.cache_path.is_file():
                return {
                    "schema_version": CATALOG_SCHEMA_VERSION,
                    "last_checked_at": 0.0,
                    "discovered_models": [],
                    "smart_models": [],
                    "probed_count": 0,
                    "skipped_404": [],
                }
            try:
                raw = json.loads(self.cache_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and int(raw.get("schema_version") or 0) == CATALOG_SCHEMA_VERSION:
                    return {
                        "schema_version": CATALOG_SCHEMA_VERSION,
                        "last_checked_at": float(raw.get("last_checked_at") or 0.0),
                        "discovered_models": [str(m) for m in (raw.get("discovered_models") or []) if str(m).strip()],
                        "smart_models": [str(m) for m in (raw.get("smart_models") or []) if str(m).strip()],
                        "probed_count": int(raw.get("probed_count") or 0),
                        "skipped_404": [str(m) for m in (raw.get("skipped_404") or []) if str(m).strip()],
                    }
            except Exception:
                pass
            return {
                "schema_version": CATALOG_SCHEMA_VERSION,
                "last_checked_at": 0.0,
                "discovered_models": [],
                "smart_models": [],
                "probed_count": 0,
                "skipped_404": [],
            }

    def _save_cache(self, payload: Dict[str, Any]) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        with _settings_write_lock(self.cache_path):
            _atomic_write_json(self.cache_path, payload)

    def get_cached_models(self) -> List[str]:
        return list(self.load_cache().get("discovered_models") or [])

    def get_last_checked_iso(self) -> str:
        ts = float(self.load_cache().get("last_checked_at") or 0.0)
        if ts <= 0:
            return ""
        return datetime.fromtimestamp(ts, timezone.utc).isoformat()

    def is_due(self, interval_seconds: float = MODEL_DISCOVERY_INTERVAL_SECONDS) -> bool:
        ts = float(self.load_cache().get("last_checked_at") or 0.0)
        if ts <= 0:
            return True
        return (self._clock() - ts) >= float(interval_seconds)

    def discover_and_merge(
        self,
        api_keys: Sequence[str],
        current_models: Sequence[str],
        *,
        mode: str = "quality",
        force: bool = False,
        top_n: int = 8,
        interval_seconds: float = MODEL_DISCOVERY_INTERVAL_SECONDS,
    ) -> Dict[str, Any]:
        """Discover active models and return merged priority list according to mode."""
        if not force and not self.is_due(interval_seconds):
            cache = self.load_cache()
            return {
                "updated": False,
                "models": list(current_models),
                "probed_count": 0,
                "selected_count": len(cache.get("discovered_models") or []),
                "last_checked_at": self.get_last_checked_iso(),
            }

        res = discover_active_free_tier_models(
            api_keys,
            top_n=top_n,
            http_request=self._http_request,
        )
        selected_entries = res.get("selected") or []
        discovered = [str(item["model_name"]).strip() for item in selected_entries if str(item.get("model_name") or "").strip()]
        skipped_404 = [
            str(item["model_name"]).strip()
            for item in (res.get("skipped") or [])
            if item.get("status_code") == 404 and str(item.get("model_name") or "").strip()
        ]
        if not discovered:
            return {
                "updated": False,
                "models": list(current_models),
                "probed_count": int(res.get("probed_count") or 0),
                "selected_count": 0,
                "last_checked_at": self.get_last_checked_iso(),
                "error": "API anahtarınızla aktif yanıt veren model bulunamadı (kota dolmuş olabilir).",
            }

        norm_mode = str(mode or "quality").strip().lower()
        if norm_mode in ("quality", "quota"):
            merged = sort_models_for_mode(discovered, norm_mode)
        else:
            # custom: keep user ordering, drop definitely dead 404 models, append newly discovered models
            dead_set = set(skipped_404)
            kept = [str(m).strip() for m in current_models if str(m).strip() and str(m).strip() not in dead_set]
            for m in discovered:
                if m not in kept:
                    kept.append(m)
            merged = kept if kept else sort_models_for_mode(discovered, "quality")

        now = self._clock()
        smart_models = [m for m in discovered if is_smart_model(m)]
        self._save_cache({
            "schema_version": CATALOG_SCHEMA_VERSION,
            "last_checked_at": now,
            "discovered_models": discovered,
            "smart_models": smart_models,
            "probed_count": int(res.get("probed_count") or 0),
            "skipped_404": skipped_404,
        })

        return {
            "updated": True,
            "models": merged,
            "probed_count": int(res.get("probed_count") or 0),
            "selected_count": len(discovered),
            "last_checked_at": datetime.fromtimestamp(now, timezone.utc).isoformat(),
            "discovered_models": discovered,
            "skipped_404": skipped_404,
        }
