"""Hybrid (deterministic + Gemini) custom user glossary auditor."""

from __future__ import annotations

import json
import re
import threading
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from .exceptions import (
    AllKeysExhaustedError,
    APIBudgetError,
    APIHTTPError,
    APIPairUnavailableError,
    APITransportError,
    EmptyResponseError,
    RateLimitError,
    TranslationCancelledError,
)
from .gemini_client import GeminiClient, extract_text
from .glossary import (
    Glossary,
    _PURE_KATAKANA_RE,
    _normalize_apostrophe,
    _tr_lower,
    is_valid_glossary_term,
)
from .logger import get_logger

_AUDIT_BATCH_SIZE = 40
_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.S | re.I)

_AUDIT_SYSTEM_PROMPT = """Sen Re:Zero (Arc 1-10, Syosetu JP & Witch Cult Translations Manual of Style) Türkçe çeviri baş editörüsün.
Görevin: Kullanıcının özel sözlüğüne sonradan eklenen terimleri ACIMASIZCA denetleyip hatalıları bulmak.

Her kayıt için şu 5 kusurdan herhangi biri varsa kesinlikle işaretle:
1. Türkçe yazım hatası, bozuk veya uydurma Türkçe kelime (örn. "Tsubay Komutan Yardımcısı" -> "Komutan Yardımcısı").
2. Yanlış çeviri, aşırı düz (literal) çeviri veya cinsiyet/unvan hatası (örn. "Feathered Mole" -> "Kanatlı Ejder" YANLIŞ, doğrusu "Kanatlı Köstebek"; "Scorching Lady" -> "Kavurucu Dük" YANLIŞ, doğrusu "Kavurucu Leydi"; "ファネルの実" -> "Huni Meyvesi" YANLIŞ, doğrusu "Fanel Meyvesi").
3. Türkçeye çevrilmeden İngilizce/Japonca bırakılmış sıradan karşılık (örn. "ペア" -> "Pear", "制天球" -> "Seitenkyuu", "Warlock" -> "Majin"). Not: Re:Zero'nun kasıtlı isekai özel adları (Ringa, Oredge, Grap, Sloberry, Cor Leonis, Shamak, Lyulyre, Gyras, Wafuu, Wasou vb.) ve özel kişi/yer adları DOĞRUDUR.
4. Normal metinde çok sık geçip bağlamı bozacak tehlikeli kısa/sıradan kelime veya parça (örn. "Blink", "ペア", "スク", "One Blow", "ミルク", "メイド").
5. Tekil-çoğul uyuşmazlığı veya ana sözlükle (base_override_tr / related_base) gereksiz yazım çelişkisi (örn. ana sözlükte "Iscar" varken "Iskar").

Karar kuralları:
- Terim Re:Zero bağlamında doğru ve yararlıysa: verdict = "ok".
- Terim geçerli bir Re:Zero terimi ama Türkçe çevirisi hatalı/eksik/yazım hatalıysa: verdict = "fix", suggested_tr = en doğru Türkçe karşılık, reason = kısa (en fazla 12 kelime) Türkçe gerekçe.
- Terim sözlükte hiç olmamalıysa (sıradan kelime, tehlikeli çakışma, kırpık/anlamsız, gereksiz çelişki): verdict = "delete", reason = kısa (en fazla 12 kelime) Türkçe gerekçe.

Sadece geçerli JSON döndür:
{"items": [{"id": 0, "verdict": "ok"|"fix"|"delete", "suggested_tr": "", "reason": "..."}]}
"""


@dataclass(frozen=True)
class AuditItem:
    key: str
    current_tr: str
    action: str  # "delete" | "fix"
    suggested_tr: str
    reason: str
    source: str  # "deterministic" | "ai"
    selected: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class GlossaryAuditReport:
    total_checked: int
    clean_count: int
    ai_used: bool
    ai_note: str
    items: List[AuditItem]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_checked": self.total_checked,
            "clean_count": self.clean_count,
            "ai_used": self.ai_used,
            "ai_note": self.ai_note,
            "items": [it.to_dict() for it in self.items],
        }


def _parse_audit_response(raw_text: str, *, strict: bool = False) -> List[Dict[str, Any]]:
    text = (raw_text or "").strip()
    if not text:
        if strict:
            raise ValueError("Boş denetim yanıtı")
        return []
    fence = _JSON_FENCE_RE.search(text)
    if fence:
        text = fence.group(1).strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end <= start:
            if strict:
                raise ValueError("Geçersiz denetim JSON yanıtı")
            return []
        try:
            parsed = json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            if strict:
                raise ValueError("Geçersiz denetim JSON yanıtı")
            return []
    if isinstance(parsed, dict) and isinstance(parsed.get("items"), list):
        return [x for x in parsed["items"] if isinstance(x, dict)]
    if isinstance(parsed, list):
        return [x for x in parsed if isinstance(x, dict)]
    if strict:
        raise ValueError("Beklenmeyen denetim yanıt şeması")
    return []


