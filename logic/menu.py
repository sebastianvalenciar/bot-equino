from __future__ import annotations

from typing import Any

from models import CaballoPrediccion, CategoriaPrediccion, PreguntaTrivia, Usuario
from services.whatsapp import enviar_menu_principal, enviar_mensaje


def handle_menu_flow(
    session: Any,
    msg_from: str,
    msg_input: str,
    msg_id: str,
    user: Usuario,
) -> bool:
    """
    Gestiona el menú principal y los estados de transición hacia cada dominio:
        menu_principal  – muestra el menú o despacha la opción elegida
        ver_ranking     – muestra el top 5 y regresa al menú
        triv_inicio     – lanza la primera pregunta de trivia
        pred_inicio     – verifica si hay predicciones abiertas y las inicia
    """
    if user.paso_actual == "menu_principal":
        return _despachar_opcion_menu(session, msg_from, msg_id, user)

    if user.paso_actual == "ver_ranking":
        return _mostrar_ranking(session, msg_from, user)

    if user.paso_actual == "triv_inicio":
        return _iniciar_trivia(session, msg_from, user)

    if user.paso_actual == "pred_inicio":
        return _iniciar_prediccion(session, msg_from, user)

    return False


# ---------------------------------------------------------------------------
# Handlers privados
# ---------------------------------------------------------------------------

def _despachar_opcion_menu(
    session: Any, msg_from: str, msg_id: str, user: Usuario
) -> bool:
    """Procesa el botón elegido en el menú principal."""
    if msg_id == "btn_ranking":
        user.paso_actual = "ver_ranking"
        return _mostrar_ranking(session, msg_from, user)

    if msg_id == "btn_trivia":
        user.paso_actual = "triv_inicio"
        return _iniciar_trivia(session, msg_from, user)

    if msg_id == "btn_prediccion":
        user.paso_actual = "pred_inicio"
        return _iniciar_prediccion(session, msg_from, user)

    # Mensaje no reconocido desde el menú: reenviar opciones.
    enviar_menu_principal(msg_from)
    return True


def _mostrar_ranking(session: Any, msg_from: str, user: Usuario) -> bool:
    """Envía el Top 10 global + posición propia si no aparece en el top."""
    from logic.ranking import generar_mensaje_ranking  # noqa: PLC0415

    enviar_mensaje(msg_from, generar_mensaje_ranking(session, user))

    user.paso_actual = "menu_principal"
    enviar_menu_principal(msg_from)
    return True


def _iniciar_trivia(session: Any, msg_from: str, user: Usuario) -> bool:
    """
    Consulta preguntas activas en DB, resetea los contadores del usuario
    y envía la primera pregunta con enviar_primera_pregunta (logic.trivia).
    Importación diferida para evitar dependencias circulares.
    """
    from logic.trivia import enviar_primera_pregunta  # noqa: PLC0415

    preguntas: list[PreguntaTrivia] = (
        session.query(PreguntaTrivia)
        .filter_by(activa=True)
        .order_by(PreguntaTrivia.id)
        .all()
    )

    if not preguntas:
        enviar_mensaje(
            msg_from,
            "⚠️ No hay preguntas de trivia disponibles en este momento.\n"
            "El administrador las cargará pronto.",
        )
        user.paso_actual = "menu_principal"
        enviar_menu_principal(msg_from)
        return True

    user.paso_actual = "triv_respondiendo"
    user.trivia_index = 0
    user.trivia_score = 0
    user.trivia_correctas = 0

    enviar_primera_pregunta(msg_from, preguntas)
    return True


def _iniciar_prediccion(session: Any, msg_from: str, user: Usuario) -> bool:
    """
    Consulta la categoría activa y sus caballos.
    Si todo está disponible, resetea el acumulador de predicción, fija el
    estado en pred_seleccionando y envía la lista de caballos para el puesto 1.
    Importación diferida para evitar dependencias circulares.
    """
    from logic.prediccion import enviar_caballos_categoria, _label_puesto  # noqa: PLC0415

    categoria: CategoriaPrediccion | None = (
        session.query(CategoriaPrediccion).filter_by(activa=True).first()
    )

    if categoria is None:
        enviar_mensaje(
            msg_from,
            "🔒 No hay ninguna categoría activa en este momento.\n"
            "El administrador la abrirá cuando comience la siguiente prueba.",
        )
        user.paso_actual = "menu_principal"
        enviar_menu_principal(msg_from)
        return True

    caballos: list[CaballoPrediccion] = (
        session.query(CaballoPrediccion).filter_by(categoria_id=categoria.id).all()
    )

    if not caballos:
        enviar_mensaje(
            msg_from,
            f"⚠️ La categoría *{categoria.nombre_categoria}* aún no tiene\n"
            "caballos registrados. Intenta más tarde.",
        )
        user.paso_actual = "menu_principal"
        enviar_menu_principal(msg_from)
        return True

    puestos_totales = categoria.puestos_a_premiar or 5

    # Reset del acumulador y sincronización del token de versión.
    # buffer_categoria_id queda alineado: el guard O(1) de handle_pred_flow
    # no necesitará limpiar nada en los mensajes siguientes de esta sesión.
    user.prediccion_actual   = {}
    user.buffer_categoria_id = categoria.id
    user.paso_actual         = "pred_seleccionando"

    label_puesto1 = _label_puesto(1, puestos_totales)
    enviar_mensaje(
        msg_from,
        f"🏇 Vas a predecir *{puestos_totales} puestos* para:\n"
        f"*{categoria.nombre_categoria}*\n\n"
        f"Empieza eligiendo el *{label_puesto1}*:",
    )
    enviar_caballos_categoria(msg_from, categoria, caballos, label_puesto1)
    return True
