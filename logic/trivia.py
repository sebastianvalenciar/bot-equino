from __future__ import annotations

from models import Usuario, db
from services.whatsapp import enviar_botones, enviar_menu_principal, enviar_mensaje


def handle_triv_flow(
    msg_from: str,
    msg_input: str,
    msg_id: str,
    user: Usuario,
) -> bool:
    """
    Gestiona las 3 preguntas de trivia y el cálculo de puntaje extra.
    """
    try:
        if user.paso_actual == "triv_q1":
            if msg_id == "t1_fino":
                user.trivia_correctas += 1
            user.paso_actual = "triv_q2"
            db.session.commit()
            enviar_botones(
                msg_from,
                "Pregunta 2: ¿De qué color es la cinta otorgada al Primer Puesto?",
                [("t2_azul", "Azul"), ("t2_roja", "Roja"), ("t2_verde", "Verde")],
            )
            return True

        if user.paso_actual == "triv_q2":
            if msg_id == "t2_azul":
                user.trivia_correctas += 1
            user.paso_actual = "triv_q3"
            db.session.commit()
            enviar_botones(
                msg_from,
                "Pregunta 3: ¿Qué andar se ejecuta en dos tiempos por diagonales?",
                [("t3_trocha", "Trocha"), ("t3_trote", "Trote"), ("t3_fino", "Paso Fino")],
            )
            return True

        if user.paso_actual == "triv_q3":
            if msg_id == "t3_trocha":
                user.trivia_correctas += 1

            ganador = False
            puntos_extra = 0

            if user.rol == "aficionado" and user.trivia_correctas == 3:
                ganador = True
                puntos_extra = 10
            elif user.rol == "caballista" and user.trivia_correctas >= 2:
                ganador = True
                puntos_extra = 20

            user.paso_actual = "menu_principal"
            if ganador:
                user.puntos_totales += puntos_extra
                db.session.commit()
                enviar_mensaje(
                    msg_from,
                    f"🎉 ¡EXCELENTE!\nAcertaste {user.trivia_correctas}/3 preguntas.\nComo eres *{user.rol.upper()}*, ganaste *+{puntos_extra} pts*.\n\nTotal acumulado: {user.puntos_totales} pts.",
                )
            else:
                db.session.commit()
                enviar_mensaje(
                    msg_from,
                    f"Lo siento, acertaste {user.trivia_correctas}/3.\nLa regla para tu nivel ({user.rol.upper()}) requiere mayor precisión. No sumas puntos extra esta vez.",
                )
            enviar_menu_principal(msg_from)
            return True

        return False
    except Exception:
        db.session.rollback()
        raise

