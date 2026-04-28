"""Modelos Pydantic para payloads de WhatsApp Cloud API (Meta webhook)."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError


class WhatsAppPayloadError(ValueError):
    """Payload de Meta inválido para la estructura esperada del webhook."""


class _MetaModel(BaseModel):
    """Base común: Meta agrega campos con frecuencia, por eso se conservan extras."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)


class WhatsAppText(_MetaModel):
    body: str = ""


class WhatsAppReply(_MetaModel):
    id: str = ""
    title: str = ""
    description: str | None = None


class WhatsAppInteractive(_MetaModel):
    type: Literal["button_reply", "list"] | str
    button_reply: WhatsAppReply | None = None
    list_reply: WhatsAppReply | None = None

    def selected_reply(self) -> WhatsAppReply | None:
        if self.type == "list":
            return self.list_reply
        if self.type == "button_reply":
            return self.button_reply
        return self.list_reply or self.button_reply


class WhatsAppMessage(_MetaModel):
    id: str | None = None
    from_: str = Field(default="", alias="from")
    timestamp: str | None = None
    type: str
    text: WhatsAppText | None = None
    interactive: WhatsAppInteractive | None = None

    @property
    def sender(self) -> str:
        return self.from_ or ""


class WhatsAppMetadata(_MetaModel):
    display_phone_number: str | None = None
    phone_number_id: str | None = None


class WhatsAppContactProfile(_MetaModel):
    name: str | None = None


class WhatsAppContact(_MetaModel):
    profile: WhatsAppContactProfile | None = None
    wa_id: str | None = None


class WhatsAppValue(_MetaModel):
    messaging_product: str | None = None
    metadata: WhatsAppMetadata | None = None
    contacts: list[WhatsAppContact] = Field(default_factory=list)
    messages: list[WhatsAppMessage] = Field(default_factory=list)
    statuses: list[dict[str, Any]] = Field(default_factory=list)


class WhatsAppChange(_MetaModel):
    field: str | None = None
    value: WhatsAppValue


class WhatsAppEntry(_MetaModel):
    id: str | None = None
    changes: list[WhatsAppChange] = Field(default_factory=list)


class WhatsAppWebhookPayload(_MetaModel):
    object: str
    entry: list[WhatsAppEntry] = Field(default_factory=list)

    def first_inbound_message(self) -> WhatsAppMessage | None:
        for entry in self.entry:
            for change in entry.changes:
                if change.field not in (None, "messages"):
                    continue
                if change.value.messages:
                    return change.value.messages[0]
        return None


def parse_whatsapp_webhook(raw: Any) -> WhatsAppWebhookPayload:
    """Valida y materializa el payload completo de Meta."""
    if raw is None or not isinstance(raw, dict):
        raise WhatsAppPayloadError("payload must be a JSON object")
    try:
        return WhatsAppWebhookPayload.model_validate(raw)
    except ValidationError as exc:
        errors = exc.errors()
        if errors:
            first = errors[0]
            loc = ".".join(str(x) for x in first.get("loc", ()))
            msg = first.get("msg", "validation error")
            detail = f"{loc}: {msg}" if loc else msg
        else:
            detail = str(exc)
        raise WhatsAppPayloadError(detail) from exc
