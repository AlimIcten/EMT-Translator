"""Persistent, process-safe local API budgets. No keys or request text on disk."""
from contextlib import contextmanager
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import time
from typing import Optional
import uuid

from .config import _atomic_write_json, _settings_write_lock
from .settings_coordinator import configuration_guard
from .exceptions import APIBudgetError, ConfigValidationError


def _us_pacific_dst_bounds(year: int):
    """Return (dst_start_utc, dst_end_utc) for US Pacific Time (post-2007 rules)."""
    mar1 = date(year, 3, 1)
    second_sun_mar = mar1 + timedelta(days=((6 - mar1.weekday()) % 7) + 7)
    dst_start_utc = datetime(second_sun_mar.year, second_sun_mar.month, second_sun_mar.day, 10, 0, tzinfo=timezone.utc)
    nov1 = date(year, 11, 1)
    first_sun_nov = nov1 + timedelta(days=(6 - nov1.weekday()) % 7)
    dst_end_utc = datetime(first_sun_nov.year, first_sun_nov.month, first_sun_nov.day, 9, 0, tzinfo=timezone.utc)
    return dst_start_utc, dst_end_utc


def _pacific_offset_hours(utc_dt: datetime) -> int:
    start, end = _us_pacific_dst_bounds(utc_dt.year)
    return -7 if start <= utc_dt < end else -8


def seconds_until_next_pacific_midnight(
    now: Optional[float] = None,
    *,
    buffer_seconds: float = 120.0,
    min_seconds: float = 300.0,
) -> float:
    """Return seconds until next 00:00 America/Los_Angeles without tzdata/zoneinfo."""
    ts = time.time() if now is None else float(now)
    utc_dt = datetime.fromtimestamp(ts, tz=timezone.utc)
    pt_dt = utc_dt + timedelta(hours=_pacific_offset_hours(utc_dt))
    next_pt_date = pt_dt.date() + timedelta(days=1)
    probe_utc = datetime(next_pt_date.year, next_pt_date.month, next_pt_date.day, 8, 0, tzinfo=timezone.utc)
    offset_hours = _pacific_offset_hours(probe_utc)
    next_midnight_utc = datetime(
        next_pt_date.year, next_pt_date.month, next_pt_date.day, tzinfo=timezone.utc
    ) - timedelta(hours=offset_hours)
    raw = (next_midnight_utc - utc_dt).total_seconds() + max(0.0, float(buffer_seconds))
    upper = 86400.0 + max(0.0, float(buffer_seconds))
    return max(float(min_seconds), min(upper, raw))


def format_duration_tr(seconds: float) -> str:
    """Format remaining cooldown seconds into a compact Turkish string."""
    total = max(0, int(math.ceil(float(seconds or 0))))
    if total <= 0:
        return "0s"
    if total < 60:
        return f"{total}s"
    minutes, _ = divmod(total + 59, 60) if total >= 3600 else divmod(total, 60)
    if total < 3600:
        return f"{minutes} dk"
    hours = total // 3600
    rem_min = (total % 3600) // 60
    if rem_min > 0:
        return f"{hours}s {rem_min}dk"
    return f"{hours}s"


_REASON_PRIORITY = {
    "auth_invalid": 100,
    "billing_empty": 90,
    "daily_quota": 80,
    "model_not_found": 70,
    "bad_request": 60,
    "rpm_limit": 50,
    "server_overload": 40,
}


@contextmanager
def _budget_errors():
    try:
        yield
    except APIBudgetError:
        raise
    except (OSError, ConfigValidationError, ValueError, TypeError, KeyError, UnicodeError, AttributeError):
        raise APIBudgetError("API bütçe kaydı doğrulanamadı veya kaydedilemedi; yeni istekler durduruldu.") from None


