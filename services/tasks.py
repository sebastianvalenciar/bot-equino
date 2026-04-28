"""
Compatibilidad con jobs RQ antiguos que referencian ``process_webhook_task``.

La tarea activa vive en ``services.handler.procesar_tarea_mensaje``.
"""
from __future__ import annotations

from typing import Any, Dict


def process_webhook_task(data: Dict[str, Any]) -> None:
    """Delega en ``procesar_tarea_mensaje`` (contexto Flask + sesión)."""
    from services.handler import procesar_tarea_mensaje  # noqa: PLC0415

    procesar_tarea_mensaje(data)
