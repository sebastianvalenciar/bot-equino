from __future__ import annotations

from config import Config
from models import Usuario, db
from services.whatsapp import enviar_botones, enviar_menu_principal, enviar_mensaje


# Listado oficial de las 23 asociaciones afiliadas a Fedequinas.
# Los nombres están en mayúsculas para facilitar el filtrado sin distinción de mayúsculas.
ASOCIACIONES: list[str] = [
    "ACODESILLA",
    "ACOPASOS",
    "AHCABALLOS",
    "ARCA",
    "ASDESILLA",
    "ASDECALDAS",
    "ASDECCA",
    "ASOCCIDENTE",
    "ASOCABA",
    "ASOCABALLOS",
    "ASOCALA",
    "ASOCENTRO",
    "ASOCUANTIA",
    "ASOGALO",
    "ASOPASO",
    "ASOPOTRO",
    "CABALGAR",
    "CABAQUIN",
    "CASCO",
    "CRINES",
    "FEDEQUINAS",
    "POTROS",
    "RIENDAS",
]

_MIN_CHARS_BUSQUEDA = 3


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
                user.paso_actual = "menu_principal"
                _commit_or_rollback()
                enviar_mensaje(
                    msg_from,
                    "✅ Registro listo como Aficionado. 🏇",
                )
                enviar_menu_principal(msg_from)
            return True

        if user.paso_actual == "reg_buscar_asoc":
            return _buscar_asociacion(msg_from, msg_input, user)

        if user.paso_actual == "reg_selec_asoc":
            return _seleccionar_asociacion(msg_from, msg_id, user)

        if user.paso_actual == "reg_criadero":
            user.nombre_criadero = msg_input
            user.paso_actual = "menu_principal"
            _commit_or_rollback()
            enviar_mensaje(msg_from, "✅ Registro oficial listo. 🎉")
            enviar_menu_principal(msg_from)
            return True

        # Estado "idle": el usuario está registrado esperando el llamado.
        if user.paso_actual == "reg_esperando" and msg_from != Config.ADMIN_NUMBER:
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


# ---------------------------------------------------------------------------
# Helpers privados del flujo de búsqueda de asociación
# ---------------------------------------------------------------------------

def _buscar_asociacion(msg_from: str, msg_input: str, user: Usuario) -> bool:
    """
    Filtra ASOCIACIONES con la búsqueda del usuario.
    Requiere mínimo 3 caracteres para iniciar el filtrado.
    Muestra hasta 3 coincidencias como botones y avanza a 'reg_selec_asoc'.
    """
    texto = msg_input.strip()

    if len(texto) < _MIN_CHARS_BUSQUEDA:
        enviar_mensaje(
            msg_from,
            f"Por favor escribe al menos {_MIN_CHARS_BUSQUEDA} letras para buscar tu asociación.\n"
            "Ejemplo: escribe *occ* para encontrar Asoccidente.",
        )
        return True

    query = texto.upper()
    coincidencias = [asoc for asoc in ASOCIACIONES if query in asoc]

    if not coincidencias:
        enviar_mensaje(
            msg_from,
            f"No encontré asociaciones con esas letras. "
            f"Intenta de nuevo con otra parte del nombre "
            f"(ej: 'occ' para Asdeoccidente).",
        )
        return True

    # Cada botón usa el nombre de la asociación como ID y como título visible.
    # El ID se recuperará luego como msg_id en reg_selec_asoc.
    botones = [(asoc, asoc) for asoc in coincidencias[:3]]
    user.paso_actual = "reg_selec_asoc"
    _commit_or_rollback()
    enviar_botones(
        msg_from,
        "🏛️ Selecciona tu asociación:",
        botones,
    )
    return True


def _seleccionar_asociacion(msg_from: str, msg_id: str, user: Usuario) -> bool:
    """
    Guarda la asociación elegida (msg_id = nombre de la asociación, enviado como
    button_reply.id) y avanza al paso de nombre de criadero.
    """
    asociacion = msg_id.strip()

    if not asociacion:
        enviar_mensaje(
            msg_from,
            "No pude identificar la asociación seleccionada. Por favor intenta de nuevo.",
        )
        # Retrocede para que vuelva a buscar.
        user.paso_actual = "reg_buscar_asoc"
        _commit_or_rollback()
        return True

    user.asociacion = asociacion
    user.paso_actual = "reg_criadero"
    _commit_or_rollback()
    enviar_mensaje(
        msg_from,
        f"✅ Asociación *{asociacion}* registrada.\n\n"
        "5️⃣ ¿Cuál es el nombre de tu *Criadero*?",
    )
    return True

