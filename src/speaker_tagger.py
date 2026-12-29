"""Studio-style speaker attribution using strictly smart (non-lite) Gemini models."""

from __future__ import annotations

from copy import deepcopy
import json
import math
from pathlib import Path
import re
from threading import Event
from typing import Any, Callable, Dict, List, Optional

from .api_manager import APIKeyManager, APIKeySlot
from .checkpoint import CheckpointManager, TranslationState
from .config import DEFAULT_GEMINI_MODELS
from .exceptions import (
    AllKeysExhaustedError,
    APIBudgetError,
    APIHTTPError,
    APIPairUnavailableError,
    APITransportError,
    EmptyResponseError,
    RateLimitError,
    TranslationCancelledError,
    TranslationError,
)
from .gemini_client import GeminiClient, extract_text, retry_delay
from .logger import get_logger
from .model_discovery import ModelDiscoveryManager, select_smart_models
from .rate_limiter import interruptible_sleep
from .translator import is_separator_paragraph

logger = get_logger()

SPEAKER_SYSTEM_PROMPT = (
    "Sen Re:Zero Web Novel editör asistanısın. Görevin, verilen bölüm bağlamına bakarak "
    "yalnızca [DİYALOG idx=...] olarak işaretlenmiş paragraflarda kimin konuştuğunu belirlemektir.\n"
    "KESİN KURALLAR:\n"
    "1. KISA İSİM KURALI: Karakterleri her zaman yalnızca kısa/ilk adlarıyla yaz; soyadı EKLEME! "
    "(Örnek: 'Crusch Karsten' yerine 'Crusch', 'Subaru Natsuki' yerine 'Subaru', 'Russell Fellow' yerine 'Russell', "
    "'Beatrice', 'Emilia', 'Roswaal', 'Otto', 'Garfiel'). Yalnızca unvan veya kod adıyla anılan karakterlerde kısa unvanı/kod adını yaz "
    "('Vikont Moro', 'Beyaz Koç', 'Kara Köpek', 'Tüccar').\n"
    "2. Bir karakterin gerçek adı, lakabı veya kod adı metinde söylendiği ANDAN İTİBAREN (o satır dahil!) "
    "artık ASLA '???' yazma; doğrudan o kısa adı/kod adını yaz!\n"
    "3. '???' YALNIZCA konuşmacının ne gerçek adı ne de kod adı/lakabı o ana kadar metinde hiç geçmediyse kullanılır.\n"
    "4. SPOILER KURALI: Karakterin adı o sahnede metin içinde açıkça geçmediyse veya anlatıcı ondan 'canavar/yabancı/gizemli ses' diye bahsediyorsa, "
    "dışarıdan Re:Zero bilginle tahmin yürütüp adını YAZMA; sürprizi korumak için mutlaka '???' yaz.\n"
    "5. Diyalog satırlarında verilen orijinal Japonca (JP) metindeki konuşma biçimine (ör. resmî hitap, kedi ağzı, karakter zamirleri) dikkat et.\n"
    "6. Yalnızca geçerli bir JSON dizisi döndür: "
    '[{"idx": 12, "speaker": "Subaru", "confidence": 0.92, "reason": "kısa Türkçe gerekçe"}]'
)

_WCT_SPEAKER_LINE_RE = re.compile(r"^[^:\n]{1,60}:\s*[\"'“「『]")


def _is_full_quoted_dialogue(text: str, open_ch: str, close_ch: str) -> bool:
    if not text.startswith(open_ch):
        return False
    depth = 0
    for idx, ch in enumerate(text):
        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                rest = text[idx + 1:].strip()
                if not rest:
                    return True
                if rest[0] in {"/", "／"}:
                    after_slash = rest[1:].strip()
                    return after_slash.startswith(("「", "『", "“", '"'))
                return False
    return depth > 0


