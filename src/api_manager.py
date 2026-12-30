"""
EMT Translator - API Anahtarı ve Model Yöneticisi
Çoklu API anahtarı ve model kombinasyonlarını kullanıcının belirlediği
katı öncelik (strict priority) sırasıyla yönetir.
Listenin 1. sırasındaki modelde hata veya kota aşımı yaşanmadıkça
diğer modellere geçmez; sorun yaşandığında sırasıyla alt sıradaki modellere düşer.
"""

import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from threading import Event, RLock
from typing import Any, Dict, List, Optional, Set, Tuple

from .config import DEFAULT_GEMINI_MODELS
from .exceptions import (AllKeysExhaustedError, ModelCooldownError,
                         APIPairUnavailableError, TranslationCancelledError)
from .logger import get_logger
from .rate_limiter import interruptible_sleep

logger = get_logger()


@dataclass
class APIKeySlot:
    """Tek bir API anahtarının çalışma durumu ve genel kotaları."""
    key: str
    models: List[str] = field(default_factory=lambda: list(DEFAULT_GEMINI_MODELS))
    is_active: bool = True
    daily_requests: int = 0
    daily_limit: int = 2000
    total_requests: int = 0
    failed_requests: int = 0
    total_tokens: int = 0
    unknown_usage_requests: int = 0
    _cooldown_until: float = field(default=0.0, repr=False)
    _day_start: Optional[datetime] = field(default=None, repr=False)
    log: object = field(default=None, repr=False, compare=False)

    @property
    def key_preview(self) -> str:
        return f"...{self.key[-4:]}" if len(self.key) > 4 else "***"

    def _check_day_reset(self):
        today = datetime.now(timezone.utc).date()
        if self._day_start is None or self._day_start < today:
            self.daily_requests = 0
            self._day_start = today
            (self.log or logger).debug(f"Günlük sayaç sıfırlandı: {self.key_preview}")

    def has_quota(self) -> bool:
        self._check_day_reset()
        return (
            self.is_active
            and self.daily_requests < self.daily_limit
            and time.monotonic() >= self._cooldown_until
        )

    def increment(self):
        self._check_day_reset()
        self.daily_requests += 1
        self.total_requests += 1
        if self.daily_requests >= self.daily_limit:
            (self.log or logger).warning(f"Anahtar günlük kotası tükendi: {self.key_preview} ({self.daily_requests}/{self.daily_limit})")

    def mark_exhausted(self):
        self.is_active = False
        (self.log or logger).key_exhausted(self.key)


@dataclass
class ModelConfig:
    """API Anahtarı + Model kombinasyonu (Model bazlı bağımsız kota ve öncelik sırası içerir)."""
    slot: APIKeySlot
    model_name: str
    priority_index: int = 0
    is_active: bool = True
    requests_count: int = 0
    daily_limit: int = 2000
    _cooldown_until: float = field(default=0.0, repr=False)

    @property
    def key(self) -> str:
        return self.slot.key

    @property
    def key_preview(self) -> str:
        return self.slot.key_preview

    @property
    def is_lite(self) -> bool:
        return "lite" in self.model_name.lower()

    def is_available(self, now: float) -> bool:
        return (
            self.is_active
            and self.slot.has_quota()
            and now >= self._cooldown_until
        )

    def __str__(self) -> str:
        return f"{self.model_name} ({self.key_preview})"


# translator.py ve test modülleriyle tam tip uyumluluğu için takma adlar
APIKeyConfig = ModelConfig
KeyModelPair = ModelConfig


