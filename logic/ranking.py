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
from typing import NamedTuple

from sqlalchemy import func

from models import PuntosHistorico, Usuario, db

_MEDALLAS = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟"]
_CACHE_KEY_PREFIX = "ranking:top:"


class EntradaRanking(NamedTuple):
    """Datos de un usuario en la tabla del ranking."""
    posicion: int
    medalla: str
    nombre: str
    telefono: str
    puntos: int


# ---------------------------------------------------------------------------
# Helpers de caché Redis
# ---------------------------------------------------------------------------

def _redis():
    """Devuelve el cliente Redis. Importación diferida para evitar ciclos."""
    from services.queue_client import get_redis  # noqa: PLC0415
    return get_redis()


def invalidar_cache_ranking() -> None:
    """
    Borra todas las entradas de caché del ranking en Redis.

    Debe llamarse después de un `db.session.commit()` exitoso siempre que
    se inserten nuevos registros en `PuntosHistorico`:
      · `logic/admin._procesar_veredicto` (tipo PREDICCION)
      · `logic/trivia.handle_triv_flow`   (tipo TRIVIA)
    """
    try:
        r = _redis()
        keys = r.keys(f"{_CACHE_KEY_PREFIX}*".encode())
        if keys:
            r.delete(*keys)
    except Exception as exc:
        print(f"ranking.invalidar_cache_ranking: Redis error: {exc}", flush=True)


def obtener_top(limite: int = 5) -> list[EntradaRanking]:
    """
    Devuelve los *limite* usuarios con mayor puntuación total.

    1. Intenta leer de Redis (O(1)).
    2. Si no hay caché, ejecuta la consulta SQL con JOIN + GROUP BY.
    3. Serializa el resultado a JSON y lo guarda en Redis.

    Query — una sola consulta con JOIN + GROUP BY (sin N+1)
    --------------------------------------------------------
        SELECT usuario.*, COALESCE(SUM(puntos_historico.puntos), 0) AS total
        FROM usuario
        LEFT OUTER JOIN puntos_historico ON usuario.id = puntos_historico.usuario_id
        GROUP BY usuario.id
        HAVING COALESCE(SUM(puntos_historico.puntos), 0) > 0
        ORDER BY total DESC
        LIMIT :limite
    """
    cache_key = f"{_CACHE_KEY_PREFIX}{limite}".encode()

    # ── 1. Intentar leer caché ───────────────────────────────────────────────
    try:
        cached = _redis().get(cache_key)
        if cached is not None:
            raw = json.loads(cached.decode("utf-8"))
            return [EntradaRanking(**item) for item in raw]
    except Exception as exc:
        print(f"ranking.obtener_top: Redis read error (cache miss): {exc}", flush=True)

    # ── 2. Consulta SQL ──────────────────────────────────────────────────────
    total_col = func.coalesce(func.sum(PuntosHistorico.puntos), 0).label("total")

    filas = (
        db.session.query(Usuario, total_col)
        .outerjoin(PuntosHistorico, Usuario.id == PuntosHistorico.usuario_id)
        .group_by(Usuario.id)
        .having(total_col > 0)
        .order_by(total_col.desc())
        .limit(limite)
        .all()
    )

    resultado: list[EntradaRanking] = [
        EntradaRanking(
            posicion=i + 1,
            medalla=_MEDALLAS[i] if i < len(_MEDALLAS) else f"{i + 1}.",
            nombre=u.nombre or u.telefono,
            telefono=u.telefono,
            puntos=int(total),
        )
        for i, (u, total) in enumerate(filas)
    ]

    # ── 3. Guardar en caché ──────────────────────────────────────────────────
    try:
        _redis().set(cache_key, json.dumps([e._asdict() for e in resultado]))
    except Exception as exc:
        print(f"ranking.obtener_top: Redis write error (cache set): {exc}", flush=True)

    return resultado
