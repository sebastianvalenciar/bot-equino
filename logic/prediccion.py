from __future__ import annotations

from datetime import datetime

from models import (
    CaballoPrediccion,
    CategoriaPrediccion,
    PrediccionUsuario,
    Usuario,
    db,
)
from services.whatsapp import (
    enviar_botones,
    enviar_lista,
    enviar_menu_principal,
    enviar_mensaje,
)

# Umbral: si la categoría tiene más de estos caballos se usa lista interactiva.
_MAX_BOTONES = 3


def handle_pred_flow(
    msg_from: str,
    msg_input: str,
    msg_id: str,
    user: Usuario,
) -> bool:
    """
    Estado único: pred_seleccionando.

    Flujo por mensaje:
      1. Verifica que la categoría activa sigue abierta.
      2. Parsea msg_id como ID de caballo (viene del botón o de la lista).
      3. Valida que el caballo pertenezca a la categoría activa.
      4. Guarda/actualiza PrediccionUsuario y hace commit.
      5. Confirma la selección, devuelve al menú principal.
    """
    try:
        if user.paso_actual != "pred_seleccionando":
            return False

        categoria: CategoriaPrediccion | None = (
            CategoriaPrediccion.query.filter_by(activa=True).first()
        )

        if categoria is None:
            user.paso_actual = "menu_principal"
            db.session.commit()
            enviar_mensaje(
                msg_from,
                "🔒 La categoría ya no está activa. Vuelve a intentarlo más tarde.",
            )
            enviar_menu_principal(msg_from)
            return True

        # --- Validar selección ---
        try:
            caballo_id = int(msg_id)
        except (ValueError, TypeError):
            _reenviar_caballos(msg_from, categoria)
            enviar_mensaje(
                msg_from,
                "⚠️ Selección no reconocida. Por favor elige un caballo de la lista.",
            )
            return True

        caballo: CaballoPrediccion | None = CaballoPrediccion.query.get(caballo_id)

        if caballo is None or caballo.categoria_id != categoria.id:
            _reenviar_caballos(msg_from, categoria)
            enviar_mensaje(
                msg_from,
                "⚠️ Ese caballo no participa en la categoría activa. Elige uno de la lista.",
            )
            return True

        # --- Guardar o actualizar predicción ---
        prediccion: PrediccionUsuario | None = PrediccionUsuario.query.filter_by(
            usuario_id=user.id,
            categoria_id=categoria.id,
        ).first()

        if prediccion:
            prediccion.caballo_id = caballo_id
            prediccion.fecha_registro = datetime.utcnow()
        else:
            prediccion = PrediccionUsuario(
                usuario_id=user.id,
                categoria_id=categoria.id,
                caballo_id=caballo_id,
            )
            db.session.add(prediccion)

        user.prediccion_actual = caballo.nombre_caballo
        user.paso_actual = "menu_principal"
        db.session.commit()

        enviar_mensaje(
            msg_from,
            f"✅ *¡Predicción registrada!*\n\n"
            f"🏇 Caballo: *{caballo.nombre_caballo}*\n"
            f"🏆 Categoría: *{categoria.nombre_categoria}*\n\n"
            "¡Mucha suerte! 🤞",
        )
        enviar_menu_principal(msg_from)
        return True

    except Exception:
        db.session.rollback()
        raise


# ---------------------------------------------------------------------------
# Helpers — también usados desde logic/menu.py
# ---------------------------------------------------------------------------

def enviar_caballos_categoria(
    msg_from: str,
    categoria: CategoriaPrediccion,
    caballos: list[CaballoPrediccion],
) -> None:
    """
    Envía la lista de caballos de una categoría.
    Usa botones si hay ≤3; lista interactiva si hay más.
    """
    items = [(str(c.id), c.nombre_caballo) for c in caballos]
    cuerpo = f"🏇 ¿Por cuál caballo va tu predicción?\n\n*Categoría:* {categoria.nombre_categoria}"

    if len(caballos) <= _MAX_BOTONES:
        enviar_botones(msg_from, cuerpo, items)
    else:
        enviar_lista(
            msg_from,
            header=categoria.nombre_categoria,
            cuerpo=cuerpo,
            btn_text="Ver caballos",
            items=items,
        )


def _reenviar_caballos(msg_from: str, categoria: CategoriaPrediccion) -> None:
    """Re-envía la lista de caballos cuando la selección anterior fue inválida."""
    caballos = CaballoPrediccion.query.filter_by(categoria_id=categoria.id).all()
    if caballos:
        enviar_caballos_categoria(msg_from, categoria, caballos)