class APIKeyManager:
    """Katı öncelik (Strict Priority) tabanlı API Key ve Model yöneticisi."""

    OVERLOAD_BASE_COOLDOWN = 15.0
    OVERLOAD_MAX_COOLDOWN = 300.0
    DAILY_QUOTA_COOLDOWN = 1800.0
    BILLING_COOLDOWN = 1800.0
    BAD_REQUEST_COOLDOWN = 600.0
    SHARED_QUOTA_WINDOW_SECONDS = 5.0

    def __init__(
        self,
        key_entries: Optional[List[APIKeySlot]] = None,
        *,
        budget=None,
        log=None,
        rotate_keys: bool = True,
        provider: str = "gemini",
        custom_base_url: str = "",
    ):
        self.logger = logger if log is None else log
        self.provider = str(provider or "gemini").strip().lower()
        self.custom_base_url = str(custom_base_url or "").strip()
        self.slots: List[APIKeySlot] = key_entries or []
        for slot in self.slots:
            slot.log = self.logger
        self.model_configs: List[ModelConfig] = []
        self._active_configs: List[ModelConfig] = []
        self._disabled_models: Set[str] = set()
        self._cooldown_models: Dict[str, float] = {}
        self._current: Optional[ModelConfig] = None
        self._usage_lock = RLock()
        self.budget = budget
        self._shared_waits = []
        self._overload_strikes: Dict[str, int] = {}
        self.rotate_keys = bool(rotate_keys)
        self._model_key_cursor: Dict[str, int] = {}
        self._slot_indices: Dict[int, int] = {id(slot): idx for idx, slot in enumerate(self.slots)}
        self._last_error_reasons: Dict[str, str] = {}
        self._recent_daily_429: Dict[str, List[Tuple[float, str]]] = {}
        self.shared_quota_suspected: bool = False

        self._build_configs()

    @property
    def keys(self) -> List[APIKeySlot]:
        """translator.py içindeki len(self.api_manager.keys) çağrıları için uyumluluk özelliği."""
        return self.slots

    def _build_configs(self):
        """
        Kullanıcının belirlediği model sırasını (0, 1, 2, ...) korur:
        Önce tüm anahtarların 1. sıradaki modeli,
        sonra tüm anahtarların 2. sıradaki modeli, vb. dizilir.
        """
        self.model_configs = []
        max_models = max((len(slot.models) for slot in self.slots), default=0)
        for model_idx in range(max_models):
            for slot in self.slots:
                if model_idx < len(slot.models):
                    model_name = slot.models[model_idx]
                    self.model_configs.append(
                        ModelConfig(
                            slot=slot,
                            model_name=model_name,
                            priority_index=model_idx,
                        )
                    )

        self._update_active_configs()
        self.logger.info(f"APIKeyManager hazır: {len(self.model_configs)} Key/Model kombinasyonu öncelik sırasına dizildi.")

    def _refresh_cooldowns(self):
        """Süresi dolan modelleri tekrar aktif havuza katar."""
        now = time.monotonic()
        with self._usage_lock:
            expired = [m for m, expire in self._cooldown_models.items() if now >= expire]
            for m in expired:
                del self._cooldown_models[m]
                self.logger.info(f"[Bekleme] Cooldown bitti: '{m}' tekrar kullanılabilir.")
        if expired:
            self._update_active_configs()

    def _update_active_configs(self):
        with self._usage_lock:
            configs_snapshot = list(self.model_configs)
        available = [True] * len(configs_snapshot)
        shared = None
        if self.budget is not None:
            shared = self.budget.availability([
                (c.key, c.model_name, c.slot.daily_limit, c.daily_limit) for c in configs_snapshot])
            available = [ready for ready, _ in shared]
        now = time.monotonic()
        with self._usage_lock:
            if shared is not None:
                self._shared_waits = [
                    wait for c, (_, wait) in zip(configs_snapshot, shared)
                    if wait > 0 and c.is_active and c.slot.is_active and c.model_name not in self._disabled_models
                ]
            else:
                self._shared_waits = []
            self._active_configs = [
                c for c, shared_ready in zip(configs_snapshot, available)
                if shared_ready and (
                    c.is_available(now) if self.budget is None else
                    c.is_active and c.slot.is_active and now >= c._cooldown_until)
                and c.model_name not in self._disabled_models
                and (c.model_name not in self._cooldown_models or now >= self._cooldown_models[c.model_name])
            ]

    def _cooldown_remaining(self) -> float:
        now = time.monotonic()
        deadlines = [
            exp for m, exp in self._cooldown_models.items()
            if m not in self._disabled_models and exp > now
        ]
        for c in self.model_configs:
            if (
                c.is_active
                and c.slot.is_active
                and c.model_name not in self._disabled_models
                and c._cooldown_until > now
            ):
                deadlines.append(c._cooldown_until)
        for slot in self.slots:
            if slot.is_active and slot._cooldown_until > now:
                deadlines.append(slot._cooldown_until)
        waits = [max(0.0, deadline - now) for deadline in deadlines] + self._shared_waits
        return min(waits, default=0.0)

    @classmethod
    def from_config(cls, config, *, directory=None, log=None, rotate_keys: bool = True) -> "APIKeyManager":
        from .api_budget import APIBudget
        from .config import get_platform_paths
        if directory is None:
            _, directory, _, _, _ = get_platform_paths()
        slots = [
            APIKeySlot(key=entry.key, models=list(entry.models), daily_limit=entry.daily_limit)
            for entry in config.api_keys
        ]
        manager = cls(
            slots,
            budget=APIBudget(directory, config.rate_limit.rpm, config.rate_limit.delay_between_requests),
            log=log,
            rotate_keys=rotate_keys,
            provider=getattr(config, "provider", "gemini") or "gemini",
            custom_base_url=getattr(config, "custom_base_url", "") or "",
        )
        limits = {entry.key: entry.model_daily_limits for entry in config.api_keys}
        for pair in manager.model_configs:
            pair.daily_limit = limits[pair.key].get(pair.model_name, pair.slot.daily_limit)
        manager._update_active_configs()
        return manager

    @property
    def active_models(self) -> List[str]:
        with self._usage_lock:
            return list(dict.fromkeys(c.model_name for c in self._active_configs))

    def mark_model_unavailable(self, model_name: str, reason: str = "503 High Demand", cooldown: float = 45.0):
        with self._usage_lock:
            matching_pairs = [pair for pair in self.model_configs if pair.model_name == model_name]
        if self.budget is not None:
            for pair in matching_pairs:
                self.budget.block(pair.key, model_name, seconds=max(0, cooldown), disabled=cooldown <= 0)
        with self._usage_lock:
            if cooldown > 0:
                self._cooldown_models[model_name] = time.monotonic() + cooldown
                self.logger.warning(
                    f"[Uyari] Geçici Hata: '{model_name}' {cooldown:.0f}s beklemeye alındı ({reason}). "
                    "Sıradaki alternatif model deneniyor..."
                )
            else:
                self._disabled_models.add(model_name)
                self.logger.warning(
                    f"[Uyari] Devre Kesici: '{model_name}' kalıcı olarak devre dışı bırakıldı ({reason})."
                )

        self._update_active_configs()

    def _resolve_pair_rpm(self, model_name: str, pair_rpm: Optional[int] = None) -> Optional[int]:
        if pair_rpm is not None:
            return pair_rpm
        if self.provider != "gemini":
            from .ai_providers import get_provider_spec
            return get_provider_spec(self.provider).default_rpm
        from .model_discovery import default_model_rpm
        return default_model_rpm(model_name)

    def _use_per_key_pacing(self, pair_rpm: Optional[int]) -> bool:
        return self.budget is not None and (
            pair_rpm is not None or len(self.slots) > 1 or self.provider != "gemini"
        )

    def _provider_key_delay(self) -> float:
        default_delay = 0.5 if self.provider == "gemini" else 0.3
        if self.budget is not None:
            try:
                policy_delay = float(self.budget.initial_policy.get("delay", default_delay))
                return max(0.0, min(policy_delay, default_delay))
            except (TypeError, ValueError, AttributeError):
                pass
        return default_delay

    LONG_RPM_WAIT_SWITCH_SECONDS = 12.0

    def _raise_exhausted(self):
        category, message, cooldown_s = self.diagnose_exhaustion()
        raise AllKeysExhaustedError(
            message,
            category=category,
            cooldown_seconds=cooldown_s,
            shared_quota_suspected=self.shared_quota_suspected,
        )

    def diagnose_exhaustion(self) -> Tuple[str, str, float]:
        """Return (category, turkish_message, min_cooldown_seconds) from budget & memory state."""
        from .api_budget import _REASON_PRIORITY, format_duration_tr

        reasons: List[str] = []
        cooldowns: List[float] = []
        with self._usage_lock:
            configs_snapshot = list(self.model_configs)
            mem_reasons = dict(self._last_error_reasons)
            now_mono = time.monotonic()
            for c in configs_snapshot:
                if c._cooldown_until > now_mono:
                    cooldowns.append(c._cooldown_until - now_mono)
                if c.slot._cooldown_until > now_mono:
                    cooldowns.append(c.slot._cooldown_until - now_mono)
                if c.model_name in self._cooldown_models and self._cooldown_models[c.model_name] > now_mono:
                    cooldowns.append(self._cooldown_models[c.model_name] - now_mono)

        if self.budget is not None and configs_snapshot:
            try:
                snaps = self.budget.selection_snapshot([
                    (c.key, c.model_name, c.slot.daily_limit, c.daily_limit, self._resolve_pair_rpm(c.model_name))
                    for c in configs_snapshot
                ])
                for snap in snaps:
                    r = snap.get("key_reason") or snap.get("pair_reason") or ""
                    if r:
                        reasons.append(r)
                    elif snap.get("disabled"):
                        reasons.append("disabled")
                    if snap.get("cooldown_wait", 0.0) > 0:
                        cooldowns.append(float(snap["cooldown_wait"]))
            except Exception:
                pass

        for c in configs_snapshot:
            r = mem_reasons.get(f"pair:{id(c.slot)}:{c.model_name}") or mem_reasons.get(f"key:{id(c.slot)}") or ""
            if r:
                reasons.append(r)

        min_cool = min(cooldowns) if cooldowns else 0.0
        category = _dominant_exhaustion_category(reasons)
        message = _format_exhaustion_message(category, min_cool, self.shared_quota_suspected, format_duration_tr)
        return category, message, min_cool

    def get_next(self, is_fallback: bool = False, exclude_models: Optional[Set[str]] = None) -> ModelConfig:
        """Kullanılabilir ilk anahtar/modeli kullanıcının katı öncelik sırasıyla seçer.

        ``is_fallback`` uyumluluk için korunur; sıralamayı değiştirmez.
        ``exclude_models`` ise boş/çevrilmemiş yanıt veya taşıma hatası veren
        modelleri aynı deneme turunda atlayıp diğer modellere geçmek için kullanılır.
        """
        self._refresh_cooldowns()
        self._update_active_configs()

        with self._usage_lock:
            if not self._active_configs:
                remaining = self._cooldown_remaining()
                if remaining > 0:
                    cat, _, _ = self.diagnose_exhaustion()
                    if cat not in ("rpm_limit", "overloaded", "daily_quota", "billing_empty"):
                        cat = "overloaded"
                    raise ModelCooldownError(remaining, category=cat)
                self._raise_exhausted()

            candidates = self._active_configs
            if exclude_models:
                preferred = [c for c in candidates if c.model_name not in exclude_models]
                if preferred:
                    candidates = preferred

            selected = candidates[0]
            top_priority = candidates[0].priority_index
            same_tier = [c for c in candidates if c.priority_index == top_priority]
            top_model_name = same_tier[0].model_name

            if self.budget is not None:
                from .model_discovery import is_smart_model

                key_delay = self._provider_key_delay()
                top_pair_rpm = self._resolve_pair_rpm(top_model_name)
                top_snaps = self.budget.selection_snapshot(
                    [
                        (c.key, c.model_name, c.slot.daily_limit, c.daily_limit, top_pair_rpm)
                        for c in same_tier
                    ],
                    per_key_pacing=self._use_per_key_pacing(top_pair_rpm),
                    key_delay=key_delay,
                )
                cursor = self._model_key_cursor.get(top_model_name, 0) % max(1, len(self.slots))
                ready_entries: List[Tuple[ModelConfig, bool, float, int]] = []
                waits: List[float] = []
                for c, snap in zip(same_tier, top_snaps):
                    w = max(float(snap["pair_rpm_wait"]), float(snap["key_delay_wait"]))
                    waits.append(w)
                    if w <= 0.0:
                        idx = self._slot_indices.get(id(c.slot), 0)
                        ratio = float(snap["daily_used"]) / max(1, int(snap["daily_limit"]))
                        ready_entries.append((c, bool(snap["half_open"]), ratio, (idx - cursor) % max(1, len(self.slots))))
                if ready_entries:
                    if self.rotate_keys and len(same_tier) > 1:
                        ready_entries.sort(key=lambda item: (item[1], item[2], item[3]))
                    selected = ready_entries[0][0]
                else:
                    min_idx = min(range(len(same_tier)), key=lambda i: waits[i])
                    selected = same_tier[min_idx]
                    min_wait = waits[min_idx]
                    # Uzun RPM beklemesinde (>12s) kalite sinifini koruyarak (zeki->zeki, lite->lite)
                    # aninda hazir baska bir modele gec; kisa beklemede en ust modelde kal.
                    if min_wait > self.LONG_RPM_WAIT_SWITCH_SECONDS:
                        top_is_smart = is_smart_model(top_model_name)
                        other_same_class = [
                            c for c in candidates
                            if c.priority_index != top_priority
                            and is_smart_model(c.model_name) == top_is_smart
                        ]
                        if other_same_class:
                            other_snaps = self.budget.selection_snapshot(
                                [
                                    (
                                        c.key,
                                        c.model_name,
                                        c.slot.daily_limit,
                                        c.daily_limit,
                                        self._resolve_pair_rpm(c.model_name),
                                    )
                                    for c in other_same_class
                                ],
                                per_key_pacing=True,
                                key_delay=key_delay,
                            )
                            # Grup bazli en yuksek oncelikli hazir modeli sec
                            best_ready_prio = None
                            alt_pool: List[Tuple[ModelConfig, bool, float, int]] = []
                            for c, snap in zip(other_same_class, other_snaps):
                                w = max(float(snap["pair_rpm_wait"]), float(snap["key_delay_wait"]))
                                if w > 0.0:
                                    continue
                                if best_ready_prio is None:
                                    best_ready_prio = c.priority_index
                                elif c.priority_index != best_ready_prio:
                                    break
                                alt_cursor = self._model_key_cursor.get(c.model_name, 0) % max(1, len(self.slots))
                                idx = self._slot_indices.get(id(c.slot), 0)
                                ratio = float(snap["daily_used"]) / max(1, int(snap["daily_limit"]))
                                alt_pool.append((c, bool(snap["half_open"]), ratio, (idx - alt_cursor) % max(1, len(self.slots))))
                            if alt_pool:
                                if self.rotate_keys and len(alt_pool) > 1:
                                    alt_pool.sort(key=lambda item: (item[1], item[2], item[3]))
                                selected = alt_pool[0][0]
            elif self.rotate_keys and len(self.slots) > 1 and len(same_tier) > 1:
                cursor = self._model_key_cursor.get(top_model_name, 0) % len(self.slots)
                pool_entries: List[Tuple[ModelConfig, bool, float, int]] = []
                for c in same_tier:
                    c.slot._check_day_reset()
                    idx = self._slot_indices.get(id(c.slot), 0)
                    ratio = float(c.slot.daily_requests) / max(1, int(c.slot.daily_limit))
                    pool_entries.append((c, False, ratio, (idx - cursor) % len(self.slots)))
                pool_entries.sort(key=lambda item: (item[1], item[2], item[3]))
                selected = pool_entries[0][0]

            self._current = selected
            return self._current

    def has_immediately_ready_pair(self) -> bool:
        """Return True when at least one active (key, model) pair can be tried immediately."""
        self._refresh_cooldowns()
        self._update_active_configs()
        with self._usage_lock:
            return bool(self._active_configs)

    async def get_next_async(
        self,
        is_fallback: bool = False,
        cancel_event: Optional[Event] = None,
        exclude_models: Optional[Set[str]] = None,
        max_total_wait: Optional[float] = None,
    ) -> ModelConfig:
        """Model seçimini event loop'u bloklamadan ve iptal sinyaline duyarlı gerçekleştirir."""
        waited = 0.0
        while True:
            if cancel_event and cancel_event.is_set():
                raise TranslationCancelledError()
            try:
                return self.get_next(is_fallback=is_fallback, exclude_models=exclude_models)
            except ModelCooldownError as exc:
                # Uzun bekleme (>5 dk: ör. günlük kota / bakiye yetersiz) varsa
                # saatlerce uyumak yerine doğrudan yapısal hata fırlat.
                if exc.retry_after > self.OVERLOAD_MAX_COOLDOWN:
                    self._raise_exhausted()
                if max_total_wait is not None:
                    remaining = max_total_wait - waited
                    if remaining <= 0 or exc.retry_after > remaining:
                        raise
                    wait_secs = min(exc.retry_after + 0.1, remaining, 65.0)
                else:
                    wait_secs = min(exc.retry_after + 0.1, 65.0)
                self.logger.info("Tüm modeller cooldown'da, %.1fs bekleniyor...", wait_secs)
                await interruptible_sleep(wait_secs, cancel_event)
                waited += wait_secs
                self._refresh_cooldowns()

    def mark_rate_limited(self, config: Optional[ModelConfig] = None, cooldown: float = 60.0,
                          reason: str = "429 Kota/Limit", *, budget_reason: str = "rpm_limit"):
        with self._usage_lock:
            target = config or self._current
        if not target:
            return
        if self.budget is not None:
            self.budget.block(target.key, target.model_name, seconds=cooldown, reason=budget_reason)
        with self._usage_lock:
            target._cooldown_until = max(
                target._cooldown_until,
                time.monotonic() + max(0.0, cooldown),
            )
            self._last_error_reasons[f"pair:{id(target.slot)}:{target.model_name}"] = budget_reason
        self._update_active_configs()
        self.logger.warning(
            "%s: '%s' (%s) %.0fs beklemeye alındı; sıradaki modele geçiliyor.",
            reason,
            target.model_name,
            target.key_preview,
            cooldown,
        )

    async def acquire_usage(
        self,
        config,
        cancel_event=None,
        *,
        pair_rpm: Optional[int] = None,
        allow_sibling_switch: bool = True,
    ):
        """Reserve the persistent budget without holding a lock while waiting."""
        if self.budget is None:
            if cancel_event and cancel_event.is_set():
                raise TranslationCancelledError()
            return self.confirm_usage(config)
        eff_pair_rpm = self._resolve_pair_rpm(config.model_name, pair_rpm)
        per_key_pacing = self._use_per_key_pacing(eff_pair_rpm)
        key_delay = self._provider_key_delay()
        while True:
            if cancel_event and cancel_event.is_set():
                raise TranslationCancelledError()
            attempt, wait, unavailable = self.budget.reserve(
                config.key,
                config.model_name,
                config.slot.daily_limit,
                config.daily_limit,
                cancel_event,
                pair_rpm=eff_pair_rpm,
                per_key_pacing=per_key_pacing,
                key_delay=key_delay,
            )
            if unavailable:
                raise APIPairUnavailableError()
            if attempt is not None:
                self.confirm_usage(config, reserved=True)
                return attempt
            # Bekleme RPM/gecikmeden değil de bu çiftin başka bir iş tarafından
            # cooldown'a alınmasından kaynaklanıyorsa hemen yeni model seçtir.
            self_snap = self.budget.selection_snapshot(
                [(config.key, config.model_name, config.slot.daily_limit, config.daily_limit, eff_pair_rpm)],
                per_key_pacing=per_key_pacing,
                key_delay=key_delay,
            )[0]
            if not self_snap["ready"]:
                self._update_active_configs()
                raise APIPairUnavailableError()
            # Aynı modelde başka bir anahtar hemen hazırsa beklemeden ona geç.
            if allow_sibling_switch and self.rotate_keys and len(self.slots) > 1 and (
                self_snap["pair_rpm_wait"] > 0.0 or self_snap["key_delay_wait"] > 0.0
            ):
                self._update_active_configs()
                with self._usage_lock:
                    siblings = [
                        c for c in self._active_configs
                        if c.model_name == config.model_name and c.key != config.key
                    ]
                if siblings:
                    sib_snaps = self.budget.selection_snapshot(
                        [
                            (c.key, c.model_name, c.slot.daily_limit, c.daily_limit, self._resolve_pair_rpm(c.model_name))
                            for c in siblings
                        ],
                        per_key_pacing=per_key_pacing,
                        key_delay=key_delay,
                    )
                    if any(s["pair_rpm_wait"] <= 0.0 and s["key_delay_wait"] <= 0.0 for s in sib_snaps):
                        raise APIPairUnavailableError()
            await interruptible_sleep(min(wait, 0.5), cancel_event)

    def confirm_usage(self, config: Optional[ModelConfig] = None, *, reserved=False):
        """Her fiziksel POST öncesinde sayılır; başarısızlıkta geri alınmaz."""
        target = config or self._current
        if target:
            with self._usage_lock:
                attempt = None
                if self.budget is not None and not reserved:
                    attempt, wait, unavailable = self.budget.reserve(
                        target.key, target.model_name, target.slot.daily_limit, target.daily_limit)
                    if unavailable:
                        raise APIPairUnavailableError()
                    if wait > 0:
                        raise ModelCooldownError(wait)
                target.slot._check_day_reset()
                if self.budget is None and (not target.slot.is_active or target.slot.daily_requests >= target.slot.daily_limit):
                    raise AllKeysExhaustedError("Seçili anahtarın günlük deneme sınırı doldu")
                target.slot.increment()
                target.slot.unknown_usage_requests += 1
                target.requests_count += 1
                if self.rotate_keys and len(self.slots) > 1:
                    slot_idx = self._slot_indices.get(id(target.slot))
                    if slot_idx is not None:
                        self._model_key_cursor[target.model_name] = (slot_idx + 1) % len(self.slots)
                return attempt

    def record_tokens(self, config: ModelConfig, tokens: Optional[int], attempt_id=None):
        if self.budget is not None:
            self.budget.finish(attempt_id, tokens)
        self._overload_strikes.pop(config.model_name, None)
        with self._usage_lock:
            self._last_error_reasons.pop(f"pair:{id(config.slot)}:{config.model_name}", None)
            self._last_error_reasons.pop(f"key:{id(config.slot)}", None)
            if tokens is not None:
                config.slot.total_tokens += tokens
                config.slot.unknown_usage_requests -= 1

    def record_failure(self, config: ModelConfig, attempt_id=None, *, refund_rpm: bool = False):
        if self.budget is not None:
            self.budget.finish(attempt_id, failed=True, refund_rpm=refund_rpm)
        with self._usage_lock:
            config.slot.failed_requests += 1

    def mark_model_overloaded(self, model_name: str, retry_after: float = 0.0,
                              status_code: int = 503) -> float:
        """5xx sunucu yoğunluğu modele aittir; modeli tüm anahtarlarda beklemeye al.

        Ardışık yoğunlukta süre büyür (15, 30, 60, ... en çok 300 s); başarılı
        yanıt sayacı sıfırlar. Böylece sıradaki modeller denenir, hepsi
        yoğunsa ``get_next_async`` en yakın cooldown bitimini bekler.
        """
        with self._usage_lock:
            strikes = self._overload_strikes.get(model_name, 0) + 1
            self._overload_strikes[model_name] = strikes
            cooldown = max(float(retry_after or 0.0),
                           min(self.OVERLOAD_MAX_COOLDOWN,
                               self.OVERLOAD_BASE_COOLDOWN * (2 ** min(strikes - 1, 8))))
            until = time.monotonic() + cooldown
            matching_pairs = [pair for pair in self.model_configs if pair.model_name == model_name]
            for pair in matching_pairs:
                pair._cooldown_until = max(pair._cooldown_until, until)
                self._last_error_reasons[f"pair:{id(pair.slot)}:{pair.model_name}"] = "server_overload"
        if self.budget is not None:
            for pair in matching_pairs:
                self.budget.block(pair.key, model_name, seconds=cooldown, reason="server_overload")
        self._update_active_configs()
        self.logger.warning(
            "HTTP %s (sunucu yoğun): '%s' tüm anahtarlarda %.0fs beklemeye alındı "
            "(ardışık %d); sıradaki modele geçiliyor.",
            status_code, model_name, cooldown, strikes)
        return cooldown

    def apply_http_error(self, config: ModelConfig, error):
        """Kalıcı/geçici HTTP hatalarını kategori ve uygun cooldown ile bütçeye işler."""
        if error.transient and 500 <= error.status_code < 600:
            self.mark_model_overloaded(config.model_name, error.retry_after, error.status_code)
            return
        if error.transient:
            if getattr(error, "daily_quota_exhausted", False):
                now_mono = time.monotonic()
                with self._usage_lock:
                    events = [
                        (ts, k) for ts, k in self._recent_daily_429.get(config.model_name, [])
                        if now_mono - ts <= self.SHARED_QUOTA_WINDOW_SECONDS
                    ]
                    events.append((now_mono, config.key))
                    self._recent_daily_429[config.model_name] = events
                    distinct_keys = {k for _, k in events}
                    if len(distinct_keys) >= 2 and not self.shared_quota_suspected:
                        self.shared_quota_suspected = True
                        self.logger.warning(
                            "Birden fazla anahtar '%s' modelinde peş peşe günlük kota (429) aldı; "
                            "aynı proje/kota sınırını paylaşıyor olabilirler.",
                            config.model_name,
                        )
                if self.provider == "gemini":
                    from .api_budget import seconds_until_next_pacific_midnight
                    clock_now = self.budget.clock() if self.budget is not None else time.time()
                    base_cooldown = seconds_until_next_pacific_midnight(clock_now)
                else:
                    base_cooldown = self.DAILY_QUOTA_COOLDOWN
                cooldown = max(error.retry_after, base_cooldown)
                reason = "HTTP 429 Günlük Kota"
                b_reason = "daily_quota"
            else:
                cooldown = max(
                    error.retry_after, 60.0 if error.status_code == 429 else 5.0)
                reason = f"HTTP {error.status_code}"
                b_reason = "rpm_limit" if error.status_code == 429 else "server_overload"
            self.mark_rate_limited(config, cooldown=cooldown, reason=reason, budget_reason=b_reason)
        elif getattr(error, "billing_insufficient", False) or error.status_code == 402:
            if self.budget is not None:
                self.budget.block(
                    config.key,
                    config.model_name,
                    seconds=self.BILLING_COOLDOWN,
                    whole_key=True,
                    reason="billing_empty",
                )
            with self._usage_lock:
                config.slot._cooldown_until = max(
                    config.slot._cooldown_until,
                    time.monotonic() + self.BILLING_COOLDOWN,
                )
                self._last_error_reasons[f"key:{id(config.slot)}"] = "billing_empty"
            self.logger.warning(
                "HTTP 402 (bakiye yetersiz): anahtar (%s) %.0fs beklemeye alındı.",
                config.key_preview,
                self.BILLING_COOLDOWN,
            )
        elif error.status_code == 401 or error.invalid_key:
            if self.budget is not None:
                self.budget.block(config.key, config.model_name, disabled=True, whole_key=True, reason="auth_invalid")
            with self._usage_lock:
                config.slot.is_active = False
                self._last_error_reasons[f"key:{id(config.slot)}"] = "auth_invalid"
        elif error.status_code == 404:
            if self.budget is not None:
                self.budget.block(config.key, config.model_name, disabled=True, reason="model_not_found")
            with self._usage_lock:
                config.is_active = False
                self._last_error_reasons[f"pair:{id(config.slot)}:{config.model_name}"] = "model_not_found"
        elif error.status_code == 400:
            if self.budget is not None:
                self.budget.block(
                    config.key,
                    config.model_name,
                    seconds=self.BAD_REQUEST_COOLDOWN,
                    reason="bad_request",
                )
            with self._usage_lock:
                config._cooldown_until = max(
                    config._cooldown_until,
                    time.monotonic() + self.BAD_REQUEST_COOLDOWN,
                )
                self._last_error_reasons[f"pair:{id(config.slot)}:{config.model_name}"] = "bad_request"
        else:
            cat = getattr(error, "error_category", "disabled")
            if self.budget is not None:
                self.budget.block(config.key, config.model_name, disabled=True, reason=cat)
            with self._usage_lock:
                config.is_active = False
                self._last_error_reasons[f"pair:{id(config.slot)}:{config.model_name}"] = cat
        self._update_active_configs()

    def mark_exhausted(self, config: Optional[ModelConfig] = None):
        with self._usage_lock:
            target = config or self._current
        if not target:
            return

        if self.budget is not None:
            self.budget.block(target.key, target.model_name, disabled=True)
        with self._usage_lock:
            target.is_active = False
        self._update_active_configs()
        with self._usage_lock:
            remaining = len(self._active_configs)
            cooldown_left = self._cooldown_remaining()
        self.logger.warning(
            f"Kota Tükendi: '{target.model_name}' ({target.key_preview}) devre dışı bırakıldı. "
            f"Kalan aktif model kombinasyonu: {remaining}"
        )

        if remaining == 0 and cooldown_left <= 0:
            self._raise_exhausted()

    def get_stats(self) -> Dict:
        self._update_active_configs()
        with self._usage_lock:
            stats = {
                "total_slots": len(self.slots),
                "total_combinations": len(self.model_configs),
                "active_combinations": len(self._active_configs),
                "disabled_models": list(self._disabled_models),
                "cooldown_models": list(self._cooldown_models.keys()),
                "total_requests": sum(s.total_requests for s in self.slots),
                "failed_requests": sum(s.failed_requests for s in self.slots),
                "total_tokens": sum(s.total_tokens for s in self.slots),
                "unknown_usage_requests": sum(s.unknown_usage_requests for s in self.slots),
            }
            keys_snapshot = [slot.key for slot in self.slots]
        if self.budget is not None:
            shared = self.budget.stats(keys_snapshot)
            stats.update(total_requests=shared["requests"], total_tokens=shared["tokens"],
                         failed_requests=shared["failed"], unknown_usage_requests=shared["unknown"])
        return stats