def _find_related_base_terms(
    key: str,
    tr: str,
    base_items: Sequence[Tuple[str, ...]],
    limit: int = 3,
) -> List[str]:
    low_k = _normalize_apostrophe(key).lower()
    low_tr = tr.lower()
    tokens = [t for t in re.split(r"[\s・\-']+", low_k) if len(t) >= 3]
    tr_tokens = [t for t in re.split(r"[\s\-']+", low_tr) if len(t) >= 4]
    related: List[str] = []
    for item in base_items:
        if len(item) >= 4:
            bk, bv, lbk, lbv = item[0], item[1], item[2], item[3]
        else:
            bk, bv = item[0], item[1]
            lbk = _normalize_apostrophe(bk).lower()
            lbv = bv.lower()
        if lbk == low_k:
            continue
        if (
            (len(low_k) >= 3 and (low_k in lbk or lbk in low_k))
            or any(t in lbk for t in tokens)
            or any(t in lbv for t in tr_tokens)
        ):
            related.append(f"{bk}={bv}")
            if len(related) >= limit:
                break
    return related


def _run_deterministic_audit(
    glossary: Glossary,
    user_terms: Dict[str, str],
) -> Tuple[List[AuditItem], List[Dict[str, Any]]]:
    base_norm_lower: Dict[str, Tuple[str, str]] = {}
    base_katakana_by_tr: Dict[str, List[str]] = {}
    base_items: List[Tuple[str, str, str, str]] = []
    for base_k, (base_tr, _cat) in getattr(glossary, "_base_jp_to_tr", {}).items():
        nk = _normalize_apostrophe(base_k).lower()
        base_norm_lower[nk] = (base_k, base_tr)
        base_items.append((base_k, base_tr, nk, base_tr.lower()))
        if _PURE_KATAKANA_RE.fullmatch(base_k):
            base_katakana_by_tr.setdefault(_tr_lower(base_tr), []).append(base_k)

    seen_norm_keys: Dict[str, str] = {}
    det_items: List[AuditItem] = []
    for_ai: List[Dict[str, Any]] = []

    for raw_k, raw_v in sorted(user_terms.items(), key=lambda kv: kv[0].lower()):
        k = str(raw_k).strip()
        v = str(raw_v).strip()
        norm_k = _normalize_apostrophe(k)
        low_nk = norm_k.lower()

        # 1. Geçersiz / şablon / slash / kırpık anahtar
        if not is_valid_glossary_term(norm_k, v, strict_auto=False):
            det_items.append(
                AuditItem(
                    key=k,
                    current_tr=v,
                    action="delete",
                    suggested_tr="",
                    reason="Geçersiz terim biçimi (şablon, kırpık ek veya yasaklı karakter).",
                    source="deterministic",
                )
            )
            continue

        # 2. Eski 12-karakter katakana kırpılması
        if _PURE_KATAKANA_RE.fullmatch(norm_k) and len(norm_k) == 12:
            full_cands = base_katakana_by_tr.get(_tr_lower(v), ())
            matched_full = next((fk for fk in full_cands if len(fk) > len(norm_k) and fk.startswith(norm_k)), None)
            if matched_full:
                det_items.append(
                    AuditItem(
                        key=k,
                        current_tr=v,
                        action="delete",
                        suggested_tr="",
                        reason=f"Kırpılmış katakana parçası (tam hâli ana sözlükte: {matched_full}).",
                        source="deterministic",
                    )
                )
                continue

        # 3. Ana sözlükle birebir veya apostrof-normalize tekrar
        base_hit = base_norm_lower.get(low_nk)
        if base_hit is not None and _tr_lower(base_hit[1].strip()) == _tr_lower(v):
            det_items.append(
                AuditItem(
                    key=k,
                    current_tr=v,
                    action="delete",
                    suggested_tr="",
                    reason="Ana sözlükte aynı karşılıkla zaten mevcut.",
                    source="deterministic",
                )
            )
            continue

        # 4. Aynı özel sözlük içinde kıvrık kesme işareti tekrarı
        if low_nk in seen_norm_keys:
            det_items.append(
                AuditItem(
                    key=k,
                    current_tr=v,
                    action="delete",
                    suggested_tr="",
                    reason=f"Yinelenen kesme işareti varyantı ({seen_norm_keys[low_nk]}).",
                    source="deterministic",
                )
            )
            continue
        seen_norm_keys[low_nk] = k

        cand: Dict[str, Any] = {
            "id": len(for_ai),
            "key": k,
            "current_tr": v,
        }
        if base_hit is not None:
            cand["base_override_tr"] = base_hit[1]
        related = _find_related_base_terms(k, v, base_items)
        if related:
            cand["related_base"] = related
        for_ai.append(cand)

    return det_items, for_ai