class APIBudget:
    def __init__(self, directory, rpm=12, min_delay=2.0, *, clock=None):
        self.path = Path(directory) / ".api-budget.json"
        self.initial_policy = {"rpm": rpm, "delay": min_delay}
        self.clock = clock or time.time

    @staticmethod
    def identifiers(key, model):
        key_id = hashlib.sha256(key.encode("utf-8")).hexdigest()
        pair_id = hashlib.sha256((key_id + "\0" + model).encode("utf-8")).hexdigest()
        return key_id, pair_id

    @staticmethod
    def _number(value):
        return type(value) in (int, float) and math.isfinite(value) and value >= 0

    @classmethod
    def _validate(cls, data):
        if not isinstance(data, dict) or data.get("version") != 1:
            raise ValueError("invalid budget version")
        policy = data["policy"]
        if type(policy["rpm"]) is not int or not 1 <= policy["rpm"] <= 120 or not cls._number(policy["delay"]):
            raise ValueError("invalid policy")
        if not isinstance(data["window"], list) or not all(cls._number(n) for n in data["window"]):
            raise ValueError("invalid window")
        if data["last"] is not None and not cls._number(data["last"]):
            raise ValueError("invalid last request")
        for kind in ("keys", "pairs"):
            if not isinstance(data[kind], dict):
                raise ValueError("invalid accounts")
            for identity, entry in data[kind].items():
                if len(identity) != 64 or any(c not in "0123456789abcdef" for c in identity):
                    raise ValueError("invalid identity")
                if not isinstance(entry["day"], str) or type(entry["disabled"]) is not bool:
                    raise ValueError("invalid account")
                if not cls._number(entry["until"]):
                    raise ValueError("invalid cooldown")
                for field in ("daily", "requests", "tokens", "unknown", "failed"):
                    if type(entry[field]) is not int or entry[field] < 0:
                        raise ValueError("invalid counter")
                if "daily_tokens" in entry and (type(entry["daily_tokens"]) is not int or entry["daily_tokens"] < 0):
                    raise ValueError("invalid daily token counter")
                if "window" in entry and (
                    not isinstance(entry["window"], list)
                    or not all(cls._number(n) for n in entry["window"])
                ):
                    raise ValueError("invalid pair window")
                if "reason" in entry and (not isinstance(entry["reason"], str) or len(entry["reason"]) > 64):
                    raise ValueError("invalid reason")
                if "last" in entry and entry["last"] is not None and not cls._number(entry["last"]):
                    raise ValueError("invalid last timestamp")
                if "half_open" in entry and type(entry["half_open"]) is not bool:
                    raise ValueError("invalid half_open flag")
        if not isinstance(data["pending"], dict):
            raise ValueError("invalid pending requests")
        for attempt in data["pending"].values():
            if (attempt["key"] not in data["keys"] or attempt["pair"] not in data["pairs"]
                    or not cls._number(attempt["at"])):
                raise ValueError("invalid pending request")
        return data

    @contextmanager
    def _transaction(self, *, write=True, cancel_event=None):
        with _budget_errors(), configuration_guard(self.path.parent, cancel_event), _settings_write_lock(self.path, cancel_event):
            try:
                existed = self.path.exists()
                if existed:
                    data = self._validate(json.loads(self.path.read_text(encoding="utf-8")))
                else:
                    data = {"version": 1, "policy": dict(self.initial_policy), "window": [],
                            "last": None, "keys": {}, "pairs": {}, "pending": {}}
                    self._validate(data)
            except (ValueError, TypeError, KeyError, UnicodeError, AttributeError):
                raise APIBudgetError("API bütçe kaydı bozuk; dosya korunarak işlem durduruldu.") from None
            original = deepcopy(data) if write else None
            yield data
            if write and (not existed or data != original):
                _atomic_write_json(self.path, self._validate(data))

    def configure(self, rpm, min_delay):
        with self._transaction() as data:
            data["policy"] = {"rpm": rpm, "delay": min_delay}

    def _account(self, table, identity, now):
        day = datetime.fromtimestamp(now, timezone.utc).date().isoformat()
        entry = table.setdefault(identity, {"day": day, "daily": 0, "daily_tokens": 0,
                                           "requests": 0, "tokens": 0, "unknown": 0, "failed": 0,
                                           "disabled": False, "until": 0.0, "window": []})
        if entry["day"] < day:
            entry["day"], entry["daily"], entry["daily_tokens"] = day, 0, 0
        else:
            entry.setdefault("daily_tokens", 0)
        entry.setdefault("window", [])
        return entry

    def _availability(self, data, key, model, key_limit, pair_limit, now):
        key_id, pair_id = self.identifiers(key, model)
        accounts = (self._account(data["keys"], key_id, now),
                    self._account(data["pairs"], pair_id, now))
        if any(e["disabled"] or e["daily"] >= limit for e, limit in zip(accounts, (key_limit, pair_limit))):
            return False, 0.0
        wait = max(0.0, *(e["until"] - now for e in accounts))
        return wait == 0, wait

    def availability(self, candidates):
        """Read a consistent snapshot for an ordered set of key/model pairs."""
        with self._transaction(write=False) as data:
            now = self.clock()
            return [self._availability(data, *candidate, now) for candidate in candidates]

    def pair_rpm_waits(self, candidates):
        """Return seconds until each (key, model, pair_rpm) pair can send within its 60s window."""
        with self._transaction(write=False) as data:
            now = self.clock()
            waits = []
            for key, model, pair_rpm in candidates:
                if pair_rpm is None or pair_rpm <= 0:
                    waits.append(0.0)
                    continue
                _, pair_id = self.identifiers(key, model)
                entry = data["pairs"].get(pair_id)
                if not entry:
                    waits.append(0.0)
                    continue
                win = sorted(t for t in (entry.get("window") or ()) if now - t < 60)
                if len(win) >= pair_rpm:
                    waits.append(max(0.0, 60.0 - (now - win[-pair_rpm])))
                else:
                    waits.append(0.0)
            return waits

    def selection_snapshot(
        self,
        candidates,
        *,
        per_key_pacing: bool = False,
        key_delay: Optional[float] = None,
    ):
        """Single locked read returning rotation & health metrics for each candidate.

        Each candidate is (key, model, key_limit, pair_limit[, pair_rpm]).
        """
        with self._transaction(write=False) as data:
            now = self.clock()
            today = datetime.fromtimestamp(now, timezone.utc).date().isoformat()
            policy = data["policy"]
            eff_delay = (
                max(0.0, float(key_delay))
                if key_delay is not None
                else min(float(policy["delay"]), 1.5)
            )
            results = []
            for cand in candidates:
                key, model, key_limit, pair_limit = cand[:4]
                pair_rpm = cand[4] if len(cand) > 4 else None
                key_id, pair_id = self.identifiers(key, model)
                k_entry = data["keys"].get(key_id)
                p_entry = data["pairs"].get(pair_id)

                k_disabled = bool(k_entry["disabled"]) if k_entry else False
                p_disabled = bool(p_entry["disabled"]) if p_entry else False
                k_until = float(k_entry["until"]) if k_entry else 0.0
                p_until = float(p_entry["until"]) if p_entry else 0.0
                k_daily = int(k_entry["daily"]) if (k_entry and k_entry["day"] == today) else 0
                p_daily = int(p_entry["daily"]) if (p_entry and p_entry["day"] == today) else 0
                cooldown_wait = max(0.0, k_until - now, p_until - now)

                limit_hit = (k_daily >= key_limit) or (p_daily >= pair_limit)
                ready = (not k_disabled) and (not p_disabled) and (not limit_hit) and cooldown_wait == 0.0

                pair_rpm_wait = 0.0
                if pair_rpm is not None and pair_rpm > 0 and p_entry:
                    win = sorted(t for t in (p_entry.get("window") or ()) if now - t < 60)
                    if len(win) >= pair_rpm:
                        pair_rpm_wait = max(0.0, 60.0 - (now - win[-pair_rpm]))

                key_delay_wait = 0.0
                last_used = float(k_entry["last"]) if (k_entry and k_entry.get("last") is not None) else None
                pair_last = float(p_entry["last"]) if (p_entry and p_entry.get("last") is not None) else None
                if per_key_pacing and eff_delay > 0 and pair_last is not None:
                    elapsed = now - pair_last
                    if elapsed < 0:
                        key_delay_wait = eff_delay
                    elif elapsed < eff_delay:
                        key_delay_wait = eff_delay - elapsed

                k_reason = str(k_entry.get("reason") or "") if k_entry else ""
                p_reason = str(p_entry.get("reason") or "") if p_entry else ""
                reason = k_reason or p_reason
                half_open = bool((k_entry and k_entry.get("half_open")) or (p_entry and p_entry.get("half_open")))
                results.append({
                    "ready": ready,
                    "cooldown_wait": cooldown_wait,
                    "pair_rpm_wait": pair_rpm_wait,
                    "key_delay_wait": key_delay_wait,
                    "daily_used": k_daily,
                    "pair_daily_used": p_daily,
                    "daily_limit": key_limit,
                    "last_used": last_used,
                    "half_open": half_open,
                    "disabled": k_disabled or p_disabled,
                    "key_disabled": k_disabled,
                    "reason": reason,
                    "key_reason": k_reason,
                    "pair_reason": p_reason,
                })
            return results

    def reserve(
        self,
        key,
        model,
        key_limit=2000,
        pair_limit=2000,
        cancel_event=None,
        *,
        pair_rpm=None,
        per_key_pacing: bool = False,
        key_delay: Optional[float] = None,
    ):
        """Return (attempt_id, wait, unavailable); reserve immediately before POST."""
        with self._transaction(cancel_event=cancel_event) as data:
            now = self.clock()
            available, wait = self._availability(data, key, model, key_limit, pair_limit, now)
            if not available:
                return None, wait, wait == 0
            # A backward wall-clock adjustment is conservative: old grants stay
            # in the window and no extra budget is made available.
            data["window"] = sorted(t for t in data["window"] if now - t < 60)
            policy = data["policy"]
            key_id, pair_id = self.identifiers(key, model)
            key_entry = self._account(data["keys"], key_id, now)
            pair_entry = self._account(data["pairs"], pair_id, now)

            if per_key_pacing:
                eff_delay = (
                    max(0.0, float(key_delay))
                    if key_delay is not None
                    else min(float(policy["delay"]), 0.5)
                )
                pair_last = pair_entry.get("last")
                if eff_delay > 0 and pair_last is not None:
                    elapsed = now - pair_last
                    if elapsed < 0:
                        wait = max(wait, eff_delay)
                    elif elapsed < eff_delay:
                        wait = max(wait, eff_delay - elapsed)
            else:
                if len(data["window"]) >= policy["rpm"]:
                    wait = max(wait, 60 - (now - data["window"][-policy["rpm"]]))
                if data["last"] is not None:
                    wait = max(wait, policy["delay"] - (now - data["last"]))

            pair_window = sorted(t for t in (pair_entry.get("window") or ()) if now - t < 60)
            pair_entry["window"] = pair_window
            if pair_rpm is not None and pair_rpm > 0 and len(pair_window) >= pair_rpm:
                wait = max(wait, 60 - (now - pair_window[-pair_rpm]))
            if wait > 0:
                return None, min(wait, 300.0), False

            for entry in (key_entry, pair_entry):
                entry["daily"] += 1
                entry["requests"] += 1
                entry["unknown"] += 1
                if entry.get("reason") and entry["until"] <= now and not entry["disabled"]:
                    entry["half_open"] = True
            if per_key_pacing:
                key_entry["last"] = now
                pair_entry["last"] = now
            pair_entry["window"].append(now)
            data["last"] = now
            data["window"].append(now)
            # Old abandoned attempts retain their unknown counters; they no
            # longer need individual completion handles after seven days.
            data["pending"] = {k: v for k, v in data["pending"].items() if now - v["at"] < 7 * 86400}
            attempt = uuid.uuid4().hex
            data["pending"][attempt] = {"key": key_id, "pair": pair_id, "at": now}
            return attempt, 0.0, False

    @staticmethod
    def _pop_window_timestamp(window: list, target: float) -> bool:
        for idx in range(len(window) - 1, -1, -1):
            if abs(float(window[idx]) - target) < 1e-6:
                window.pop(idx)
                return True
        return False

    def finish(self, attempt_id, tokens=None, *, failed=False, refund_rpm: bool = False):
        """Idempotent accounting. A crash leaves a counted, unknown attempt.

        When ``failed=True`` and ``refund_rpm=True`` (used for 5xx/transport
        failures, never for 429), the attempt's timestamp is removed from the
        60-second sliding RPM window so transient server/network errors do not
        burn healthy RPM slots.
        """
        if tokens is not None and (type(tokens) is not int or tokens < 0):
            raise ValueError("invalid token count")
        with self._transaction() as data:
            attempt = data["pending"].pop(attempt_id, None)
            if attempt is None:
                return
            now = self.clock()
            today = datetime.fromtimestamp(now, timezone.utc).date().isoformat()
            for table, identity in ((data["keys"], attempt["key"]), (data["pairs"], attempt["pair"])):
                entry = table[identity]
                if tokens is not None:
                    entry["tokens"] += tokens
                    if entry["day"] == today:
                        entry["daily_tokens"] = int(entry.get("daily_tokens", 0)) + tokens
                    entry["unknown"] -= 1
                if failed:
                    entry["failed"] += 1
                    entry.pop("half_open", None)
                else:
                    entry.pop("half_open", None)
                    if entry["until"] <= now and not entry["disabled"]:
                        entry.pop("reason", None)
            if failed and refund_rpm:
                at = attempt.get("at")
                if at is not None:
                    at_f = float(at)
                    pair_entry = data["pairs"].get(attempt["pair"])
                    if pair_entry is not None:
                        p_win = pair_entry.get("window")
                        if isinstance(p_win, list):
                            self._pop_window_timestamp(p_win, at_f)
                        p_last = pair_entry.get("last")
                        if p_last is not None and abs(float(p_last) - at_f) < 1e-6:
                            if p_win:
                                pair_entry["last"] = p_win[-1]
                            else:
                                pair_entry.pop("last", None)
                    g_win = data.get("window")
                    if isinstance(g_win, list):
                        self._pop_window_timestamp(g_win, at_f)

    def block(self, key, model, *, seconds=0, disabled=False, whole_key=False, reason: str = ""):
        key_id, pair_id = self.identifiers(key, model)
        with self._transaction() as data:
            now = self.clock()
            entry = self._account(data["keys"] if whole_key else data["pairs"],
                                  key_id if whole_key else pair_id, now)
            entry["until"] = max(entry["until"], now + max(0, seconds))
            entry["disabled"] = entry["disabled"] or disabled
            if reason:
                entry["reason"] = str(reason)[:64]

    def reenable(self, candidates, *, clear_cooldowns: bool = False):
        """Explicitly reopen configured keys/pairs; keep all usage counters.

        When ``clear_cooldowns`` is False (default), only disabled flags are
        flipped so callers preserve Retry-After / quota cooldowns. When True,
        active cooldown timestamps and stored failure reasons are also cleared.
        Unlisted pairs stay untouched.
        """
        identities = [self.identifiers(key, model) for key, model in candidates]
        changed = 0
        with self._transaction() as data:
            now = self.clock()
            for table, selected in ((data["keys"], {k for k, _ in identities}),
                                    (data["pairs"], {p for _, p in identities})):
                for identity in selected:
                    entry = table.get(identity)
                    if entry is None:
                        continue
                    modified = False
                    if entry["disabled"]:
                        entry["disabled"] = False
                        modified = True
                    if "reason" in entry and (clear_cooldowns or entry["until"] <= now):
                        entry.pop("reason", None)
                        modified = True
                    if clear_cooldowns:
                        if entry["until"] > 0.0:
                            if entry["until"] > now:
                                modified = True
                            entry["until"] = 0.0
                        if "half_open" in entry:
                            entry.pop("half_open", None)
                            modified = True
                    if modified:
                        changed += 1
        return changed

    def stats(self, keys):
        with self._transaction(write=False) as data:
            identities = {self.identifiers(key, "")[0] for key in keys}
            entries = [data["keys"][identity] for identity in identities if identity in data["keys"]]
            return {field: sum(e[field] for e in entries)
                    for field in ("requests", "tokens", "unknown", "failed")}

    def _format_key_usage_summary(self, data, now, today, key, models=()):
        key_id, _ = self.identifiers(key, "")
        entry = data["keys"].get(key_id)
        if entry is not None:
            same_day = entry["day"] == today
            daily_requests = int(entry["daily"]) if same_day else 0
            daily_tokens = int(entry.get("daily_tokens", 0)) if same_day else 0
            total_requests = int(entry["requests"])
            total_tokens = int(entry["tokens"])
            failed_requests = int(entry["failed"])
            unknown_requests = int(entry["unknown"])
            is_disabled = bool(entry["disabled"])
            key_cooldown = max(0, int(math.ceil(entry["until"] - now)))
            key_reason = str(entry.get("reason") or "") if (is_disabled or key_cooldown > 0) else ""
        else:
            daily_requests = 0
            daily_tokens = 0
            total_requests = 0
            total_tokens = 0
            failed_requests = 0
            unknown_requests = 0
            is_disabled = False
            key_cooldown = 0
            key_reason = ""

        models_list = list(models or ())
        blocked_models = 0
        pair_reasons = []
        pair_cooldowns = []
        for model in models_list:
            _, pair_id = self.identifiers(key, model)
            pair_entry = data["pairs"].get(pair_id)
            if not pair_entry:
                continue
            p_disabled = bool(pair_entry["disabled"])
            p_cool = max(0, int(math.ceil(pair_entry["until"] - now)))
            if p_disabled or p_cool > 0:
                blocked_models += 1
                p_reason = str(pair_entry.get("reason") or "")
                if p_reason:
                    pair_reasons.append(p_reason)
                if p_cool > 0:
                    pair_cooldowns.append(p_cool)

        all_models_blocked = bool(models_list) and blocked_models >= len(models_list)
        dominant_pair_reason = ""
        if pair_reasons:
            dominant_pair_reason = max(pair_reasons, key=lambda r: _REASON_PRIORITY.get(r, 10))
        block_reason = key_reason or (dominant_pair_reason if blocked_models > 0 else "")

        effective_cooldown = key_cooldown
        if effective_cooldown == 0 and all_models_blocked and pair_cooldowns:
            effective_cooldown = min(pair_cooldowns)

        if is_disabled:
            if key_reason == "auth_invalid":
                status_code, status_label = "auth_invalid", "Geçersiz Anahtar (401)"
            else:
                status_code, status_label = "disabled", "Engelli"
        elif key_cooldown > 0:
            if key_reason == "billing_empty":
                status_code = "billing_empty"
                status_label = f"Bakiye Yetersiz (402) · {format_duration_tr(key_cooldown)}"
            elif key_reason == "daily_quota":
                status_code = "daily_quota"
                status_label = f"Günlük Kota Doldu · {format_duration_tr(key_cooldown)}"
            else:
                status_code = "cooldown"
                status_label = f"Beklemede · {format_duration_tr(key_cooldown)}"
        elif all_models_blocked:
            if dominant_pair_reason == "daily_quota":
                status_code = "daily_quota"
                suffix = f" · {format_duration_tr(effective_cooldown)}" if effective_cooldown > 0 else ""
                status_label = f"Günlük Kota Doldu{suffix}"
            elif dominant_pair_reason == "model_not_found":
                status_code, status_label = "disabled", "Model Bulunamadı (404)"
            elif effective_cooldown > 0:
                status_code = "cooldown"
                status_label = f"Beklemede · {format_duration_tr(effective_cooldown)}"
            else:
                status_code, status_label = "disabled", "Tüm Modeller Engelli"
        elif blocked_models > 0:
            status_code = "partial_blocked"
            status_label = f"Kısmen Beklemede ({blocked_models}/{len(models_list)} model)"
        else:
            status_code, status_label = "active", "Aktif"

        return {
            "daily_requests": daily_requests,
            "daily_tokens": daily_tokens,
            "total_requests": total_requests,
            "total_tokens": total_tokens,
            "failed_requests": failed_requests,
            "unknown_requests": unknown_requests,
            "is_disabled": is_disabled,
            "cooldown_seconds": key_cooldown,
            "effective_cooldown_seconds": effective_cooldown,
            "blocked_models_count": blocked_models,
            "block_reason": block_reason,
            "status_code": status_code,
            "status_label": status_label,
            "requests": daily_requests,
            "tokens": total_tokens,
        }

    def keys_usage_summaries(self, keys, models=()):
        """Return per-key usage summaries for all ``keys`` in a single locked read."""
        unique_keys = list(dict.fromkeys(str(k) for k in (keys or ()) if k))
        if not unique_keys:
            return {}
        with self._transaction(write=False) as data:
            now = self.clock()
            today = datetime.fromtimestamp(now, timezone.utc).date().isoformat()
            return {
                key: self._format_key_usage_summary(data, now, today, key, models)
                for key in unique_keys
            }

    def key_usage_summary(self, key, models=()):
        """Return both daily and all-time usage counters plus block/cooldown status for one key."""
        with self._transaction(write=False) as data:
            now = self.clock()
            today = datetime.fromtimestamp(now, timezone.utc).date().isoformat()
            return self._format_key_usage_summary(data, now, today, key, models)