def _dominant_exhaustion_category(reasons: List[str]) -> str:
    cleaned = [r for r in reasons if r]
    if not cleaned:
        return "exhausted"
    unique = set(cleaned)
    if unique == {"auth_invalid"}:
        return "auth_invalid"
    if unique == {"billing_empty"}:
        return "billing_empty"
    if unique == {"model_not_found"}:
        return "model_not_found"
    if "daily_quota" in unique and (cleaned.count("daily_quota") * 2 >= len(cleaned) or unique <= {"daily_quota", "rpm_limit", "server_overload"}):
        return "daily_quota"
    if unique <= {"rpm_limit", "server_overload"}:
        return "rpm_limit" if "rpm_limit" in unique else "overloaded"
    if "auth_invalid" in unique:
        return "auth_invalid"
    if "billing_empty" in unique:
        return "billing_empty"
    if "model_not_found" in unique:
        return "model_not_found"
    return "mixed"


def _format_exhaustion_message(
    category: str,
    min_cooldown_seconds: float,
    shared_quota_suspected: bool,
    format_dur,
) -> str:
    wait_txt = f" En erken açılma: ~{format_dur(min_cooldown_seconds)}." if min_cooldown_seconds > 0 else ""
    if category == "auth_invalid":
        return "Tüm API anahtarları geçersiz veya yetkisiz (HTTP 401/403). Ayarlar'dan anahtarlarınızı kontrol edin."
    if category == "billing_empty":
        return f"API hesabınızda bakiye/kredi yetersiz (HTTP 402). Bakiye ekledikten sonra engelleri sıfırlayıp tekrar deneyin.{wait_txt}"
    if category == "model_not_found":
        return "Seçili modeller bu sağlayıcıda bulunamadı (HTTP 404). Ayarlar'dan model listesini güncelleyin."
    if category == "daily_quota":
        hint = " Birden fazla anahtarınız aynı proje/kota sınırına takılıyor olabilir." if shared_quota_suspected else ""
        return f"Tüm anahtarların günlük API kotası doldu.{wait_txt}{hint}"
    if category == "rpm_limit":
        return f"API hız sınırına takıldı; kısa süre sonra tekrar deneyin.{wait_txt}"
    if category == "overloaded":
        return f"API sunucusu geçici olarak çok yoğun.{wait_txt}"
    return f"Kullanılabilir API anahtarı veya model kalmadı. Ayarlar'dan anahtar durumunu kontrol edin.{wait_txt}"


