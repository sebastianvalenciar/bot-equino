from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError

from models import (
    CaballoPrediccion,
    CategoriaPrediccion,
    PrediccionUsuario,
    Usuario,
)
from services.whatsapp import (
    enviar_botones,
    enviar_lista_paginada,
    enviar_menu_principal,
    enviar_mensaje,
)

_log_pred = logging.getLogger("bot.equino.prediccion")

# Umbral: si la categoría tiene más de estos caballos se usa lista interactiva.
_MAX_BOTONES = 3

# Etiquetas y llaves ordenadas (índice 0-based) — deben coincidir con `keys_for`.
_ETIQUETAS_5: tuple[str, ...] = ("1°", "2°", "3°", "4°", "5°")
_ETIQUETAS_7: tuple[str, ...] = (
    "Gran Campeón",
    "Campeón Reservado",
    "1° Finalista",
    "2° Finalista",
    "3° Finalista",
    "4° Finalista",
    "5° Finalista",
)
# Categorías legacy con 6 puestos (llaves snake_case en JSONB).
_ETIQUETAS_6: tuple[str, ...] = (
    "Gran Campeón",
    "Gran Campeón Reservado",
    "1° Finalista",
    "2° Finalista",
    "3° Finalista",
    "4° Finalista",
)
_LEGACY_KEYS_6: tuple[str, ...] = (
    "gran_campeon",
    "reservado",
    "1_finalista",
    "2_finalista",
    "3_finalista",
    "4_finalista",
)


def _obtener_etiqueta_puesto(indice: int, total_puestos: int) -> str:
    """
    Etiqueta de UI para el puesto en ``indice`` (0-based) según ``total_puestos``.

    5 → Regular. 7 → Gran Campeonato. 6 → solo compatibilidad con datos antiguos.
    """
    pt = total_puestos or 5
    if pt == 5 and 0 <= indice < len(_ETIQUETAS_5):
        return _ETIQUETAS_5[indice]
    if pt == 7 and 0 <= indice < len(_ETIQUETAS_7):
        return _ETIQUETAS_7[indice]
    if pt == 6 and 0 <= indice < len(_ETIQUETAS_6):
        return _ETIQUETAS_6[indice]
    return f"Puesto {indice + 1}"


def keys_for(puestos_totales: int) -> list[str]:
    """
    Lista ordenada de llaves del buffer / orden del CSV ``secuencia_caballos``.

    Para 5 y 7 las llaves coinciden con las etiquetas de UI. Para 6, llaves legacy.
    """
    pt = puestos_totales or 5
    if pt == 5:
        return list(_ETIQUETAS_5)
    if pt == 7:
        return list(_ETIQUETAS_7)
    if pt == 6:
        return list(_LEGACY_KEYS_6)
    return [f"puesto_{i + 1}" for i in range(pt)]


def _label_puesto(puesto_num: int, puestos_totales: int) -> str:
    """Compatibilidad menú: ``puesto_num`` es 1-based."""
    return _obtener_etiqueta_puesto(puesto_num - 1, puestos_totales)


def _clave_buffer_para_indice(indice: int, total_puestos: int) -> str:
    """Llave JSONB al acumular: etiqueta visible (5/7) o llave legacy (6)."""
    pt = total_puestos or 5
    if pt == 6 and 0 <= indice < len(_LEGACY_KEYS_6):
        return _LEGACY_KEYS_6[indice]
    return _obtener_etiqueta_puesto(indice, total_puestos)


def _salir_prediccion_categoria_no_abierta(msg_from: str, user: Usuario) -> None:
    """Resetea usuario y notifica cierre de la ventana de predicción."""
    user.paso_actual = "menu_principal"
    user.prediccion_actual = {}
    enviar_mensaje(
        msg_from,
        "🔒 Esta categoría ya no recibe predicciones o ha sido cerrada.",
    )
    enviar_menu_principal(msg_from)


