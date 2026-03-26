from config import Config
from models import db, EstadoGlobal, Usuario
from services.whatsapp import enviar_mensaje, enviar_botones

def handle_admin_command(msg_from, msg_input, msg_id, user_step) -> bool:
    """
    Procesa comandos privilegiados.
    Retorna True si el comando fue ejecutado, False si no es un comando admin válido.
    """
    comando = msg_input.lower().strip()
    
    # El filtrado de Config.ADMIN_NUMBER ya se realiza en el Dispatcher (handler.py),
    # pero se mantiene lógica interna para acciones específicas.
    
    try:
        estado_global = EstadoGlobal.query.first()
        if not estado_global:
            estado_global = EstadoGlobal()
            db.session.add(estado_global)
            db.session.commit()

        if "admin cerrar" in comando:
            estado_global.apuestas_abiertas = False
            db.session.commit()
            enviar_mensaje(msg_from, "🚫 Predicciones CERRADAS para la categoría actual.")
            return True

        if "admin abrir" in comando:
            # Ejemplo: admin abrir regular
            tipo = "especial" if "especial" in comando else "regular"
            estado_global.apuestas_abiertas = True
            estado_global.tipo_competencia = tipo
            db.session.commit()
            enviar_mensaje(msg_from, f"🚀 Predicciones ABIERTAS ({tipo}).")
            return True

        if "admin veredicto" in comando:
            # Aquí iría la lógica de cálculo de puntos (próxima fase)
            enviar_mensaje(msg_from, "📊 Procesando veredicto y repartiendo puntos...")
            return True

        return False

    except Exception as e:
        db.session.rollback()
        print(f"Error en logic.admin: {e}")
        return False