def is_dialogue_paragraph(orig_text: str, tr_text: str = "") -> bool:
    """Return True if a paragraph represents spoken dialogue (JP, WCT EN, or TR quotes)."""
    orig = (orig_text or "").strip()
    tr = (tr_text or "").strip()
    if not orig and not tr:
        return False
    if orig and is_separator_paragraph(orig):
        return False
    if orig:
        if orig.startswith("「"):
            return _is_full_quoted_dialogue(orig, "「", "」")
        if orig.startswith("『"):
            return _is_full_quoted_dialogue(orig, "『", "』")
        if orig.startswith("“"):
            return _is_full_quoted_dialogue(orig, "“", "”")
        if orig.startswith('"'):
            end_idx = orig.find('"', 1)
            return end_idx == -1 or end_idx == len(orig) - 1
        if _WCT_SPEAKER_LINE_RE.match(orig):
            return True
    if tr:
        if tr.startswith("“"):
            return _is_full_quoted_dialogue(tr, "“", "”")
        if tr.startswith('"'):
            end_idx = tr.find('"', 1)
            return end_idx == -1 or end_idx == len(tr) - 1
    return False


def _normalize_speaker_items(items: List[Any]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        raw_idx = item.get("idx") if "idx" in item else item.get("block_id")
        if isinstance(raw_idx, bool) or raw_idx is None:
            continue
        try:
            idx = int(raw_idx)
        except (TypeError, ValueError):
            continue
        speaker = str(item.get("speaker") or "").strip().rstrip(": ")
        if not speaker:
            continue
        try:
            confidence = float(item.get("confidence", 0.5))
            if not math.isfinite(confidence):
                confidence = 0.5
        except (TypeError, ValueError):
            confidence = 0.5
        confidence = max(0.0, min(1.0, confidence))
        reason = str(item.get("reason") or "").strip()[:240]
        out.append({
            "idx": idx,
            "speaker": speaker[:80],
            "confidence": round(confidence, 2),
            "reason": reason,
        })
    return out


def parse_speaker_suggestions(raw_text: str) -> List[Dict[str, Any]]:
    """Parse JSON list from Gemini output, recovering valid objects even if truncated."""
    text = (raw_text or "").strip()
    if not text:
        return []
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*```$", "", text)
    try:
        data = json.loads(text)
        if isinstance(data, list):
            return _normalize_speaker_items(data)
    except Exception:
        pass

    recovered: List[Dict[str, Any]] = []
    for m in re.finditer(r"\{[^{}]+\}", text):
        try:
            obj = json.loads(m.group(0))
            if isinstance(obj, dict):
                recovered.append(obj)
        except Exception:
            continue
    return _normalize_speaker_items(recovered)


def build_smart_speaker_api_manager(
    config: Any,
    data_dir: Path,
    *,
    log=None,
) -> tuple[APIKeyManager, List[str]]:
    """Build an APIKeyManager restricted STRICTLY to non-lite smart models with key rotation."""
    from .model_discovery import build_smart_api_manager

    return build_smart_api_manager(
        config,
        Path(data_dir),
        log=log or logger,
        purpose="Konuşmacı tespiti",
    )


async def tag_chapter_speakers(
    state: TranslationState,
    *,
    config: Any,
    checkpoint_manager: CheckpointManager,
    rate_limiter: Any,
    data_dir: Path,
    post: Optional[Callable] = None,
    cancel_event: Optional[Event] = None,
    log=None,
    window_size: int = 80,
    force: bool = False,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    thinking_level: str = "low",
) -> Dict[str, Any]:
    """Identify speakers for dialogue paragraphs using strictly smart (non-lite) Gemini models."""
    active_log = log or logger
    api_mgr, smart_models = build_smart_speaker_api_manager(config, data_dir, log=active_log)
    client = GeminiClient(api_mgr, rate_limiter, post=post)

    originals = list(state.original_paragraphs or [])
    translated = list(state.translated_paragraphs or [])
    total = min(len(originals), len(translated)) if originals else len(translated)
    if total == 0:
        return {"tagged_count": 0, "dialogue_count": 0, "model_used": "", "smart_models": smart_models}

    if not isinstance(state.paragraph_speakers, dict):
        state.paragraph_speakers = {}
    else:
        state.paragraph_speakers = deepcopy(state.paragraph_speakers)

    dialogue_indices = [
        idx for idx in range(total)
        if translated[idx].strip()
        and translated[idx].strip() != "[MERGED]"
        and is_dialogue_paragraph(originals[idx] if idx < len(originals) else "", translated[idx])
    ]
    if not dialogue_indices:
        return {"tagged_count": 0, "dialogue_count": 0, "model_used": "", "smart_models": smart_models}

    known_speakers: List[str] = []
    resolved_by_idx: Dict[int, str] = {}
    for k, entry in state.paragraph_speakers.items():
        try:
            p_idx = int(k)
        except (TypeError, ValueError):
            continue
        if isinstance(entry, dict) and entry.get("status") == "approved":
            name = str(entry.get("speaker") or "").strip()
            if name:
                resolved_by_idx[p_idx] = name
                if name != "???" and name not in known_speakers:
                    known_speakers.append(name)

    win = max(20, int(window_size or 70))
    tagged_count = 0
    last_model = ""
    total_windows = (total + win - 1) // win

    for w_idx, start in enumerate(range(0, total, win), start=1):
        if cancel_event and cancel_event.is_set():
            raise TranslationCancelledError("Konuşmacı tespiti iptal edildi.")
        end = min(total, start + win)
        target_ids = {
            idx for idx in dialogue_indices
            if start <= idx < end
            and (
                force
                or str(state.paragraph_speakers.get(str(idx), {}).get("status") or "")
                not in {"approved", "rejected"}
            )
        }
        if not target_ids:
            continue

        ctx_start = max(0, start - 8)
        lines: List[str] = []
        for idx in range(ctx_start, end):
            orig_p = originals[idx].strip() if idx < len(originals) else ""
            tr_p = translated[idx].strip()
            if not tr_p or tr_p == "[MERGED]":
                continue
            if orig_p and is_separator_paragraph(orig_p):
                lines.append("--- SAHNE GEÇİŞİ ---")
                continue
            if idx in target_ids:
                if orig_p and orig_p != tr_p:
                    lines.append(f"[DİYALOG idx={idx}] TR: {tr_p} | JP: {orig_p}")
                else:
                    lines.append(f"[DİYALOG idx={idx}] {tr_p}")
            elif idx in resolved_by_idx:
                lines.append(f"[KONUŞAN: {resolved_by_idx[idx]}] {tr_p}")
            else:
                lines.append(f"[ANLATIM] {tr_p}")

        if not lines:
            continue

        cast_note = ""
        if known_speakers:
            cast_note = (
                "BÖLÜMDE ŞİMDİYE KADAR TESPİT EDİLEN KARAKTERLER / KOD ADLARI "
                "(adı öğrenilen karakter için artık '???' kullanma): "
                + ", ".join(known_speakers[-20:])
                + "\n\n"
            )

        prompt = (
            cast_note
            + "Aşağıdaki Re:Zero bölüm kesitinde yalnızca [DİYALOG idx=...] satırları için konuşmacı önerisi üret:\n\n"
            + "\n".join(lines)
        )
        from .ai_providers import normalize_thinking_level
        gen_cfg: Dict[str, Any] = {
            "temperature": 0.1,
            "maxOutputTokens": 4096,
        }
        norm_thinking = normalize_thinking_level(thinking_level, default="low")
        if norm_thinking == "off":
            gen_cfg["thinkingConfig"] = {"thinkingLevel": "OFF", "thinkingBudget": 0}
        elif norm_thinking == "minimal":
            gen_cfg["thinkingConfig"] = {"thinkingLevel": "MINIMAL"}
        elif norm_thinking == "low":
            gen_cfg["thinkingConfig"] = {"thinkingLevel": "LOW"}
        elif norm_thinking == "high":
            gen_cfg["thinkingConfig"] = {"thinkingLevel": "HIGH"}

        payload = {
            "systemInstruction": {"parts": [{"text": SPEAKER_SYSTEM_PROMPT}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": gen_cfg,
        }
        fallback_payload = {
            "systemInstruction": {"parts": [{"text": SPEAKER_SYSTEM_PROMPT}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.1,
                "maxOutputTokens": 4096,
            },
        } if "thinkingConfig" in gen_cfg else {
            "contents": [{"role": "user", "parts": [{"text": f"{SPEAKER_SYSTEM_PROMPT}\n\n{prompt}"}]}],
            "generationConfig": {
                "temperature": 0.1,
                "maxOutputTokens": 4096,
            },
        }

        if progress_cb is not None:
            try:
                progress_cb(w_idx, total_windows, f"Pencere {w_idx}/{total_windows} taranıyor (zeki model)")
            except Exception:
                pass

        max_attempts = max(6, len(api_mgr.model_configs))
        failed_models: set[str] = set()
        last_error: Optional[Exception] = None
        suggestions: List[Dict[str, Any]] = []
        succeeded = False

        for attempt in range(max_attempts):
            if cancel_event and cancel_event.is_set():
                raise TranslationCancelledError("Konuşmacı tespiti iptal edildi.")
            key_cfg = await api_mgr.get_next_async(
                is_fallback=(attempt > 0),
                cancel_event=cancel_event,
                exclude_models=failed_models,
            )
            if key_cfg.model_name in failed_models:
                failed_models.clear()
            try:
                resp = await client.generate(
                    key_cfg,
                    payload,
                    cancel_event=cancel_event,
                    timeout=90.0,
                    fallback_payload=fallback_payload,
                )
                raw = extract_text(resp)
                suggestions = parse_speaker_suggestions(raw)
                last_model = key_cfg.model_name
                succeeded = True
                break
            except (TranslationCancelledError, AllKeysExhaustedError, APIBudgetError):
                raise
            except APIPairUnavailableError as exc:
                last_error = exc
                await interruptible_sleep(0.25, cancel_event)
            except RateLimitError as exc:
                last_error = exc
                wait_s = rate_limiter.report_rate_limit_error()
                await interruptible_sleep(min(wait_s, 1.5), cancel_event)
            except APIHTTPError as exc:
                last_error = exc
                active_log.warning("Konuşmacı tespiti HTTP hatası (%s): %s", key_cfg.model_name, exc)
                if 500 <= exc.status_code < 600:
                    await interruptible_sleep(1.0, cancel_event)
                else:
                    await interruptible_sleep(min(retry_delay(attempt), 2.0), cancel_event)
            except (EmptyResponseError, APITransportError, Exception) as exc:
                last_error = exc
                failed_models.add(key_cfg.model_name)
                active_log.warning("Konuşmacı tespiti denemesi başarısız (%s): %s", key_cfg.model_name, exc)
                await interruptible_sleep(min(retry_delay(attempt), 2.0), cancel_event)

        if not succeeded:
            raise TranslationError(
                "SPEAKER_TAGGING_FAILED",
                f"Zeki model ile konuşmacı tespiti tamamlanamadı: {last_error}",
            )

        for item in suggestions:
            p_idx = item["idx"]
            if p_idx not in target_ids:
                continue
            state.paragraph_speakers[str(p_idx)] = {
                "speaker": item["speaker"],
                "confidence": item["confidence"],
                "reason": item["reason"],
                "status": "suggested",
            }
            resolved_by_idx[p_idx] = item["speaker"]
            if item["speaker"] != "???" and item["speaker"] not in known_speakers:
                known_speakers.append(item["speaker"])
            tagged_count += 1

        checkpoint_manager.save(state)

    return {
        "tagged_count": tagged_count,
        "dialogue_count": len(dialogue_indices),
        "model_used": last_model,
        "smart_models": smart_models,
    }


async def tag_source_speakers(
    state: TranslationState,
    *,
    config: Any,
    checkpoint_manager: CheckpointManager,
    rate_limiter: Any,
    data_dir: Path,
    post: Optional[Callable] = None,
    cancel_event: Optional[Event] = None,
    log=None,
    window_size: int = 80,
    thinking_level: str = "low",
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
) -> Dict[str, Any]:
    """Pre-translation Layer-C speaker mapping directly on raw source paragraphs."""
    active_log = log or logger
    originals = list(state.original_paragraphs or [])
    total = len(originals)
    if total == 0:
        return {"tagged_count": 0, "dialogue_count": 0, "model_used": "", "smart_models": []}

    dialogue_indices = [
        idx for idx in range(total)
        if originals[idx].strip() and is_dialogue_paragraph(originals[idx], "")
    ]
    if not dialogue_indices:
        return {"tagged_count": 0, "dialogue_count": 0, "model_used": "", "smart_models": []}

    api_mgr, smart_models = build_smart_speaker_api_manager(config, data_dir, log=active_log)
    client = GeminiClient(api_mgr, rate_limiter, post=post)

    if not isinstance(state.paragraph_speakers, dict):
        state.paragraph_speakers = {}
    else:
        state.paragraph_speakers = deepcopy(state.paragraph_speakers)

    known_speakers: List[str] = []
    resolved_by_idx: Dict[int, str] = {}
    for k, entry in state.paragraph_speakers.items():
        try:
            p_idx = int(k)
        except (TypeError, ValueError):
            continue
        if isinstance(entry, dict) and entry.get("status") in {"approved", "suggested"}:
            name = str(entry.get("speaker") or "").strip()
            if name:
                resolved_by_idx[p_idx] = name
                if name != "???" and name not in known_speakers:
                    known_speakers.append(name)

    win = max(20, int(window_size or 80))
    tagged_count = 0
    last_model = ""
    total_windows = (total + win - 1) // win

    for w_idx, start in enumerate(range(0, total, win), start=1):
        if cancel_event and cancel_event.is_set():
            raise TranslationCancelledError("Çeviri öncesi konuşmacı tespiti iptal edildi.")
        end = min(total, start + win)
        target_ids = {
            idx for idx in dialogue_indices
            if start <= idx < end
            and str(state.paragraph_speakers.get(str(idx), {}).get("status") or "")
            not in {"approved", "rejected", "suggested"}
        }
        if not target_ids:
            continue

        ctx_start = max(0, start - 8)
        lines: List[str] = []
        for idx in range(ctx_start, end):
            orig_p = originals[idx].strip()
            if not orig_p:
                continue
            if is_separator_paragraph(orig_p):
                lines.append("--- SAHNE GEÇİŞİ ---")
                continue
            if idx in target_ids:
                lines.append(f"[DİYALOG idx={idx}] {orig_p}")
            elif idx in resolved_by_idx:
                lines.append(f"[KONUŞAN: {resolved_by_idx[idx]}] {orig_p}")
            else:
                lines.append(f"[ANLATIM] {orig_p}")

        if not lines:
            continue

        cast_note = ""
        if known_speakers:
            cast_note = (
                "BÖLÜMDE ŞİMDİYE KADAR TESPİT EDİLEN KARAKTERLER / KOD ADLARI "
                "(adı öğrenilen karakter için artık '???' kullanma): "
                + ", ".join(known_speakers[-20:])
                + "\n\n"
            )

        prompt = (
            cast_note
            + "Aşağıdaki orijinal Re:Zero bölüm kesitinde yalnızca [DİYALOG idx=...] satırları için "
            "konuşmacı önerisi üret (spoiler kuralına sıkı uy):\n\n"
            + "\n".join(lines)
        )
        from .ai_providers import normalize_thinking_level
        gen_cfg: Dict[str, Any] = {"temperature": 0.1, "maxOutputTokens": 4096}
        norm_thinking = normalize_thinking_level(thinking_level, default="low")
        if norm_thinking == "off":
            gen_cfg["thinkingConfig"] = {"thinkingLevel": "OFF", "thinkingBudget": 0}
        elif norm_thinking == "minimal":
            gen_cfg["thinkingConfig"] = {"thinkingLevel": "MINIMAL"}
        elif norm_thinking == "low":
            gen_cfg["thinkingConfig"] = {"thinkingLevel": "LOW"}
        elif norm_thinking == "high":
            gen_cfg["thinkingConfig"] = {"thinkingLevel": "HIGH"}

        payload = {
            "systemInstruction": {"parts": [{"text": SPEAKER_SYSTEM_PROMPT}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": gen_cfg,
        }
        fallback_payload = {
            "systemInstruction": {"parts": [{"text": SPEAKER_SYSTEM_PROMPT}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.1, "maxOutputTokens": 4096},
        } if "thinkingConfig" in gen_cfg else {
            "contents": [{"role": "user", "parts": [{"text": f"{SPEAKER_SYSTEM_PROMPT}\n\n{prompt}"}]}],
            "generationConfig": {"temperature": 0.1, "maxOutputTokens": 4096},
        }

        if progress_cb is not None:
            try:
                progress_cb(w_idx, total_windows, f"Ön konuşmacı taraması {w_idx}/{total_windows}")
            except Exception:
                pass

        max_attempts = max(4, len(api_mgr.model_configs))
        failed_models: set[str] = set()
        last_error: Optional[Exception] = None
        suggestions: List[Dict[str, Any]] = []
        succeeded = False
        for attempt in range(max_attempts):
            if cancel_event and cancel_event.is_set():
                raise TranslationCancelledError("Çeviri öncesi konuşmacı tespiti iptal edildi.")
            key_cfg = await api_mgr.get_next_async(
                is_fallback=(attempt > 0),
                cancel_event=cancel_event,
                exclude_models=failed_models,
                max_total_wait=20.0,
            )
            if key_cfg.model_name in failed_models:
                failed_models.clear()
            try:
                resp = await client.generate(
                    key_cfg,
                    payload,
                    cancel_event=cancel_event,
                    timeout=60.0,
                    fallback_payload=fallback_payload,
                )
                raw = extract_text(resp)
                suggestions = parse_speaker_suggestions(raw)
                last_model = key_cfg.model_name
                succeeded = True
                break
            except (TranslationCancelledError, AllKeysExhaustedError, APIBudgetError):
                raise
            except APIPairUnavailableError as exc:
                last_error = exc
                await interruptible_sleep(0.25, cancel_event)
            except RateLimitError as exc:
                last_error = exc
                wait_s = rate_limiter.report_rate_limit_error()
                await interruptible_sleep(min(wait_s, 1.5), cancel_event)
            except Exception as exc:
                last_error = exc
                failed_models.add(key_cfg.model_name)
                active_log.warning("Ön konuşmacı tespiti denemesi başarısız (%s): %s", key_cfg.model_name, exc)
                await interruptible_sleep(min(retry_delay(attempt), 1.5), cancel_event)

        if not succeeded:
            raise TranslationError(
                "PRE_SPEAKER_TAGGING_FAILED",
                f"Çeviri öncesi konuşmacı kılavuzu oluşturulamadı: {last_error}",
            )

        for item in suggestions:
            p_idx = item["idx"]
            if p_idx not in target_ids:
                continue
            state.paragraph_speakers[str(p_idx)] = {
                "speaker": item["speaker"],
                "confidence": item["confidence"],
                "reason": item["reason"],
                "status": "suggested",
            }
            resolved_by_idx[p_idx] = item["speaker"]
            if item["speaker"] != "???" and item["speaker"] not in known_speakers:
                known_speakers.append(item["speaker"])
            tagged_count += 1

        checkpoint_manager.save(state)

    return {
        "tagged_count": tagged_count,
        "dialogue_count": len(dialogue_indices),
        "model_used": last_model,
        "smart_models": smart_models,
    }