def _categoria_debe_estar_abierta(
    session: Any, msg_from: str, user: Usuario, categoria_id: int
) -> bool:
    """
    Relee la categoría por PK. Si ``estado != ABIERTA``, corta el flujo.

    Debe llamarse antes de persistir progreso de predicción en la misma petición.
    """
    c = session.get(CategoriaPrediccion, categoria_id)
    if c is None or c.estado != "ABIERTA":
        _salir_prediccion_categoria_no_abierta(msg_from, user)
        return False
    return True


def _parse_csv_caballo_ids(msg_input: str) -> list[int] | None:
    """
    Detecta mensajes con varios IDs separados por coma (p. ej. carga k6).

    Si no hay coma o algún segmento no es entero, devuelve None y el flujo
    sigue el camino de un solo ID (lista/botón).
    """
    raw = (msg_input or "").strip()
    if "," not in raw:
        return None
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    if not parts:
        return None
    try:
        return [int(p) for p in parts]
    except ValueError:
        return None


def _persist_prediccion_usuario_y_menu(
    session: Any,
    msg_from: str,
    user: Usuario,
    categoria: CategoriaPrediccion,
    buf: dict[str, int],
    puestos_totales: int,
) -> None:
    """Buffer completo: upsert ``PrediccionUsuario`` y vuelve al menú."""
    if not _categoria_debe_estar_abierta(session, msg_from, user, categoria.id):
        return

    ordered_keys = keys_for(puestos_totales)
    secuencia_csv = ",".join(str(buf[k]) for k in ordered_keys)

    _ahora = datetime.utcnow()
    stmt = insert(PrediccionUsuario).values(
        usuario_id=user.id,
        categoria_id=categoria.id,
        secuencia_caballos=secuencia_csv,
        fecha_registro=_ahora,
    )
    stmt = stmt.on_conflict_do_update(
        constraint="uq_pred_usuario_categoria",
        set_={
            "secuencia_caballos": stmt.excluded.secuencia_caballos,
            "fecha_registro": stmt.excluded.fecha_registro,
        },
    )
    # SAVEPOINT: IntegrityError aborta sólo el savepoint (ROLLBACK TO SAVEPOINT).
    # No usar session.rollback() aquí: tumbaría toda la UoW del mensaje en Flask.
    # Tras salir del ``with``, la sesión y el pool siguen coherentes para el fallback ORM.
    try:
        with session.begin_nested():
            session.execute(stmt)
            session.flush()
    except IntegrityError:
        _log_pred.warning(
            "event=prediccion.integrity_fallback usuario_id=%s categoria_id=%s",
            user.id,
            categoria.id,
        )
        pu = session.query(PrediccionUsuario).filter_by(
            usuario_id=user.id, categoria_id=categoria.id
        ).first()
        if pu is not None:
            pu.secuencia_caballos = secuencia_csv
            pu.fecha_registro = _ahora
        else:
            session.add(
                PrediccionUsuario(
                    usuario_id=user.id,
                    categoria_id=categoria.id,
                    secuencia_caballos=secuencia_csv,
                    fecha_registro=_ahora,
                )
            )

    user.prediccion_actual = {}
    user.paso_actual = "menu_principal"

    resumen_lineas = _resumen_secuencia(session, buf, puestos_totales, categoria.id)
    enviar_mensaje(
        msg_from,
        f"🎉 *¡Predicción completa!*\n\n"
        f"🏆 Categoría: *{categoria.nombre_categoria}*\n\n"
        + "\n".join(resumen_lineas)
        + "\n\n¡Mucha suerte! 🤞",
    )
    enviar_menu_principal(msg_from)


def _parsear_buffer(prediccion_actual: dict | str | None) -> dict[str, int]:
    """
    Normaliza el buffer de predicción a dict.

    Maneja:
      · dict válido (caso normal tras JSONB)
      · str legacy CSV ("101,87,...") → se ignora (devuelve {})
      · None / cualquier otro tipo   → {}
    """
    if isinstance(prediccion_actual, dict):
        return {k: int(v) for k, v in prediccion_actual.items() if v is not None}
    return {}


