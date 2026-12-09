"""
Módulo de ranking — caché distribuida en Redis + consulta optimizada.

Caché distribuida
-----------------
Se usa Redis como almacén de caché para que todos los workers Gunicorn y todos
los procesos RQ compartan el mismo valor cacheado. Una invalidación desde
cualquier proceso descarta la entrada para todos.

Clave: "ranking:top:<limite>"   Valor: JSON serializado de list[EntradaRanking]
Sin TTL: la invalidación se dispara por evento (veredicto o trivia finalizada).

Degradación elegante
--------------------
Si Redis no está disponible (network error, Redis caído), todas las operaciones
de caché se omiten silenciosamente y la consulta SQL se ejecuta igualmente.
El bot sigue funcionando; sólo pierde el beneficio del caché.
"""
from __future__ import annotations

import json
import logging
from typing import NamedTuple
from typing import Any

from sqlalchemy import func, select

from models import PuntosHistorico, Usuario

logger = logging.getLogger(__name__)

_MEDALLAS = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟"]
_CACHE_KEY_PREFIX = "ranking:top:"
_MSG_CACHE_KEY = "ranking:msg:top10"
_MSG_TTL_SECONDS = 300  # 5 minutos


class EntradaRanking(NamedTuple):
    """Datos de un usuario en la tabla del ranking."""
    posicion: int
    medalla: str
    nombre: str
    telefono: str
    puntos: int


def _ranking_order_by():
    """
    Orden global del ranking (mismo tuple en ``ORDER BY``, ``RANK()`` e índice).

    1. ``puntos_totales`` DESC
    2. ``merito_categoria`` DESC
    3. ``merito_trivia`` DESC
    4. ``Usuario.id`` ASC — desempate determinista cuando coinciden puntos y méritos
       (orden fijo por ID de registro, sin columnas extra ni timestamps).
    """
    return (
        Usuario.puntos_totales.desc(),
        Usuario.merito_categoria.desc(),
        Usuario.merito_trivia.desc(),
        Usuario.id.asc(),
    )