async def _call_gemini_audit_batch(
    client: GeminiClient,
    api_mgr,
    batch: List[Dict[str, Any]],
    cancel_event: Optional[threading.Event],
) -> List[Dict[str, Any]]:
    user_prompt = json.dumps(batch, ensure_ascii=False)
    payload = {
        "system_instruction": {"parts": [{"text": _AUDIT_SYSTEM_PROMPT}]},
        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
        "generationConfig": {
            "temperature": 0.1,
            "responseMimeType": "application/json",
        },
    }
    fallback_payload = {
        "contents": [{"role": "user", "parts": [{"text": f"{_AUDIT_SYSTEM_PROMPT}\n\n{user_prompt}"}]}],
        "generationConfig": {"temperature": 0.1},
    }

    max_attempts = max(3, len(getattr(api_mgr, "model_configs", []) or []) * 2)
    last_exc: Optional[Exception] = None
    failed_models: Set[str] = set()
    for attempt in range(max_attempts):
        if cancel_event and cancel_event.is_set():
            raise TranslationCancelledError()
        key_cfg = None
        if hasattr(api_mgr, "get_next_async"):
            try:
                key_cfg = await api_mgr.get_next_async(
                    is_fallback=(attempt > 0),
                    cancel_event=cancel_event,
                    exclude_models=failed_models or None,
                )
            except TypeError:
                key_cfg = await api_mgr.get_next_async(
                    is_fallback=(attempt > 0),
                    cancel_event=cancel_event,
                )
        elif hasattr(api_mgr, "get_next"):
            try:
                key_cfg = api_mgr.get_next(
                    is_fallback=(attempt > 0),
                    exclude_models=failed_models or None,
                )
            except TypeError:
                key_cfg = api_mgr.get_next(is_fallback=(attempt > 0))
        else:
            configs = getattr(api_mgr, "model_configs", []) or []
            key_cfg = configs[0] if configs else None
        if not key_cfg:
            break
        try:
            raw = await client.generate(
                key_cfg,
                payload,
                cancel_event=cancel_event,
                timeout=90.0,
                fallback_payload=fallback_payload,
            )
            return _parse_audit_response(extract_text(raw), strict=True)
        except (TranslationCancelledError, APIBudgetError, AllKeysExhaustedError):
            raise
        except (
            RateLimitError,
            APIHTTPError,
            APITransportError,
            EmptyResponseError,
            APIPairUnavailableError,
            ValueError,
        ) as exc:
            last_exc = exc
            model_name = getattr(key_cfg, "model_name", "")
            if model_name and isinstance(exc, (EmptyResponseError, ValueError, APIHTTPError, APITransportError)):
                failed_models.add(model_name)
            if attempt + 1 < max_attempts and hasattr(client, "pause_before_retry"):
                await client.pause_before_retry(attempt, cancel_event=cancel_event)
        except Exception as exc:
            last_exc = exc
            break
    if last_exc is not None:
        raise last_exc
    raise RuntimeError("Kullanılabilir Gemini API anahtarı bulunamadı.")


