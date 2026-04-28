from __future__ import annotations

from typing import Any

from config import is_admin_sender
from models import Asociacion, Usuario
from services.whatsapp import (
    enviar_botones,
    enviar_menu_principal,
    enviar_mensaje,
    enviar_payload_whatsapp,
    procesar_busqueda_asociacion,
)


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

_MIN_CHARS_BUSQUEDA_ASOC = 3


def handle_reg_flow(
    session: Any,
    msg_from: str,
    msg_input: str,
    msg_id: str,
    user: Usuario,
) -> bool:
    """
    Gestiona el flujo de inscripción y estado de espera del usuario.

    La persistencia la confirma ``handle_message`` (un único commit al final).
    """
    # Terminos y condiciones: independiente del paso_actual.
    if not user.acepto_terminos:
        if msg_id == "btn_acepto":
            user.acepto_terminos = True
            user.paso_actual = "reg_nombre"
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
        enviar_mensaje(msg_from, f"Mucho gusto, {user.nombre}.\n\n2️⃣ Ingresa tu *Cédula*:")
        return True

    if user.paso_actual == "reg_cedula":
        user.cedula = msg_input
        user.paso_actual = "reg_criador"
        enviar_botones(msg_from, "3️⃣ ¿Eres criador?", [("btn_si", "SÍ"), ("btn_no", "NO")])
        return True

    if user.paso_actual == "reg_criador":
        if msg_id == "btn_si":
            user.es_criador = "Sí"
            user.paso_actual = "reg_buscar_asoc"
            enviar_mensaje(msg_from, "4️⃣ Escribe las iniciales de tu Asociación (Ej: asd):")
        else:
            user.es_criador = "No"
            user.paso_actual = "menu_principal"
            enviar_mensaje(
                msg_from,
                "✅ Registro listo como Aficionado. 🏇",
            )
            enviar_menu_principal(msg_from)
        return True

    if user.paso_actual == "reg_buscar_asoc":
        return _buscar_asociacion(session, msg_from, msg_input, user)

    if user.paso_actual == "reg_selec_asoc":
        return _seleccionar_asociacion(session, msg_from, msg_id, user)

    if user.paso_actual == "reg_criadero":
        user.nombre_criadero = msg_input
        user.paso_actual = "menu_principal"
        enviar_mensaje(msg_from, "✅ Registro oficial listo. 🎉")
        enviar_menu_principal(msg_from)
        return True

    # Estado "idle": el usuario está registrado esperando el llamado.
    if user.paso_actual == "reg_esperando" and not is_admin_sender(msg_from):
        enviar_mensaje(
            msg_from,
            "🐴 Estás en la gradería. Espera a que el anunciador abra una categoría o envíe una trivia.",
        )
        return True

    return False


# ---------------------------------------------------------------------------
# Helpers privados del flujo de selección de asociación
# ---------------------------------------------------------------------------

def _buscar_asociacion(
    session: Any, msg_from: str, msg_input: str, user: Usuario
) -> bool:
    """
    Busca asociaciones por prefijo y deja que ``handle_message`` confirme la
    transacción al final del procesamiento.
    """
    texto = msg_input.strip()
    if len(texto) < _MIN_CHARS_BUSQUEDA_ASOC:
        enviar_mensaje(
            msg_from,
            f"Por favor escribe al menos {_MIN_CHARS_BUSQUEDA_ASOC} letras "
            "para buscar tu asociación.\n"
            "Ejemplo: escribe *occ* para acercarte al nombre.",
        )
        return True

    prefijo = texto.upper()
    rows = (
        session.query(Asociacion)
        .filter(Asociacion.nombre.ilike(f"{prefijo}%"))
        .order_by(Asociacion.nombre.asc())
        .all()
    )
    asociaciones = [{"id": r.id, "nombre": r.nombre} for r in rows]
    payload, nuevo_estado = procesar_busqueda_asociacion(msg_from, asociaciones)
    enviar_payload_whatsapp(msg_from, payload)
    user.paso_actual = nuevo_estado
    return True


def _seleccionar_asociacion(
    session: Any, msg_from: str, msg_id: str, user: Usuario
) -> bool:
    """
    Guarda la asociación elegida.
    ``msg_id`` es el ``button_reply`` / ``list_reply.id``: PK numérica en ``asociacion``
    (compat: nombre legado si no es entero).
    """
    raw = msg_id.strip()

    if not raw:
        enviar_mensaje(
            msg_from,
            "No pude identificar la asociación seleccionada. Por favor intenta de nuevo.",
        )
        user.paso_actual = "reg_buscar_asoc"
        return True

    asociacion_nombre: str | None = None
    try:
        aid = int(raw)
    except ValueError:
        asociacion_nombre = raw
    else:
        row = session.get(Asociacion, aid)
        if row is None:
            enviar_mensaje(
                msg_from,
                "No pude encontrar esa asociación. Busca de nuevo con el prefijo.",
            )
            user.paso_actual = "reg_buscar_asoc"
            return True
        asociacion_nombre = row.nombre

    user.asociacion = asociacion_nombre
    user.paso_actual = "reg_criadero"
    enviar_mensaje(
        msg_from,
        f"✅ Asociación *{asociacion_nombre}* registrada.\n\n"
        "5️⃣ ¿Cuál es el nombre de tu *Criadero*?",
    )
    return True
