from __future__ import annotations

from config import ADMIN_NUMBER
from models import Usuario, db
from services.whatsapp import enviar_botones, enviar_mensaje


ASOCIACIONES = [
    "ASOCABA",
    "ASDECCA",
    "ACODESILLA",
    "ASDESILLA",
    "ASDECALDAS",
    "CRINES",
    "CABAQUIN",
    "ASOCCIDENTE",
    "CABALGAR",
    "ASOCABALLOS",
    "ASOPASO",
    "CASCO",
    "FEDEQUINAS",
]


def _commit_or_rollback() -> None:
    """
    Commit inmediato, rollback si falla.
    """
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise


def handle_reg_flow(
    msg_from: str,
    msg_input: str,
    msg_id: str,
    user: Usuario,
) -> bool:
    """
    Gestiona el flujo de inscripción y estado de espera del usuario.
    """
    try:
        # Terminos y condiciones: independiente del paso_actual.
        if not user.acepto_terminos:
            if msg_id == "btn_acepto":
                user.acepto_terminos = True
                user.paso_actual = "reg_nombre"
                _commit_or_rollback()
                enviar_mensaje(msg_from, "✅ ¡Aceptado!\n\n1️⃣ ¿Cuál es tu *Nombre Completo*?")
            else:
                enviar_botones(
                    msg_from,
                    "¡Bienvenido a la Feria! 🐴\nPor favor, acepta los Términos y Condiciones:",
                    [("btn_acepto", "ACEPTO"), ("btn_no", "NO ACEPTO")],
                )
            return True

        # Registro: mapea por paso.
        if user.paso_actual == "reg_nombre":
            user.nombre = msg_input
            user.paso_actual = "reg_cedula"
            _commit_or_rollback()
            enviar_mensaje(msg_from, f"Mucho gusto, {user.nombre}.\n\n2️⃣ Ingresa tu *Cédula*:")
            return True

        if user.paso_actual == "reg_cedula":
            user.cedula = msg_input
            user.paso_actual = "reg_criador"
            _commit_or_rollback()
            enviar_botones(msg_from, "3️⃣ ¿Eres criador?", [("btn_si", "SÍ"), ("btn_no", "NO")])
            return True

        if user.paso_actual == "reg_criador":
            if msg_id == "btn_si":
                user.es_criador = "Sí"
                user.paso_actual = "reg_buscar_asoc"
                _commit_or_rollback()
                enviar_mensaje(msg_from, "4️⃣ Escribe las iniciales de tu Asociación (Ej: asd):")
            else:
                user.es_criador = "No"
                user.paso_actual = "reg_esperando"
                _commit_or_rollback()
                enviar_mensaje(
                    msg_from,
                    "Registro listo como Aficionado. 🏇\nSerás notificado cuando el administrador inicie la competencia.",
                )
            return True

        if user.paso_actual == "reg_buscar_asoc":
            query = msg_input.upper()
            resultados = [asoc for asoc in ASOCIACIONES if query in asoc]
            if resultados:
                botones = [(res, res) for res in resultados[:3]]
                user.paso_actual = "reg_confirmar_asoc"
                _commit_or_rollback()
                enviar_botones(msg_from, "Confirma tu asociación:", botones)
            else:
                enviar_mensaje(msg_from, f"No encontré '{msg_input}'. Intenta otra vez:")
            return True

        if user.paso_actual == "reg_confirmar_asoc":
            user.asociacion = msg_input
            user.paso_actual = "reg_criadero"
            _commit_or_rollback()
            enviar_mensaje(msg_from, "✅ Registrada.\n\n5️⃣ ¿Cuál es el nombre de tu *Criadero*?")
            return True

        if user.paso_actual == "reg_criadero":
            user.nombre_criadero = msg_input
            user.paso_actual = "reg_esperando"
            _commit_or_rollback()
            enviar_mensaje(
                msg_from,
                "Registro oficial listo. 🎉\nQuedas a la espera del llamado a pista.",
            )
            return True

        # Estado "idle": el usuario está registrado esperando el llamado.
        if user.paso_actual == "reg_esperando" and msg_from != ADMIN_NUMBER:
            enviar_mensaje(
                msg_from,
                "🐴 Estás en la gradería. Espera a que el anunciador abra una categoría o envíe una trivia.",
            )
            return True

        return False
    except Exception:
        # Si algo falló, no rompemos el webhook; se revierte la transacción.
        db.session.rollback()
        raise

