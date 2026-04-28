"""
Compatibilidad con jobs RQ antiguos que referencian ``process_webhook_task``.

La tarea activa vive en ``services.handler.procesar_tarea_mensaje``.
"""
from __future__ import annotations

import logging
from typing import Any, Dict

logger = logging.getLogger("bot.equino.tasks")


def process_webhook_task(data: Dict[str, Any]) -> None:
    """Delega en ``procesar_tarea_mensaje`` (contexto Flask + sesión)."""
    from services.handler import procesar_tarea_mensaje  # noqa: PLC0415

    procesar_tarea_mensaje(data)


def procesar_veredicto_pesado(
    categoria_id: int,
    veredicto_csv: str,
    admin_phone: str,
) -> None:
    """Job RQ de baja prioridad para calificación masiva de predicciones."""
    from app import get_app  # noqa: PLC0415
    from logic.admin import procesar_calificacion_categoria  # noqa: PLC0415
    from models import CategoriaPrediccion  # noqa: PLC0415
    from services.whatsapp import enviar_mensaje  # noqa: PLC0415
    from utils.db_session import session_scope  # noqa: PLC0415
    from utils.exceptions import DomainError  # noqa: PLC0415

    app = get_app()
    with app.app_context():
        categoria_nombre = f"ID {categoria_id}"
        try:
            with session_scope() as session:
                categoria = session.get(CategoriaPrediccion, categoria_id)
                if categoria is not None:
                    categoria_nombre = categoria.nombre_categoria

                resultado = procesar_calificacion_categoria(
                    session,
                    categoria_id,
                    veredicto_csv,
                )

            resumen = (
                "\n".join(resultado["detalle"])
                if resultado["detalle"]
                else "  _(sin coincidencias)_"
            )
            if resultado.get("job_duplicado"):
                enviar_mensaje(
                    admin_phone,
                    f"ℹ️ Veredicto *'{categoria_nombre}'*: ya estaba *PROCESADA* "
                    f"(trabajo duplicado en cola omitido).\n\n"
                    f"📊 Predicciones en BD: *{resultado['total_predicciones']}* · "
                    f"👥 Con puntos: *{resultado['usuarios_premiados']}*",
                )
                logger.info(
                    "event=veredicto_pesado.duplicate_skipped categoria_id=%s",
                    categoria_id,
                    extra={
                        "event": "veredicto_pesado.duplicate_skipped",
                        "categoria_id": categoria_id,
                        "total_predicciones": resultado["total_predicciones"],
                    },
                )
            else:
                enviar_mensaje(
                    admin_phone,
                    f"🏆 Veredicto ejecutado: *'{categoria_nombre}'*\n\n"
                    f"{resumen}\n\n"
                    f"📊 Predicciones evaluadas: *{resultado['total_predicciones']}*\n"
                    f"👥 Usuarios premiados: *{resultado['usuarios_premiados']}*\n"
                    f"⭐ Aciertos totales:    *{resultado['aciertos_totales']}*\n"
                    "Competencia marcada como PROCESADA. ✅",
                )
                logger.info(
                    "event=veredicto_pesado.completed categoria_id=%s",
                    categoria_id,
                    extra={
                        "event": "veredicto_pesado.completed",
                        "categoria_id": categoria_id,
                        "total_predicciones": resultado["total_predicciones"],
                    },
                )

        except DomainError as exc:
            _reset_categoria_en_proceso(categoria_id)
            logger.info(
                "event=veredicto_pesado.domain_error categoria_id=%s error=%s",
                categoria_id,
                exc,
                extra={
                    "event": "veredicto_pesado.domain_error",
                    "categoria_id": categoria_id,
                    "error": str(exc),
                },
            )
            enviar_mensaje(admin_phone, str(exc))
        except Exception:
            _reset_categoria_en_proceso(categoria_id)
            logger.exception(
                "event=veredicto_pesado.failed categoria_id=%s",
                categoria_id,
                extra={"event": "veredicto_pesado.failed", "categoria_id": categoria_id},
            )
            enviar_mensaje(
                admin_phone,
                "⚠️ Ocurrió un error procesando el veredicto. "
                "La categoría volvió a CERRADA para reintentar.",
            )


def _reset_categoria_en_proceso(categoria_id: int) -> None:
    from app import get_app  # noqa: PLC0415
    from models import CategoriaPrediccion  # noqa: PLC0415
    from utils.db_session import session_scope  # noqa: PLC0415

    app = get_app()
    with app.app_context():
        with session_scope() as session:
            categoria = session.get(CategoriaPrediccion, categoria_id)
            if categoria is not None and categoria.estado == "EN_PROCESO":
                categoria.estado = "CERRADA"
                categoria.activa = False