async def audit_user_glossary(
    glossary: Glossary,
    *,
    api_mgr=None,
    rate_limiter=None,
    post=None,
    cancel_event: Optional[threading.Event] = None,
    log=None,
) -> GlossaryAuditReport:
    """Run 2-layer hybrid audit (deterministic rules + critical Gemini editor) over user custom terms."""
    active_log = log or get_logger()
    glossary._refresh_user_terms()
    user_terms = dict(glossary.user_custom_terms)
    total_checked = len(user_terms)

    if total_checked == 0:
        return GlossaryAuditReport(
            total_checked=0,
            clean_count=0,
            ai_used=False,
            ai_note="",
            items=[],
        )

    det_items, for_ai = _run_deterministic_audit(glossary, user_terms)
    ai_items: List[AuditItem] = []
    ai_used = False
    ai_note = ""

    ai_checked_count = 0
    if for_ai:
        has_slots = bool(api_mgr and getattr(api_mgr, "model_configs", None))
        if not has_slots or rate_limiter is None:
            ai_note = "API anahtarı bulunamadığı için yalnızca kural denetimi yapıldı."
        else:
            client = GeminiClient(api_mgr, rate_limiter, post=post)
            try:
                for start in range(0, len(for_ai), _AUDIT_BATCH_SIZE):
                    if cancel_event and cancel_event.is_set():
                        raise TranslationCancelledError()
                    batch = for_ai[start : start + _AUDIT_BATCH_SIZE]
                    # Her batch kendi yerel 0..N-1 kimlikleriyle gönderilir; çapraz-batch ID karışması imkânsızdır.
                    local_batch = [dict(c, id=idx) for idx, c in enumerate(batch)]
                    batch_by_id = {idx: c for idx, c in enumerate(batch)}
                    verdicts = await _call_gemini_audit_batch(client, api_mgr, local_batch, cancel_event)
                    ai_used = True
                    ai_checked_count += len(batch)
                    seen_batch_ids = set()
                    for entry in verdicts:
                        try:
                            item_id = int(entry.get("id"))
                        except (TypeError, ValueError):
                            continue
                        if item_id in seen_batch_ids:
                            continue
                        orig = batch_by_id.get(item_id)
                        if orig is None:
                            continue
                        seen_batch_ids.add(item_id)
                        verdict = str(entry.get("verdict") or "ok").strip().lower()
                        reason = str(entry.get("reason") or "").strip()
                        key = str(orig["key"])
                        cur_tr = str(orig["current_tr"])
                        norm_k = _normalize_apostrophe(key)

                        if verdict == "delete":
                            ai_items.append(
                                AuditItem(
                                    key=key,
                                    current_tr=cur_tr,
                                    action="delete",
                                    suggested_tr="",
                                    reason=reason or "Yapay zeka denetiminde özel sözlüğe uygun bulunmadı.",
                                    source="ai",
                                )
                            )
                        elif verdict == "fix":
                            suggested = str(entry.get("suggested_tr") or "").strip()
                            if (
                                not suggested
                                or suggested == cur_tr
                                or not is_valid_glossary_term(norm_k, suggested, strict_auto=False)
                            ):
                                continue
                            ai_items.append(
                                AuditItem(
                                    key=key,
                                    current_tr=cur_tr,
                                    action="fix",
                                    suggested_tr=suggested,
                                    reason=reason or "Daha doğru/tutarlı Türkçe karşılık önerildi.",
                                    source="ai",
                                )
                            )
            except TranslationCancelledError:
                raise
            except Exception as exc:
                active_log.warning(f"Yapay zeka sözlük denetimi kısmen veya tamamen atlandı: {exc}")
                ai_note = f"Yapay zeka denetimi tamamlanamadı ({exc}); kural bulguları gösteriliyor."

    # Deduplicate by key (deterministic first, then AI)
    merged: List[AuditItem] = []
    seen_keys = set()
    for it in det_items + ai_items:
        if it.key not in seen_keys:
            seen_keys.add(it.key)
            merged.append(it)

    if ai_used:
        ai_flagged = sum(1 for it in merged if it.source == "ai")
        clean_count = max(0, ai_checked_count - ai_flagged)
    else:
        clean_count = max(0, total_checked - len(merged))
    return GlossaryAuditReport(
        total_checked=total_checked,
        clean_count=clean_count,
        ai_used=ai_used,
        ai_note=ai_note,
        items=merged,
    )


def apply_audit_actions(glossary: Glossary, actions: Sequence[Dict[str, Any]]) -> Dict[str, int]:
    """Atomically apply user-approved delete/fix audit decisions to user_glossary.json."""
    if not actions:
        return {"deleted": 0, "updated": 0, "skipped": 0}

    with glossary._user_lock():
        staged = glossary._read_user_terms()
        deleted = 0
        updated = 0
        skipped = 0

        for item in actions:
            if not isinstance(item, dict):
                skipped += 1
                continue
            key = str(item.get("key") or "").strip()
            action = str(item.get("action") or "").strip().lower()
            if not key or key not in staged:
                skipped += 1
                continue

            # TOCTOU koruması: denetimden sonra kullanıcı bu terimi elle değiştirdiyse dokunma
            expected_tr = item.get("current_tr")
            if expected_tr is not None and str(expected_tr).strip() and staged[key] != str(expected_tr).strip():
                skipped += 1
                continue

            if action == "delete":
                del staged[key]
                deleted += 1
            elif action == "fix":
                suggested = str(item.get("suggested_tr") or "").strip()
                norm_k = _normalize_apostrophe(key)
                if (
                    not suggested
                    or suggested == staged[key]
                    or not is_valid_glossary_term(norm_k, suggested, strict_auto=False)
                ):
                    skipped += 1
                    continue
                if norm_k != key:
                    if norm_k in staged:
                        skipped += 1
                        continue
                    del staged[key]
                    staged[norm_k] = suggested
                else:
                    staged[key] = suggested
                updated += 1
            else:
                skipped += 1

        if deleted > 0 or updated > 0:
            if not glossary._save_user_glossary(staged):
                raise OSError("Özel sözlük değişiklikleri diske kaydedilemedi.")
            glossary._publish_user_terms(staged)

        return {"deleted": deleted, "updated": updated, "skipped": skipped}
