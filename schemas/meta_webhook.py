"""
Validación del payload POST /webhook de Meta (WhatsApp Cloud API).

· **Producción / Docker:** Pydantic valida la forma mínima raíz (`object`, `entry`).
· **Windows / Python 3.14 sin wheel:** degradación automática al validador manual
  (mismo contrato, sin dependencia binaria obligatoria).

Errores → ``WebhookPayloadError`` (la ruta HTTP mapea a 400).
"""
from __future__ import annotations

from typing import Any

# --- Pydantic opcional (Docker/Linux con wheels; dev Windows puede omitirlo) --------
try:
    from pydantic import BaseModel, ConfigDict, ValidationError

    _PYDANTIC_AVAILABLE = True
except ImportError:  # pragma: no cover - exercised cuando pydantic no está instalado
    BaseModel = None  # type: ignore[misc, assignment]
    ConfigDict = dict  # type: ignore[misc, assignment]
    ValidationError = Exception  # type: ignore[misc, assignment]
    _PYDANTIC_AVAILABLE = False


class WebhookPayloadError(ValueError):
    """Payload que no cumple la forma mínima esperada por Meta."""


def _parse_payload_manual(raw: Any) -> dict[str, Any]:
    """Validador sin dependencias (tipos en tiempo de ejecución)."""
    if raw is None or not isinstance(raw, dict):
        raise WebhookPayloadError("payload must be a JSON object")
    if "object" not in raw:
        raise WebhookPayloadError("missing required field 'object'")
    if not isinstance(raw["object"], str):
        raise WebhookPayloadError("field 'object' must be a string")
    entry = raw.get("entry")
    if entry is not None and not isinstance(entry, list):
        raise WebhookPayloadError("field 'entry' must be a list when present")
    return raw


def _format_pydantic_errors(exc: Any) -> str:
    errors = getattr(exc, "errors", lambda: [])()
    if not errors:
        return str(exc)
    first = errors[0]
    loc = ".".join(str(x) for x in first.get("loc", ()))
    msg = first.get("msg", "validation error")
    return f"{loc}: {msg}" if loc else msg


MetaWebhookPayload: type | None = None
if _PYDANTIC_AVAILABLE and BaseModel is not None:

    class MetaWebhookPayload(BaseModel):
        """Raíz mínima del webhook; el resto de campos Meta se conservan."""

        model_config = ConfigDict(extra="allow")

        object: str
        entry: list[Any] | None = None


def parse_webhook_payload(raw: Any) -> dict[str, Any]:
    """
    Valida estructura mínima y tipos; devuelve el dict usable por el webhook.

    Raises:
        WebhookPayloadError: si la raíz no es usable.
    """
    if _PYDANTIC_AVAILABLE and MetaWebhookPayload is not None:
        if raw is None or not isinstance(raw, dict):
            raise WebhookPayloadError("payload must be a JSON object")
        try:
            m = MetaWebhookPayload.model_validate(raw)
            out: dict[str, Any] = m.model_dump(mode="python")
            return out
        except ValidationError as exc:
            raise WebhookPayloadError(_format_pydantic_errors(exc)) from exc

    return _parse_payload_manual(raw)


def payload_has_inbound_message(data: dict[str, Any]) -> bool:
    """True si hay al menos un cambio ``field=messages`` con ``messages`` no vacío."""
    if data.get("object") != "whatsapp_business_account":
        return False
    entry = data.get("entry") or []
    if not isinstance(entry, list):
        return False
    for ent in entry:
        if not isinstance(ent, dict):
            continue
        for ch in ent.get("changes") or []:
            if not isinstance(ch, dict):
                continue
            if ch.get("field") != "messages":
                continue
            val = ch.get("value")
            if not isinstance(val, dict):
                continue
            msgs = val.get("messages")
            if isinstance(msgs, list) and len(msgs) > 0:
                first = msgs[0]
                if isinstance(first, dict) and first.get("from"):
                    return True
    return False


def pydantic_validation_active() -> bool:
    """Útil para tests / diagnóstico: True si se usa la rama Pydantic."""
    return bool(_PYDANTIC_AVAILABLE)
