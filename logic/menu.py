from __future__ import annotations

from models import EstadoGlobal, Usuario, db
from services.whatsapp import enviar_botones, enviar_menu_principal, enviar_mensaje

_TRIVIA_Q1_TEXTO = (
    "🧠 *¡TRIVIA DE EXPERTOS!*\n\n"
    "Pregunta 1: ¿Cuál es el andar característico que posee 4 tiempos isócronos?"
)

_MEDALLAS = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣"]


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
    """Consulta el top 5 por puntos totales y lo envía como texto."""
    top = (
        Usuario.query
        .filter(Usuario.puntos_totales > 0)
        .order_by(Usuario.puntos_totales.desc())
        .limit(5)
        .all()
    )

    if not top:
        texto = "🏆 *Ranking*\n\nAún no hay puntos registrados. ¡Sé el primero!"
    else:
        lineas = ["🏆 *Ranking — Top 5*\n"]
        for i, u in enumerate(top):
            nombre = u.nombre or u.telefono
            lineas.append(f"{_MEDALLAS[i]} {nombre} — {u.puntos_totales} pts")
        texto = "\n".join(lineas)

    enviar_mensaje(msg_from, texto)

    # Regresa al menú principal tras ver el ranking.
    user.paso_actual = "menu_principal"
    db.session.commit()
    enviar_menu_principal(msg_from)
    return True


def _iniciar_trivia(msg_from: str, user: Usuario) -> bool:
    """Inicia la trivia: resetea el contador y envía la pregunta 1."""
    user.paso_actual = "triv_q1"
    user.trivia_correctas = 0
    db.session.commit()
    enviar_botones(
        msg_from,
        _TRIVIA_Q1_TEXTO,
        [
            ("t1_fino",   "Paso Fino"),
            ("t1_trocha", "Trocha"),
            ("t1_trote",  "Trote"),
        ],
    )
    return True


def _iniciar_prediccion(msg_from: str, user: Usuario) -> bool:
    """Verifica si las predicciones están abiertas y pasa a pred_recibiendo."""
    estado = EstadoGlobal.query.first()

    if estado is None or not estado.apuestas_abiertas:
        enviar_mensaje(
            msg_from,
            "🔒 Las predicciones están cerradas en este momento.\n"
            "El administrador las abrirá cuando comience la siguiente categoría.",
        )
        user.paso_actual = "menu_principal"
        db.session.commit()
        enviar_menu_principal(msg_from)
        return True

    largo_req = 5 if estado.tipo_competencia == "regular" else 7
    ejemplo = "14, 5, 22, 8, 1" if largo_req == 5 else "14, 5, 22, 8, 1, 9, 11"

    user.paso_actual = "pred_recibiendo"
    db.session.commit()
    enviar_mensaje(
        msg_from,
        f"🏆 *Categoría activa: {estado.categoria_activa}*\n\n"
        f"Envía tu predicción con exactamente *{largo_req} números* de paleta "
        f"separados por comas.\n"
        f"👉 Ejemplo: {ejemplo}",
    )
    return True
