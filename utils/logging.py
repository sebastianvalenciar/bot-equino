from __future__ import annotations

import json
import logging
import sys
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

_log_context: ContextVar[dict[str, str]] = ContextVar(
    "log_context",
    default={"wa_id": "", "job_id": "", "user_state": ""},
)

_BASE_RECORD_ATTRS = set(
    logging.LogRecord(
        name="",
        level=0,
        pathname="",
        lineno=0,
        msg="",
        args=(),
        exc_info=None,
    ).__dict__
)


class JsonFormatter(logging.Formatter):
    """Formatea logs como JSON e inyecta contexto de WhatsApp/RQ."""

    def format(self, record: logging.LogRecord) -> str:
        context = _log_context.get()
        user_state = getattr(record, "user_state", "") or getattr(record, "paso_actual", "")
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "wa_id": getattr(record, "wa_id", "") or context.get("wa_id", ""),
            "job_id": getattr(record, "job_id", "") or context.get("job_id", ""),
            "user_state": user_state or context.get("user_state", ""),
        }

        event = getattr(record, "event", None) or _event_from_message(payload["message"])
        if event:
            payload["event"] = event

        for key, value in record.__dict__.items():
            if key in _BASE_RECORD_ATTRS or key in payload:
                continue
            if key in {"args", "asctime", "exc_info", "exc_text", "message"}:
                continue
            payload[key] = value

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)

        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_json_logging(level: int = logging.INFO) -> None:
    """Configura el root logger para salida JSON a stdout."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)


def _event_from_message(message: str) -> str:
    prefix = "event="
    if prefix not in message:
        return ""
    event_part = message.split(prefix, 1)[1]
    return event_part.split(maxsplit=1)[0]


def set_log_context(
    *,
    wa_id: str | None = None,
    job_id: str | None = None,
    user_state: str | None = None,
) -> None:
    current = dict(_log_context.get())
    if wa_id is not None:
        current["wa_id"] = wa_id
    if job_id is not None:
        current["job_id"] = job_id
    if user_state is not None:
        current["user_state"] = user_state
    _log_context.set(current)


def clear_log_context() -> None:
    _log_context.set({"wa_id": "", "job_id": "", "user_state": ""})
