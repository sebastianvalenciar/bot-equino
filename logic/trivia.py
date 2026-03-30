from __future__ import annotations

from logic.ranking import invalidar_cache_ranking
from models import PreguntaTrivia, PuntosHistorico, Usuario, db
from services.whatsapp import enviar_botones, enviar_menu_principal, enviar_mensaje


def handle_triv_flow(
    msg_from: str,
    msg_input: str,
    msg_id: str,
    user: Usuario,
) -> bool:
    """
    Estado único: triv_respondiendo.

    Flujo por mensaje:
      1. Carga todas las preguntas activas ordenadas por id.
      2. Recupera la pregunta correspondiente al trivia_index actual.
      3. Valida msg_id contra respuesta_correcta; si coincide, suma 1 a trivia_score.
      4. Incrementa trivia_index y hace commit.
      5. Si existe la siguiente pregunta la envía; si no, muestra resultado y vuelve al menú.
    """
    try:
        if user.paso_actual != "triv_respondiendo":
            return False

        preguntas: list[PreguntaTrivia] = (
            PreguntaTrivia.query
            .filter_by(activa=True)
            .order_by(PreguntaTrivia.id)
            .all()
        )

        if not preguntas:
            user.paso_actual = "menu_principal"
            db.session.commit()
            enviar_mensaje(msg_from, "⚠️ No hay preguntas de trivia activas en este momento.")
            enviar_menu_principal(msg_from)
            return True

        total = len(preguntas)
        idx_actual = user.trivia_index or 0

        # --- Validar respuesta de la pregunta en curso ---
        if 0 <= idx_actual < total:
            if msg_id == preguntas[idx_actual].respuesta_correcta:
                user.trivia_score = (user.trivia_score or 0) + 1

        # --- Avanzar al siguiente índice ---
        user.trivia_index = idx_actual + 1
        db.session.commit()

        nuevo_idx = user.trivia_index

        if nuevo_idx < total:
            # Hay siguiente pregunta: formatear y enviar.
            siguiente = preguntas[nuevo_idx]
            enviar_botones(
                msg_from,
                f"❓ *Pregunta {nuevo_idx + 1}/{total}:*\n\n{siguiente.pregunta}",
                _opciones_a_botones(siguiente.opciones),
            )
        else:
            # Trivia finalizada: registrar puntos y regresar al menú.
            score = user.trivia_score or 0
            user.paso_actual = "menu_principal"

            # Registrar en historial sólo si el usuario respondió algo correctamente.
            # categoria_id=None y puesto=None porque la trivia no está ligada a categoría.
            if score > 0:
                db.session.add(
                    PuntosHistorico(
                        usuario_id=user.id,
                        categoria_id=None,
                        puntos=score,
                        puesto=None,
                        tipo="TRIVIA",
                    )
                )

            db.session.commit()
            # Descarta la caché después del commit para que el próximo ranking
            # incluya los puntos recién persistidos.
            if score > 0:
                invalidar_cache_ranking()

            # total_score se recalcula desde PuntosHistorico para reflejar el historial completo.
            enviar_mensaje(
                msg_from,
                f"🏁 *¡Trivia finalizada!*\n\n"
                f"Respondiste correctamente *{score} de {total}* preguntas.\n"
                f"Puntuación total acumulada: *{user.total_score} pts* 🏆",
            )
            enviar_menu_principal(msg_from)

        return True
    except Exception:
        db.session.rollback()
        raise


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _opciones_a_botones(opciones: dict) -> list[tuple[str, str]]:
    """
    Convierte el dict JSON de opciones al formato que espera enviar_botones.

    Ejemplo de entrada : {"a": "Paso Fino", "b": "Trocha", "c": "Trote"}
    Ejemplo de salida  : [("a", "Paso Fino"), ("b", "Trocha"), ("c", "Trote")]

    El campo 'a'/'b'/'c' es el ID que regresa como msg_id y debe coincidir
    con respuesta_correcta para validar la respuesta.
    """
    return [(str(k), str(v)[:20]) for k, v in opciones.items()]


def enviar_primera_pregunta(msg_from: str, preguntas: list[PreguntaTrivia]) -> None:
    """
    Envía la primera pregunta de una lista ya consultada.
    Exportada para ser llamada desde logic/menu.py al iniciar la trivia.
    """
    primera = preguntas[0]
    total = len(preguntas)
    enviar_botones(
        msg_from,
        f"🧠 *¡TRIVIA!*\n\n❓ *Pregunta 1/{total}:*\n\n{primera.pregunta}",
        _opciones_a_botones(primera.opciones),
    )