def _entrada_desde_cache(item: dict) -> EntradaRanking | None:
    """Evita fallos si Redis guardó JSON antiguo o incompleto."""
    try:
        return EntradaRanking(
            posicion=int(item["posicion"]),
            medalla=str(item["medalla"]),
            nombre=str(item["nombre"]),
            telefono=str(item["telefono"]),
            puntos=int(item["puntos"]),
        )
    except (KeyError, TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Helpers de caché Redis
# ---------------------------------------------------------------------------

def _redis():
    """Devuelve el cliente Redis. Importación diferida para evitar ciclos."""
    from services.queue_client import get_redis  # noqa: PLC0415
    return get_redis()


def invalidar_cache_ranking() -> None:
    """
    Borra todas las entradas de caché del ranking en Redis (datos + mensaje).

    Debe llamarse después del commit exitoso de la unidad de trabajo siempre que
    se inserten nuevos registros en `PuntosHistorico`:
      · `logic/admin._procesar_veredicto` (tipo PREDICCION)
      · `logic/trivia.handle_triv_flow`   (tipo TRIVIA)
    """
    try:
        r = _redis()
        keys = r.keys(f"{_CACHE_KEY_PREFIX}*".encode())
        keys.append(_MSG_CACHE_KEY.encode())
        r.delete(*keys)
    except Exception as exc:
        logger.warning("ranking.invalidar_cache_ranking: Redis error: %s", exc)


def obtener_top(session: Any, limite: int = 10) -> list[EntradaRanking]:
    """
    Devuelve los *limite* usuarios con mayor puntuación total.

    Usa la columna denormalizada `puntos_totales` — un simple
    ORDER BY sobre un índice descendente. Sin JOIN, sin GROUP BY.

    1. Intenta leer de Redis (O(1)).
    2. Si no hay caché, ejecuta la consulta directa.
    3. Serializa el resultado a JSON y lo guarda en Redis.
    """
    cache_key = f"{_CACHE_KEY_PREFIX}{limite}".encode()

    # ── 1. Intentar leer caché ───────────────────────────────────────────
    try:
        cached = _redis().get(cache_key)
        if cached is not None:
            raw = json.loads(cached.decode("utf-8"))
            filas_cache: list[EntradaRanking] = []
            for item in raw:
                e = _entrada_desde_cache(item)
                if e is not None:
                    filas_cache.append(e)
            if filas_cache:
                return filas_cache
    except Exception as exc:
        logger.warning("ranking.obtener_top: Redis read error (cache miss): %s", exc)

    # ── 2. Consulta directa sobre columna denormalizada ──────────────────
    orden = _ranking_order_by()  # mismo criterio que RANK en obtener_posicion_usuario
    filas = (
        session.query(Usuario)
        .filter(Usuario.puntos_totales > 0)
        .order_by(*orden)
        .limit(limite)
        .all()
    )

    resultado: list[EntradaRanking] = [
        EntradaRanking(
            posicion=i + 1,
            medalla=_MEDALLAS[i] if i < len(_MEDALLAS) else f"{i + 1}.",
            nombre=u.nombre or u.telefono,
            telefono=u.telefono,
            puntos=u.puntos_totales,
        )
        for i, u in enumerate(filas)
    ]

    # ── 3. Guardar en caché ──────────────────────────────────────────────
    try:
        _redis().setex(
            cache_key,
            120,  # TTL de 2 minutos como respaldo
            json.dumps([e._asdict() for e in resultado]),
        )
    except Exception as exc:
        logger.warning("ranking.obtener_top: Redis write error (cache set): %s", exc)

    return resultado


def _obtener_bloque_top10(session: Any) -> tuple[str, list[EntradaRanking]]:
    """
    Devuelve (bloque_texto, entradas) del Top 10.

    El bloque de texto se cachea en Redis con TTL de 5 min para evitar
    reconstruirlo en cada consulta. Es compartido por todos los usuarios;
    la parte personalizada (posición propia) se añade fuera.
    """
    # ── Intentar leer del caché de mensaje ────────────────────────────
    try:
        r = _redis()
        cached = r.get(_MSG_CACHE_KEY.encode())
        if cached is not None:
            data = json.loads(cached.decode("utf-8"))
            entradas = [
                x for x in (_entrada_desde_cache(e) for e in data.get("entradas", []))
                if x is not None
            ]
            bloque = data.get("bloque")
            if isinstance(bloque, str) and entradas:
                return bloque, entradas
    except Exception as exc:
        logger.warning("ranking._obtener_bloque_top10: Redis read error: %s", exc)

    # ── Generar desde DB ──────────────────────────────────────────────
    entradas = obtener_top(session, limite=10)

    if not entradas:
        bloque = (
            "🏆 *RANKING GLOBAL DE LA FERIA* 🏆\n\n"
            "Aún no hay puntos registrados. ¡Sé el primero!"
        )
    else:
        lineas = ["🏆 *RANKING GLOBAL DE LA FERIA* 🏆\n"]
        for e in entradas:
            lineas.append(f"{e.medalla} {e.nombre} — *{e.puntos} pts*")
        bloque = "\n".join(lineas)

    # ── Guardar en caché con TTL ──────────────────────────────────────
    try:
        payload = json.dumps({
            "bloque": bloque,
            "entradas": [e._asdict() for e in entradas],
        })
        _redis().setex(_MSG_CACHE_KEY.encode(), _MSG_TTL_SECONDS, payload)
    except Exception as exc:
        logger.warning("ranking._obtener_bloque_top10: Redis write error: %s", exc)

    return bloque, entradas


def generar_mensaje_ranking(session: Any, user: "Usuario") -> str:
    """
    Devuelve el texto listo para enviar por WhatsApp con el Top 10 global
    y la posición del usuario si no aparece en la lista.

    Capas de caché:
      1. obtener_top()          → Redis sin TTL (invalidación por evento)
      2. _obtener_bloque_top10()→ Redis con TTL 5 min (string formateado)

    Optimización: si el usuario ya está en el Top 10, se omite la query
    de RANK porque ya la conocemos por su índice dentro del resultado.

    Sin puntos (puntos_totales <= 0): posición *N/A* (no se usa RANK).
    """
    bloque, entradas = _obtener_bloque_top10(session)

    def _linea_posicion() -> str:
        if user.puntos_totales <= 0:
            return f"📍 *Tu posición:* N/D — *{user.puntos_totales} pts*"
        for e in entradas:
            if e.telefono == user.telefono:
                return f"📍 *Tu posición:* {e.posicion}° — *{user.puntos_totales} pts*"
        mi_pos = obtener_posicion_usuario(session, user.id)
        if mi_pos is not None:
            return f"📍 *Tu posición:* {mi_pos.posicion}° — *{mi_pos.puntos} pts*"
        return f"📍 *Tu posición:* N/D — *{user.puntos_totales} pts*"

    return f"{bloque}\n\n{_linea_posicion()}"


def obtener_posicion_usuario(session: Any, user_id: int) -> EntradaRanking | None:
    """
    Posición global vía ``RANK() OVER (ORDER BY …)`` en PostgreSQL.

    El ``ORDER BY`` del window es el mismo tuple que ``obtener_top`` (única
    fuente: ``_ranking_order_by()``) para que Top 10 y posición coincidan.

    No invocar si puntos_totales <= 0 (usar N/A en UI).
    """
    user: Usuario | None = session.get(Usuario, user_id)
    if user is None or user.puntos_totales <= 0:
        return None

    orden = _ranking_order_by()
    rank_col = func.rank().over(order_by=orden).label("rank_pos")
    subq = select(Usuario.id, rank_col).subquery()

    posicion = session.execute(
        select(subq.c.rank_pos).where(subq.c.id == user_id)
    ).scalar_one_or_none()

    if posicion is None:
        return None

    posicion = int(posicion)
    medalla = _MEDALLAS[posicion - 1] if posicion <= len(_MEDALLAS) else f"{posicion}."

    return EntradaRanking(
        posicion=posicion,
        medalla=medalla,
        nombre=user.nombre or user.telefono,
        telefono=user.telefono,
        puntos=user.puntos_totales,
    )


def obtener_puntos_consolidados(session: Any, usuario_id: int) -> int:
    """Suma total de puntos históricos de un usuario desde PuntosHistorico."""
    from sqlalchemy import func as sql_func

    result = session.query(
        sql_func.coalesce(sql_func.sum(PuntosHistorico.puntos), 0)
    ).filter(
        PuntosHistorico.usuario_id == usuario_id
    ).scalar()
    return int(result or 0)