def preflight_api_pool(config, data_dir) -> Dict[str, Any]:
    """Pure local check (0 network calls) verifying the key/model pool before starting a job."""
    from .api_budget import APIBudget, format_duration_tr

    entries = [e for e in getattr(config, "api_keys", ()) if getattr(e, "key", "")]
    models = list(getattr(config, "models", ()) or ())
    if not entries:
        return {
            "ok": False,
            "ready_count": 0,
            "total_count": 0,
            "min_cooldown_seconds": 0.0,
            "category": "no_api_key",
            "message": "Önce Ayarlar'dan en az bir API anahtarı ekleyin.",
            "suggested_action": "open_settings",
        }
    if not models:
        return {
            "ok": False,
            "ready_count": 0,
            "total_count": 0,
            "min_cooldown_seconds": 0.0,
            "category": "no_model",
            "message": "Önce Ayarlar'dan en az bir model ekleyin.",
            "suggested_action": "open_settings",
        }

    candidates = []
    for entry in entries:
        entry_models = list(getattr(entry, "models", ()) or models)
        limits = getattr(entry, "model_daily_limits", {}) or {}
        for m in entry_models:
            candidates.append((entry.key, m, int(entry.daily_limit), int(limits.get(m, entry.daily_limit))))

    if not candidates:
        return {
            "ok": False,
            "ready_count": 0,
            "total_count": 0,
            "min_cooldown_seconds": 0.0,
            "category": "no_model",
            "message": "Kullanılabilir anahtar/model eşleşmesi yok.",
            "suggested_action": "open_settings",
        }

    try:
        budget = APIBudget(data_dir)
        snaps = budget.selection_snapshot(candidates)
    except Exception:
        # Don't block startup if budget read itself throws; runtime check will handle it cleanly.
        return {
            "ok": True,
            "ready_count": len(candidates),
            "total_count": len(candidates),
            "min_cooldown_seconds": 0.0,
            "category": "",
            "message": "",
            "suggested_action": "",
        }

    ready_count = sum(1 for s in snaps if s["ready"])
    total_count = len(snaps)
    if ready_count > 0:
        return {
            "ok": True,
            "ready_count": ready_count,
            "total_count": total_count,
            "min_cooldown_seconds": 0.0,
            "category": "",
            "message": "",
            "suggested_action": "",
        }

    cooldowns = [float(s["cooldown_wait"]) for s in snaps if float(s["cooldown_wait"]) > 0]
    min_cool = min(cooldowns) if cooldowns else 0.0
    reasons = [
        (s.get("key_reason") or s.get("pair_reason") or ("disabled" if s.get("disabled") else "daily_quota"))
        for s in snaps
    ]
    category = _dominant_exhaustion_category(reasons)

    # Short cooldowns (< 5 min, e.g. 45s RPM/503) are allowed to start and wait automatically.
    if min_cool > 0 and min_cool < 300.0:
        return {
            "ok": True,
            "ready_count": 0,
            "total_count": total_count,
            "min_cooldown_seconds": min_cool,
            "category": category,
            "message": f"Tüm anahtarlar kısa beklemede (~{format_duration_tr(min_cool)}); açılınca otomatik devam edilecek.",
            "suggested_action": "",
        }

    suggested = "open_settings" if category in ("auth_invalid", "model_not_found") else "reenable_blocks"
    message = _format_exhaustion_message(category, min_cool, False, format_duration_tr)
    return {
        "ok": False,
        "ready_count": 0,
        "total_count": total_count,
        "min_cooldown_seconds": min_cool,
        "category": category,
        "message": message,
        "suggested_action": suggested,
    }
