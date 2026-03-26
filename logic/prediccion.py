from __future__ import annotations

from models import EstadoGlobal, Usuario, db
from services.whatsapp import enviar_menu_principal, enviar_mensaje


def handle_pred_flow(
    msg_from: str,
    msg_input: str,
    msg_id: str,
    user: Usuario,
) -> bool:
    """
    Gestiona recepción y validación de predicciones (pronósticos).
    """
    try:
        estado = EstadoGlobal.query.first()
        if estado is None:
            estado = EstadoGlobal()
            db.session.add(estado)
            db.session.commit()

        if not estado.apuestas_abiertas:
            enviar_mensaje(msg_from, "Las predicciones para esta categoría ya fueron cerradas. 🔒")
            return True

        nums = [numero.strip() for numero in msg_input.split(",")]
        largo_req = 5 if estado.tipo_competencia == "regular" else 7

        if len(nums) != largo_req or not all(numero.isdigit() for numero in nums):
            ejemplo = ", 6, 7" if largo_req == 7 else ""
            enviar_mensaje(
                msg_from,
                f"⚠️ Error de formato.\nDebes enviar exactamente **{largo_req} números** separados por comas.\nEjemplo: 1, 2, 3, 4, 5{ejemplo}",
            )
            return True

        user.prediccion_actual = msg_input
        user.paso_actual = "menu_principal"
        db.session.commit()
        enviar_mensaje(msg_from, "✅ ¡Predicción recibida y asegurada! Mucha suerte. 🤞")
        enviar_menu_principal(msg_from)
        return True
    except Exception:
        db.session.rollback()
        raise

