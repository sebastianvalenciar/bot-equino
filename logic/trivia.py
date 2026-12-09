from __future__ import annotations

from typing import Any

from sqlalchemy.exc import IntegrityError

from logic.ranking import invalidar_cache_ranking
from models import PreguntaTrivia, PuntosHistorico, TriviaRespuesta, Usuario
from services.whatsapp import enviar_botones, enviar_menu_principal, enviar_mensaje


def handle_triv_flow(
    session: Any,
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
      3. Verifica idempotencia (TriviaRespuesta con UniqueConstraint).
      4. Valida msg_id contra respuesta_correcta; si coincide, suma 1 a trivia_score.
      5. Registra TriviaRespuesta e incrementa trivia_index.
      6. Si existe la siguiente pregunta la envía; si no, muestra resultado y vuelve al menú.

    La persistencia la confirma ``handle_message`` (un único commit al final).
    """
    if user.paso_actual != "triv_respondiendo":
        return False

    preguntas: list[PreguntaTrivia] = (
        session.query(PreguntaTrivia)
        .filter_by(activa=True)
        .order_by(PreguntaTrivia.id)
        .all()
    )

    if not preguntas:
        user.paso_actual = "menu_principal"
        enviar_mensaje(msg_from, "⚠️ No hay preguntas de trivia activas en este momento.")
        enviar_menu_principal(msg_from)
        return True

    total = len(preguntas)
    idx_actual = user.trivia_index or 0

    # --- Validar respuesta de la pregunta en curso ---
    if 0 <= idx_actual < total:
        pregunta_actual = preguntas[idx_actual]

        ya_respondida = session.query(TriviaRespuesta).filter_by(
            usuario_id=user.id, pregunta_id=pregunta_actual.id
        ).first() is not None

        if ya_respondida:
            enviar_mensaje(msg_from, "🚫 Ya has participado en esta pregunta.")
        else:
            es_correcta = msg_id == pregunta_actual.respuesta_correcta
            if es_correcta:
                user.trivia_score = (user.trivia_score or 0) + 1

            _registrar_respuesta(
                session, user.id, pregunta_actual.id, msg_id, es_correcta
            )

            if es_correcta:
                enviar_mensaje(msg_from, "✅ ¡Correcto!")
            else:
                resp_label = pregunta_actual.opciones.get(
                    pregunta_actual.respuesta_correcta,
                    pregunta_actual.respuesta_correcta,
                )
                enviar_mensaje(
                    msg_from,
                    f"❌ Incorrecto. La respuesta era: *{resp_label}*.",
                )

    # --- Avanzar al siguiente índice ---
    user.trivia_index = idx_actual + 1

    nuevo_idx = user.trivia_index

    if nuevo_idx < total:
        siguiente = preguntas[nuevo_idx]
        enviar_botones(
            msg_from,
            f"❓ *Pregunta {nuevo_idx + 1}/{total}:*\n\n{siguiente.pregunta}",
            _opciones_a_botones(siguiente.opciones),
        )
    else:
        score = user.trivia_score or 0
        aciertos = score
        # Multiplicador CABALLISTA: el doble de puntos en trivia
        if user.rol == "CABALLISTA":
            score *= 2
        user.paso_actual = "menu_principal"

        if score > 0:
            session.add(
                PuntosHistorico(
                    usuario_id=user.id,
                    categoria_id=None,
                    puntos=score,
                    puesto=None,
                    tipo="TRIVIA",
                )
            )
            session.query(Usuario).filter_by(id=user.id).update(
                {
                    "puntos_totales": Usuario.puntos_totales + score,
                    "merito_trivia": score,
                    "trivia_correctas": 0,
                    "trivia_index": 0,
                    "trivia_score": 0,
                },
                synchronize_session=False,
            )

        if score > 0:
            session.info.setdefault("after_commit_jobs", []).append(
                invalidar_cache_ranking
            )

        session.flush()
        session.refresh(user)

        enviar_mensaje(
            msg_from,
            f"🏁 *¡Trivia finalizada!*\n\n"
            f"Acertaste *{aciertos} de {total}* preguntas.\n"
            f"Puntuación obtenida: *{score} pts*\n"
            f"Puntuación total acumulada: *{user.puntos_totales} pts* 🏆",
        )
        enviar_menu_principal(msg_from)

    return True


def _registrar_respuesta(
    session: Any, usuario_id: int, pregunta_id: int, opcion: str, es_correcta: bool
) -> None:
    """Inserta TriviaRespuesta; ante duplicado (savepoint) se ignora."""
    try:
        with session.begin_nested():
            session.add(TriviaRespuesta(
                usuario_id=usuario_id,
                pregunta_id=pregunta_id,
                opcion_elegida=opcion,
                es_correcta=es_correcta,
            ))
    except IntegrityError:
        pass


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