# ---------------------------------------------------------------------------
# Flujo principal — invocado desde services/handler.py
# ---------------------------------------------------------------------------

def handle_pred_flow(
    session: Any,
    msg_from: str,
    msg_input: str,
    msg_id: str,
    user: Usuario,
) -> bool:
    """
    Gestiona el estado `pred_seleccionando` de forma iterativa.

    `user.prediccion_actual` es un dict JSONB que mapea etiqueta de puesto → ID de caballo.
    Regular (5): llaves ``1°`` … ``5°``. Gran Campeonato (7): ``Gran Campeón``,
    ``Campeón Reservado``, ``1° Finalista`` … ``5° Finalista``. Categorías legacy
    con 6 puestos siguen usando llaves ``gran_campeon``, etc.

    Cuando ``len(prediccion_actual)`` alcanza ``puestos_a_premiar``, se persiste el
    `PrediccionUsuario` (con CSV para el veredicto) y se regresa al menú.

    Validación estricta: antes de persistir se exige ``CategoriaPrediccion.estado == "ABIERTA"``.
    """
    if user.paso_actual != "pred_seleccionando":
        return False

    # ── Guard nivel 1: categoría activa y en estado ABIERTA ──────────────
    categoria: CategoriaPrediccion | None = (
        session.query(CategoriaPrediccion)
        .filter_by(activa=True, estado="ABIERTA")
        .first()
    )
    if categoria is None:
        _salir_prediccion_categoria_no_abierta(msg_from, user)
        return True

    puestos_totales = categoria.puestos_a_premiar or 5
    buf: dict[str, int] = _parsear_buffer(user.prediccion_actual)
    ids_elegidos: list[int] = list(buf.values())

    # ── Guard nivel 2: validación de integridad del buffer — O(1) ─────────
    if user.buffer_categoria_id != categoria.id:
        stale = bool(buf)
        user.prediccion_actual   = {}
        user.buffer_categoria_id = categoria.id
        buf          = {}
        ids_elegidos = []
        if stale:
            enviar_mensaje(
                msg_from,
                "🔄 Nueva competencia detectada. Tu selección anterior fue descartada.\n"
                f"Elige el caballo para el puesto *{_obtener_etiqueta_puesto(0, puestos_totales)}*:",
            )
            _enviar_pagina_caballos(
                session, msg_from, categoria, [], 1, puestos_totales, 0
            )
            return True

    if not _categoria_debe_estar_abierta(session, msg_from, user, categoria.id):
        return True

    puesto_actual = len(buf) + 1
    label_actual  = _obtener_etiqueta_puesto(len(buf), puestos_totales)

    # ── Varios IDs en un mensaje (CSV) — pruebas de carga / clientes de texto ─
    ids_csv = _parse_csv_caballo_ids(msg_input)
    if ids_csv is not None:
        slots = puestos_totales - len(buf)
        to_apply = ids_csv[: max(slots, 0)]
        ids_elegidos_loc = list(buf.values())
        for caballo_id in to_apply:
            caballo: CaballoPrediccion | None = session.get(
                CaballoPrediccion, caballo_id
            )
            if caballo is None or caballo.categoria_id != categoria.id:
                _enviar_pagina_caballos(
                    session,
                    msg_from,
                    categoria,
                    ids_elegidos_loc,
                    puesto_actual,
                    puestos_totales,
                    0,
                )
                enviar_mensaje(
                    msg_from,
                    f"⚠️ ID *{caballo_id}* no válido para esta categoría. "
                    f"Revisa la lista para el puesto *{label_actual}*.",
                )
                return True
            if caballo_id in ids_elegidos_loc:
                _enviar_pagina_caballos(
                    session,
                    msg_from,
                    categoria,
                    ids_elegidos_loc,
                    puesto_actual,
                    puestos_totales,
                    0,
                )
                enviar_mensaje(
                    msg_from,
                    "⚠️ No repitas caballos en la misma predicción.",
                )
                return True
            ids_elegidos_loc.append(caballo_id)
        for caballo_id in to_apply:
            key_actual_csv = _clave_buffer_para_indice(len(buf), puestos_totales)
            buf[key_actual_csv] = caballo_id
        user.prediccion_actual = buf

        if len(buf) < puestos_totales:
            if not _categoria_debe_estar_abierta(session, msg_from, user, categoria.id):
                return True
            proximo_puesto = len(buf) + 1
            label_proximo = _obtener_etiqueta_puesto(len(buf), puestos_totales)
            enviar_mensaje(
                msg_from,
                f"✅ Registrados {len(to_apply)} caballo(s).\n"
                f"Ahora elige para el puesto *{label_proximo}*:",
            )
            _enviar_pagina_caballos(
                session,
                msg_from,
                categoria,
                list(buf.values()),
                proximo_puesto,
                puestos_totales,
                0,
            )
            return True

        _persist_prediccion_usuario_y_menu(
            session, msg_from, user, categoria, buf, puestos_totales
        )
        return True

    # ── Interceptor de paginación ─────────────────────────────────────────
    if msg_id.startswith("page_"):
        try:
            page_num = int(msg_id[5:])
        except ValueError:
            page_num = 0
        _enviar_pagina_caballos(
            session, msg_from, categoria, ids_elegidos, puesto_actual, puestos_totales, page_num
        )
        return True

    # ── Interceptor de selección — normaliza IDs de lista y de botón ─────
    raw_id = msg_id[8:] if msg_id.startswith("caballo_") else msg_id
    try:
        caballo_id = int(raw_id)
    except (ValueError, TypeError):
        _enviar_pagina_caballos(
            session, msg_from, categoria, ids_elegidos, puesto_actual, puestos_totales, 0
        )
        enviar_mensaje(
            msg_from,
            f"⚠️ Selección no reconocida. Elige un número de la lista para el puesto *{label_actual}*.",
        )
        return True

    caballo: CaballoPrediccion | None = session.get(CaballoPrediccion, caballo_id)

    if caballo is None or caballo.categoria_id != categoria.id:
        _enviar_pagina_caballos(
            session, msg_from, categoria, ids_elegidos, puesto_actual, puestos_totales, 0
        )
        enviar_mensaje(
            msg_from,
            f"⚠️ Ese caballo no pertenece a la categoría activa. "
            f"Elige uno de la lista para el puesto *{label_actual}*.",
        )
        return True

    # ── Prevenir repetición de caballo (busca en los values del dict) ─────
    if caballo_id in ids_elegidos:
        _enviar_pagina_caballos(
            session, msg_from, categoria, ids_elegidos, puesto_actual, puestos_totales, 0
        )
        enviar_mensaje(
            msg_from,
            f"⚠️ Ya elegiste *{caballo.nombre_caballo}* en un puesto anterior. "
            f"Elige un caballo diferente para el puesto *{label_actual}*.",
        )
        return True

    # ── Registrar la elección en el buffer JSONB (llave = etiqueta de puesto) ─
    key_actual = _clave_buffer_para_indice(len(buf), puestos_totales)
    buf[key_actual] = caballo_id
    user.prediccion_actual = buf

    if len(buf) < puestos_totales:
        if not _categoria_debe_estar_abierta(session, msg_from, user, categoria.id):
            return True
        proximo_puesto = len(buf) + 1
        label_proximo  = _obtener_etiqueta_puesto(len(buf), puestos_totales)
        ids_elegidos   = list(buf.values())
        enviar_mensaje(
            msg_from,
            f"✅ Registrado *{label_actual}*: {caballo.nombre_caballo}\n"
            f"Ahora elige para el puesto *{label_proximo}*:",
        )
        _enviar_pagina_caballos(
            session, msg_from, categoria, ids_elegidos, proximo_puesto, puestos_totales, 0
        )
        return True

    # ── Secuencia completa: persistir PrediccionUsuario (upsert) ─────────
    _persist_prediccion_usuario_y_menu(
        session, msg_from, user, categoria, buf, puestos_totales
    )
    return True


