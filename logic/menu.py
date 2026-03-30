from __future__ import annotations

from models import CaballoPrediccion, CategoriaPrediccion, PreguntaTrivia, Usuario, db
from services.whatsapp import enviar_menu_principal, enviar_mensaje


def handle_menu_flow(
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
    try:
        if user.paso_actual == "menu_principal":
            return _despachar_opcion_menu(msg_from, msg_id, user)

        if user.paso_actual == "ver_ranking":
            return _mostrar_ranking(msg_from, user)

        if user.paso_actual == "triv_inicio":
            return _iniciar_trivia(msg_from, user)

        if user.paso_actual == "pred_inicio":
            return _iniciar_prediccion(msg_from, user)

        return False
    except Exception:
        db.session.rollback()
        raise


# ---------------------------------------------------------------------------
# Handlers privados
# ---------------------------------------------------------------------------

def _despachar_opcion_menu(msg_from: str, msg_id: str, user: Usuario) -> bool:
    """Procesa el botón elegido en el menú principal."""
    if msg_id == "btn_ranking":
        user.paso_actual = "ver_ranking"
        db.session.commit()
        return _mostrar_ranking(msg_from, user)

    if msg_id == "btn_trivia":
        user.paso_actual = "triv_inicio"
        db.session.commit()
        return _iniciar_trivia(msg_from, user)

    if msg_id == "btn_prediccion":
        user.paso_actual = "pred_inicio"
        db.session.commit()
        return _iniciar_prediccion(msg_from, user)

    # Mensaje no reconocido desde el menú: reenviar opciones.
    enviar_menu_principal(msg_from)
    return True


def _mostrar_ranking(msg_from: str, user: Usuario) -> bool:
    """Consulta el top 5 usando total_score (PuntosHistorico) y lo envía como texto."""
    from logic.ranking import obtener_top  # noqa: PLC0415

    entradas = obtener_top(limite=5)

    if not entradas:
        texto = "🏆 *Ranking*\n\nAún no hay puntos registrados. ¡Sé el primero!"
    else:
        lineas = ["🏆 *Ranking — Top 5*\n"]
        for e in entradas:
            lineas.append(f"{e.medalla} {e.nombre} — {e.puntos} pts")
        texto = "\n".join(lineas)

    enviar_mensaje(msg_from, texto)

    user.paso_actual = "menu_principal"
    db.session.commit()
    enviar_menu_principal(msg_from)
    return True


def _iniciar_trivia(msg_from: str, user: Usuario) -> bool:
    """
    Consulta preguntas activas en DB, resetea los contadores del usuario
    y envía la primera pregunta con enviar_primera_pregunta (logic.trivia).
    Importación diferida para evitar dependencias circulares.
    """
    from logic.trivia import enviar_primera_pregunta  # noqa: PLC0415

    preguntas: list[PreguntaTrivia] = (
        PreguntaTrivia.query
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
        db.session.commit()
        enviar_menu_principal(msg_from)
        return True

    user.paso_actual = "triv_respondiendo"
    user.trivia_index = 0
    user.trivia_score = 0
    user.trivia_correctas = 0
    db.session.commit()

    enviar_primera_pregunta(msg_from, preguntas)
    return True


def _iniciar_prediccion(msg_from: str, user: Usuario) -> bool:
    """
    Consulta la categoría activa y sus caballos.
    Si todo está disponible, fija el estado en pred_seleccionando y envía
    la lista de caballos (botones ≤3, lista interactiva >3).
    Importación diferida para evitar dependencias circulares.
    """
    from logic.prediccion import enviar_caballos_categoria  # noqa: PLC0415

    categoria: CategoriaPrediccion | None = (
        CategoriaPrediccion.query.filter_by(activa=True).first()
    )

    if categoria is None:
        enviar_mensaje(
            msg_from,
            "🔒 No hay ninguna categoría activa en este momento.\n"
            "El administrador la abrirá cuando comience la siguiente prueba.",
        )
        user.paso_actual = "menu_principal"
        db.session.commit()
        enviar_menu_principal(msg_from)
        return True

    caballos: list[CaballoPrediccion] = (
        CaballoPrediccion.query.filter_by(categoria_id=categoria.id).all()
    )

    if not caballos:
        enviar_mensaje(
            msg_from,
            f"⚠️ La categoría *{categoria.nombre_categoria}* aún no tiene\n"
            "caballos registrados. Intenta más tarde.",
        )
        user.paso_actual = "menu_principal"
        db.session.commit()
        enviar_menu_principal(msg_from)
        return True

    user.paso_actual = "pred_seleccionando"
    db.session.commit()

    enviar_caballos_categoria(msg_from, categoria, caballos)
    return True