# ---------------------------------------------------------------------------
# Helpers — también usados desde logic/menu.py
# ---------------------------------------------------------------------------

def enviar_caballos_categoria(
    msg_from: str,
    categoria: CategoriaPrediccion,
    caballos: list[CaballoPrediccion],
    puesto_label: str = "1°",
    page: int = 0,
) -> None:
    """
    Envía la lista de caballos disponibles para una elección.

    Estrategia de presentación:
      · ≤ _MAX_BOTONES caballos → botones de respuesta rápida (IDs planos)
      · > _MAX_BOTONES caballos → lista paginada (`enviar_lista_paginada`)
        con IDs 'caballo_{id}' para selección y 'page_{n}' para navegación.

    `page` sólo se aplica en el modo lista; en modo botón siempre muestra todo.
    """
    if len(caballos) <= _MAX_BOTONES:
        cuerpo = (
            f"🏇 Elige el caballo para el puesto *{puesto_label}*\n\n"
            f"*Categoría:* {categoria.nombre_categoria}"
        )
        enviar_botones(
            msg_from,
            cuerpo,
            [(str(c.id), c.nombre_caballo) for c in caballos],
        )
    else:
        enviar_lista_paginada(
            msg_from,
            categoria_nombre=categoria.nombre_categoria,
            puesto_label=puesto_label,
            items=[(c.id, c.nombre_caballo) for c in caballos],
            page=page,
        )


def _enviar_pagina_caballos(
    session: Any,
    msg_from: str,
    categoria: CategoriaPrediccion,
    ids_elegidos: list[int],
    puesto_num: int,
    puestos_totales: int,
    page: int = 0,
) -> None:
    """
    Consulta y envía la página `page` de caballos aún disponibles.

    El filtrado se ejecuta a nivel SQL para no traer filas innecesarias.
    """
    q = session.query(CaballoPrediccion).filter_by(categoria_id=categoria.id)
    if ids_elegidos:
        q = q.filter(CaballoPrediccion.id.not_in(ids_elegidos))
    caballos_disponibles = q.all()

    if caballos_disponibles:
        label = _obtener_etiqueta_puesto(puesto_num - 1, puestos_totales)
        enviar_caballos_categoria(msg_from, categoria, caballos_disponibles, label, page)


def _reenviar_caballos_filtrado(
    session: Any,
    msg_from: str,
    categoria: CategoriaPrediccion,
    ids_elegidos: list[int],
    puesto_num: int,
    puestos_totales: int,
) -> None:
    """Alias de compatibilidad — siempre envía la primera página."""
    _enviar_pagina_caballos(
        session, msg_from, categoria, ids_elegidos, puesto_num, puestos_totales, 0
    )


def _resumen_secuencia(
    session: Any,
    buf: dict[str, int],
    puestos_totales: int,
    categoria_id: int,
) -> list[str]:
    """Genera líneas legibles con el resumen de la predicción basada en el dict JSONB."""
    ordered_keys = keys_for(puestos_totales)
    lineas: list[str] = []
    for idx, key in enumerate(ordered_keys):
        caballo_id = buf.get(key)
        if caballo_id is None:
            continue
        caballo = session.get(CaballoPrediccion, caballo_id)
        nombre = caballo.nombre_caballo if caballo else f"ID {caballo_id}"
        label = _obtener_etiqueta_puesto(idx, puestos_totales)
        lineas.append(f"  {label}: *{nombre}*")
    return lineas
