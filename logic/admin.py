from __future__ import annotations

import re
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError
from sqlalchemy import func

from models import (
    CaballoPrediccion,
    CategoriaPrediccion,
    EstadoGlobal,
    PrediccionUsuario,
    PreguntaTrivia,
    PuntosHistorico,
    Usuario,
)
from logic.prediccion import _obtener_etiqueta_puesto
from logic.ranking import invalidar_cache_ranking
from services.whatsapp import enviar_mensaje
from utils.exceptions import DomainError

_ACTIVA   = "✅"
_INACTIVA = "⛔"
_MEDALLAS = ["🥇", "🥈", "🥉"]

# Emojis del ciclo de vida de las categorías
_ESTADO_ICONO: dict[str, str] = {
    "PREPARADA":  "🟡",
    "ABIERTA":    "🟢",
    "CERRADA":    "🔴",
    "EN_PROCESO": "⏳",
    "PROCESADA":  "🏁",
}

# Escalas por defecto — se aplican al crear categorías sin puntos_config explícito.
_DEFAULT_REGULAR: list[int] = [50, 40, 30, 20, 10]
# Gran Campeonato nuevo (7 puestos) y categorías legacy con 6.
_DEFAULT_GRAN_CAMPEONATO_7: list[int] = [50, 40, 30, 20, 10, 10, 10]
_DEFAULT_LEGACY_CAMPEONATO_6: list[int] = [50, 40, 30, 20, 10, 10]


def _escala_default(puestos: int) -> list[int]:
    """Devuelve la escala de puntos por defecto según la cantidad de puestos."""
    if puestos == 5:
        return list(_DEFAULT_REGULAR)
    if puestos == 7:
        return list(_DEFAULT_GRAN_CAMPEONATO_7)
    if puestos == 6:
        return list(_DEFAULT_LEGACY_CAMPEONATO_6)
    return [1] * puestos


def _escala_for(categoria: "CategoriaPrediccion") -> list[int]:
    """Resuelve la escala de puntos efectiva para una categoría.

    Prioridad:
      1. categoria.puntos_config (JSONB)  — configurado por el admin.
      2. Escala por defecto según puestos_a_premiar.
      3. Emergencia: [1, 1, …] si todo falla.
    """
    puestos = categoria.puestos_a_premiar or 5
    cfg = categoria.puntos_config

    if isinstance(cfg, list) and len(cfg) == puestos:
        try:
            return [int(x) for x in cfg]
        except (ValueError, TypeError):
            pass

    default = _escala_default(puestos)
    if len(default) == puestos:
        return default

    return [1] * puestos

# ---------------------------------------------------------------------------
# Patrones regex compilados (insensibles a mayúsculas).
# ---------------------------------------------------------------------------
_RE_ACT_CAT    = re.compile(r"^admin\s+activar\s+categoria\s+(\d+)\s*$",    re.IGNORECASE)
_RE_ACT_PREG   = re.compile(r"^admin\s+activar\s+pregunta\s+(\d+)\s*$",     re.IGNORECASE)
_RE_DESACT_PREG = re.compile(r"^admin\s+desactivar\s+pregunta\s+(\d+)\s*$", re.IGNORECASE)
_RE_CERRAR_CAT = re.compile(r"^admin\s+cerrar\s+(\d+)\s*$",                 re.IGNORECASE)
_RE_ABRIR      = re.compile(r"^admin\s+abrir(?:\s+(regular|especial))?\s*$", re.IGNORECASE)
# "admin crear <nombre con espacios> <cantidad_entera>"
_RE_CREAR_CAT  = re.compile(r"^admin\s+crear\s+(.+?)\s+(\d+)\s*$",          re.IGNORECASE)
# "admin puntos <id_categoria> <n1> <n2> <n3> ..."
_RE_PUNTOS_CAT = re.compile(r"^admin\s+puntos\s+(\d+)\s+([\d\s]+)$",        re.IGNORECASE)
_RE_ANULAR_CAT = re.compile(r"^admin\s+anular\s+(\d+)\s*$",                re.IGNORECASE)
_RE_LISTAR_EJEMPLARES = re.compile(
    r"^admin\s+listar\s+ejemplares\s+(\d+)\s*$", re.IGNORECASE
)


class AdminCommandName(StrEnum):
    ACTIVAR_CATEGORIA = "activar_categoria"
    ACTIVAR_PREGUNTA = "activar_pregunta"
    DESACTIVAR_PREGUNTA = "desactivar_pregunta"
    CERRAR_CATEGORIA = "cerrar_categoria"
    ABRIR = "abrir"
    CREAR_CATEGORIA = "crear_categoria"
    CONFIGURAR_PUNTOS = "configurar_puntos"
    ANULAR_VEREDICTO = "anular_veredicto"
    LISTAR_EJEMPLARES = "listar_ejemplares"
    LISTAR_CATEGORIAS = "listar_categorias"
    LISTAR_PREGUNTAS = "listar_preguntas"
    ESTADISTICAS = "estadisticas"
    VEREDICTO = "veredicto"
    VEREDICTO_AYUDA = "veredicto_ayuda"
    AYUDA = "ayuda"


class AdminCommand(BaseModel):
    """Comando admin ya parseado y validado sin tocar la base de datos."""

    model_config = ConfigDict(extra="forbid")

    name: AdminCommandName
    categoria_id: StrictInt | None = Field(default=None, ge=1)
    pregunta_id: StrictInt | None = Field(default=None, ge=1)
    nombre: str | None = None
    cantidad: StrictInt | None = Field(default=None, ge=1, le=99)
    puntos: list[StrictInt] | None = None
    veredicto: list[StrictInt] | None = None
    tipo: Literal["regular", "especial"] | None = None


def _parse_positive_int(raw: str, field: str) -> int:
    if not raw.isdecimal():
        raise DomainError(f"⚠️ `{field}` debe ser un entero positivo.")
    value = int(raw)
    if value <= 0:
        raise DomainError(f"⚠️ `{field}` debe ser mayor que 0.")
    return value


def _parse_non_negative_int(raw: str, field: str) -> int:
    if not raw.isdecimal():
        raise DomainError(f"⚠️ `{field}` debe ser un entero no negativo.")
    return int(raw)


def _strict_command(**values: Any) -> AdminCommand:
    try:
        return AdminCommand.model_validate(values, strict=True)
    except ValidationError as exc:
        first = exc.errors()[0] if exc.errors() else {}
        loc = ".".join(str(x) for x in first.get("loc", ()))
        msg = first.get("msg", "parámetros inválidos")
        detail = f"{loc}: {msg}" if loc else msg
        raise DomainError(f"⚠️ Comando admin inválido: {detail}") from exc


def _split_ints(raw: str, *, field: str, allow_zero: bool) -> list[int]:
    valores: list[int] = []
    for token in raw.split():
        value = (
            _parse_non_negative_int(token, field)
            if allow_zero
            else _parse_positive_int(token, field)
        )
        valores.append(value)
    if not valores:
        raise DomainError(f"⚠️ `{field}` requiere al menos un valor entero.")
    return valores


def parse_admin_command(raw: str) -> AdminCommand | None:
    """
    Parsea y valida un comando admin sin usar sesión ni consultar BD.

    Retorna ``None`` si el texto no empieza con la palabra exacta ``admin``.
    Los comandos no reconocidos se normalizan a ``AYUDA`` para preservar el
    comportamiento histórico.
    """
    text = (raw or "").strip()
    tokens = text.split()
    if not tokens or tokens[0].lower() != "admin":
        return None

    m = _RE_ACT_CAT.match(text)
    if m:
        return _strict_command(
            name=AdminCommandName.ACTIVAR_CATEGORIA,
            categoria_id=_parse_positive_int(m.group(1), "categoria_id"),
        )

    m = _RE_ACT_PREG.match(text)
    if m:
        return _strict_command(
            name=AdminCommandName.ACTIVAR_PREGUNTA,
            pregunta_id=_parse_positive_int(m.group(1), "pregunta_id"),
        )

    m = _RE_DESACT_PREG.match(text)
    if m:
        return _strict_command(
            name=AdminCommandName.DESACTIVAR_PREGUNTA,
            pregunta_id=_parse_positive_int(m.group(1), "pregunta_id"),
        )

    m = _RE_CERRAR_CAT.match(text)
    if m:
        return _strict_command(
            name=AdminCommandName.CERRAR_CATEGORIA,
            categoria_id=_parse_positive_int(m.group(1), "categoria_id"),
        )

    m = _RE_CREAR_CAT.match(text)
    if m:
        return _strict_command(
            name=AdminCommandName.CREAR_CATEGORIA,
            nombre=m.group(1).strip(),
            cantidad=_parse_positive_int(m.group(2), "cantidad"),
        )

    m = _RE_PUNTOS_CAT.match(text)
    if m:
        return _strict_command(
            name=AdminCommandName.CONFIGURAR_PUNTOS,
            categoria_id=_parse_positive_int(m.group(1), "categoria_id"),
            puntos=_split_ints(m.group(2), field="puntos", allow_zero=True),
        )

    m = _RE_ANULAR_CAT.match(text)
    if m:
        return _strict_command(
            name=AdminCommandName.ANULAR_VEREDICTO,
            categoria_id=_parse_positive_int(m.group(1), "categoria_id"),
        )

    m = _RE_LISTAR_EJEMPLARES.match(text)
    if m:
        return _strict_command(
            name=AdminCommandName.LISTAR_EJEMPLARES,
            categoria_id=_parse_positive_int(m.group(1), "categoria_id"),
        )

    m = _RE_ABRIR.match(text)
    if m:
        return _strict_command(
            name=AdminCommandName.ABRIR,
            tipo=(m.group(1) or "regular").lower(),
        )

    m = re.match(r"^admin\s+veredicto\s+([\d\s]+)$", text, re.IGNORECASE)
    if m:
        return _strict_command(
            name=AdminCommandName.VEREDICTO,
            veredicto=_split_ints(m.group(1), field="veredicto", allow_zero=True),
        )

    subcmd = " ".join(t.lower() for t in tokens[1:])
    if subcmd == "listar categorias":
        return _strict_command(name=AdminCommandName.LISTAR_CATEGORIAS)
    if subcmd == "listar preguntas":
        return _strict_command(name=AdminCommandName.LISTAR_PREGUNTAS)
    if subcmd in ("estadisticas", "estadísticas"):
        return _strict_command(name=AdminCommandName.ESTADISTICAS)
    if subcmd == "veredicto":
        return _strict_command(name=AdminCommandName.VEREDICTO_AYUDA)
    return _strict_command(name=AdminCommandName.AYUDA)


# ---------------------------------------------------------------------------
# Punto de entrada
# ---------------------------------------------------------------------------

def handle_admin_command(
    session: Any,
    msg_from: str,
    command: AdminCommand,
) -> bool:
    """Despacha un comando admin ya parseado/validado sin re-parsear strings."""
    if command.name == AdminCommandName.ACTIVAR_CATEGORIA:
        return _activar_categoria(session, msg_from, command.categoria_id or 0)
    if command.name == AdminCommandName.ACTIVAR_PREGUNTA:
        return _activar_pregunta(session, msg_from, command.pregunta_id or 0)
    if command.name == AdminCommandName.DESACTIVAR_PREGUNTA:
        return _desactivar_pregunta(session, msg_from, command.pregunta_id or 0)
    if command.name == AdminCommandName.CERRAR_CATEGORIA:
        return _cerrar_categoria(session, msg_from, command.categoria_id or 0)
    if command.name == AdminCommandName.CREAR_CATEGORIA:
        return _crear_categoria(
            session, msg_from, command.nombre or "", command.cantidad or 0
        )
    if command.name == AdminCommandName.CONFIGURAR_PUNTOS:
        return _configurar_puntos(
            session, msg_from, command.categoria_id or 0, command.puntos or []
        )
    if command.name == AdminCommandName.ANULAR_VEREDICTO:
        return _anular_veredicto(session, msg_from, command.categoria_id or 0)
    if command.name == AdminCommandName.LISTAR_EJEMPLARES:
        return _listar_ejemplares(session, msg_from, command.categoria_id or 0)
    if command.name == AdminCommandName.LISTAR_CATEGORIAS:
        return _listar_categorias(session, msg_from)
    if command.name == AdminCommandName.LISTAR_PREGUNTAS:
        return _listar_preguntas(session, msg_from)
    if command.name == AdminCommandName.ESTADISTICAS:
        return _estadisticas(session, msg_from)
    if command.name == AdminCommandName.ABRIR:
        return _abrir_predicciones(session, msg_from, command.tipo or "regular")
    if command.name == AdminCommandName.VEREDICTO:
        return _procesar_veredicto(session, msg_from, command.veredicto or [])

    if command.name == AdminCommandName.VEREDICTO_AYUDA:
        enviar_mensaje(
            msg_from,
            "⚠️ Indica los números de paleta ganadores en orden (uno por puesto).\n"
            "Uso: `admin veredicto <n1> <n2> <n3> …`\n"
            "Ejemplo: `admin veredicto 5 2 8 1 3`\n"
            "_Usa *0* en una posición si ese puesto queda desierto (no otorga puntos)._"
            "\n\n_Nota: la categoría debe estar en estado CERRADA._",
        )
        return True

    return _ayuda(msg_from)


# ---------------------------------------------------------------------------
# Gestión de categorías
# ---------------------------------------------------------------------------

def _listar_categorias(session: Any, msg_from: str) -> bool:
    cats = session.query(CategoriaPrediccion).order_by(CategoriaPrediccion.id).all()
    if not cats:
        enviar_mensaje(msg_from, "📋 No hay categorías registradas.\nUsa `admin crear <nombre> <cantidad>`.")
        return True

    lineas = ["📋 *Categorías de Predicción:*\n"]
    for c in cats:
        icono = _ESTADO_ICONO.get(c.estado, "⚪")
        n_caballos = session.query(CaballoPrediccion).filter_by(categoria_id=c.id).count()
        puestos = c.puestos_a_premiar or 5
        tipo_txt = "Gran Campeonato" if puestos in (6, 7) else "Regular"
        escala = _escala_for(c)
        escala_txt = ",".join(str(p) for p in escala)
        lineas.append(
            f"{icono} *[{c.id}]* {c.nombre_categoria}"
            f"  _[{c.estado}]_  _{n_caballos} caballos_  _{tipo_txt}_"
            f"  _pts:[{escala_txt}]_"
        )

    enviar_mensaje(msg_from, "\n".join(lineas))
    return True


def _listar_ejemplares(session: Any, msg_from: str, categoria_id: int) -> bool:
    """
    Lista IDs y nombres de ``CaballoPrediccion`` de una categoría
    (útil para verificar paletas antes del veredicto).
    """
    cat = session.get(CategoriaPrediccion, categoria_id)
    if not cat:
        enviar_mensaje(
            msg_from,
            f"⚠️ No existe ninguna categoría con ID *{categoria_id}*.\n"
            "Usa `admin listar categorias` para ver las disponibles.",
        )
        return True

    caballos = (
        session.query(CaballoPrediccion)
        .filter_by(categoria_id=categoria_id)
        .order_by(CaballoPrediccion.id.asc())
        .all()
    )
    lineas: list[str] = [f"Ejemplares en [{categoria_id}]:"]
    for c in caballos:
        lineas.append(f"ID: {c.id} - {c.nombre_caballo}")
    if len(lineas) == 1:
        lineas.append("_No hay ejemplares registrados en esta categoría._")
    enviar_mensaje(msg_from, "\n".join(lineas))
    return True


def _crear_categoria(session: Any, msg_from: str, nombre: str, cantidad: int) -> bool:
    """Crea una categoría con sus caballos. Detecta el tipo por el nombre."""
    if cantidad < 1 or cantidad > 99:
        raise DomainError(
            "⚠️ La cantidad de caballos debe estar entre 1 y 99.",
        )

    puestos = 7 if "campeonato" in nombre.lower() else 5
    tipo_txt = (
        "Gran Campeonato (7 puestos)"
        if puestos == 7
        else "Regular (5 puestos)"
    )

    escala = _escala_default(puestos)

    cat = CategoriaPrediccion(
        nombre_categoria=nombre,
        activa=False,
        estado="PREPARADA",
        puestos_a_premiar=puestos,
        puntos_config=escala,
    )
    session.add(cat)
    session.flush()

    for i in range(1, cantidad + 1):
        session.add(CaballoPrediccion(
            categoria_id=cat.id,
            nombre_caballo=f"Ejemplar #{i}",
        ))

    escala_txt = " | ".join(f"{p} pts" for p in escala)
    enviar_mensaje(
        msg_from,
        f"✅ *Categoría creada exitosamente*\n\n"
        f"🏷️ Nombre:  *{nombre}*\n"
        f"🆔 ID:      *{cat.id}*\n"
        f"📋 Tipo:    _{tipo_txt}_\n"
        f"🐎 Caballos: {cantidad} (Ejemplar #1 … Ejemplar #{cantidad})\n"
        f"🎯 Puntos:  {escala_txt}\n\n"
        f"Personaliza los puntos: `admin puntos {cat.id} "
        f"{' '.join(str(p) for p in escala)}`\n"
        f"Actívala con: `admin activar categoria {cat.id}`",
    )
    return True


def _activar_categoria(session: Any, msg_from: str, cat_id: int) -> bool:
    """Abre una categoría para recibir predicciones (estado → ABIERTA)."""
    cat = session.get(CategoriaPrediccion, cat_id)
    if not cat:
        raise DomainError(f"⚠️ No existe ninguna categoría con ID *{cat_id}*.")

    # Desactiva todas; sólo la elegida queda activa.
    session.query(CategoriaPrediccion).update(
        {"activa": False}, synchronize_session="fetch"
    )
    cat.activa = True
    cat.estado = "ABIERTA"

    puestos = cat.puestos_a_premiar or 5
    tipo_txt = "Gran Campeonato" if puestos in (6, 7) else "Regular"
    enviar_mensaje(
        msg_from,
        f"🟢 Categoría *[{cat.id}] {cat.nombre_categoria}* → estado *ABIERTA*.\n"
        f"Tipo: _{tipo_txt}_ · Puestos a predecir: *{puestos}*\n\n"
        "Los usuarios ya pueden realizar sus predicciones.",
    )
    return True


def _cerrar_categoria(session: Any, msg_from: str, cat_id: int) -> bool:
    """Cierra las predicciones de una categoría (estado → CERRADA)."""
    cat = session.get(CategoriaPrediccion, cat_id)
    if not cat:
        raise DomainError(f"⚠️ No existe ninguna categoría con ID *{cat_id}*.")

    if cat.estado != "ABIERTA":
        raise DomainError(
            f"⚠️ La categoría *{cat.nombre_categoria}* está en estado *{cat.estado}*.\n"
            "Sólo se pueden cerrar categorías en estado ABIERTA.",
        )

    cat.estado = "CERRADA"
    cat.activa = False

    puestos = cat.puestos_a_premiar or 5
    enviar_mensaje(
        msg_from,
        f"🔴 Categoría *[{cat.id}] {cat.nombre_categoria}* → estado *CERRADA*.\n"
        "Ya no se aceptan predicciones. Ejecuta el veredicto con:\n"
        f"`admin veredicto <n1> <n2> … <n{puestos}>`",
    )
    return True


def _configurar_puntos(
    session: Any, msg_from: str, cat_id: int, nueva_escala: list[int]
) -> bool:
    """Permite al admin personalizar la escala de puntos de una categoría.

    Uso: `admin puntos <id> <n1> <n2> … <nN>`
    La cantidad de valores debe coincidir con `puestos_a_premiar`.
    Solo se permite en estados PREPARADA o CERRADA (antes del veredicto).
    """
    cat = session.get(CategoriaPrediccion, cat_id)
    if not cat:
        raise DomainError(f"⚠️ No existe ninguna categoría con ID *{cat_id}*.")

    if cat.estado in ("EN_PROCESO", "PROCESADA"):
        raise DomainError(
            f"⚠️ La categoría *{cat.nombre_categoria}* está en estado *{cat.estado}*.\n"
            "No se puede modificar la escala de puntos.",
        )

    puestos = cat.puestos_a_premiar or 5
    if len(nueva_escala) != puestos:
        raise DomainError(
            f"⚠️ Esta categoría tiene *{puestos}* puestos, "
            f"pero enviaste *{len(nueva_escala)}* valores.\n"
            f"Ejemplo: `admin puntos {cat_id} {' '.join(['10'] * puestos)}`",
        )

    if any(p < 0 for p in nueva_escala):
        raise DomainError("⚠️ Los puntos no pueden ser negativos.")

    cat.puntos_config = nueva_escala

    escala_txt = " | ".join(f"{p} pts" for p in nueva_escala)
    enviar_mensaje(
        msg_from,
        f"✅ Escala de puntos actualizada para *[{cat.id}] {cat.nombre_categoria}*:\n"
        f"🎯 {escala_txt}",
    )
    return True


# ---------------------------------------------------------------------------
# Veredicto dinámico con auditoría e idempotencia
# ---------------------------------------------------------------------------

def _label_puesto(idx: int, puestos_totales: int) -> str:
    """Etiqueta legible para el índice 0-based de un puesto (alineado con predicción)."""
    return _obtener_etiqueta_puesto(idx, puestos_totales)


def _procesar_veredicto(session: Any, msg_from: str, lista_ganadores: list[int]) -> bool:
    """
    Punto de entrada del comando `admin veredicto`.

    Se limita a validar la entrada del admin y delegar al motor de
    calificación `procesar_calificacion_categoria`.
    """
    # ── 1. Categoría en estado CERRADA ───────────────────────────────────
    categoria: CategoriaPrediccion | None = (
        session.query(CategoriaPrediccion).filter_by(estado="CERRADA").first()
    )
    if categoria is None:
        raise DomainError(
            "⚠️ No hay ninguna categoría en estado *CERRADA*.\n\n"
            "Flujo correcto:\n"
            "  1️⃣ `admin activar categoria <id>` → ABIERTA\n"
            "  2️⃣ `admin cerrar <id>` → CERRADA\n"
            "  3️⃣ `admin veredicto <n1> <n2> …` → PROCESADA",
        )

    puestos_totales = categoria.puestos_a_premiar or 5

    # ── 2. Idempotencia ──────────────────────────────────────────────────
    if session.query(PuntosHistorico).filter_by(
        categoria_id=categoria.id, tipo="PREDICCION"
    ).first():
        raise DomainError(
            f"⚠️ El veredicto para *'{categoria.nombre_categoria}'* ya fue procesado.\n"
            "Los registros de auditoría existen en PuntosHistorico.",
        )

    # ── 3. Validación semántica sobre enteros ya parseados por AdminCommand ─
    if len(lista_ganadores) != puestos_totales:
        raise DomainError(
            "⚠️ El veredicto requiere exactamente "
            f"*{puestos_totales}* parámetros (uno por puesto a premiar).\n"
            f"Recibidos: *{len(lista_ganadores)}*.\n\n"
            f"Ejemplo: `admin veredicto {' '.join(['1'] * puestos_totales)}`\n"
            "_Usa 0 en una posición para puesto desierto._",
        )

    # ── 4. Unicidad de paletas (0 = desierto, puede repetirse) ─────────────
    vistos: set[int] = set()
    duplicados: list[int] = []
    for n in lista_ganadores:
        if n == 0:
            continue
        if n in vistos:
            duplicados.append(n)
        vistos.add(n)
    if duplicados:
        raise DomainError(
            f"⚠️ Números de paleta duplicados: *{duplicados}*\n"
            "Cada paleta distinta de 0 debe aparecer una sola vez.",
        )

    # ── 5. Resolver paletas → IDs de caballo (0 se pasa como puesto desierto)
    invalidos: list[str] = []
    veredicto_csv_ids: list[str] = []
    for num in lista_ganadores:
        if num == 0:
            veredicto_csv_ids.append("0")
            continue
        nombre = f"Ejemplar #{num}"
        caballo = session.query(CaballoPrediccion).filter_by(
            nombre_caballo=nombre, categoria_id=categoria.id
        ).first()
        if not caballo:
            invalidos.append(nombre)
        else:
            veredicto_csv_ids.append(str(caballo.id))

    if invalidos:
        raise DomainError(
            "⚠️ Los siguientes ejemplares no existen en la categoría "
            f"*'{categoria.nombre_categoria}'*:\n"
            + "\n".join(f"  · {n}" for n in invalidos)
            + "\n\nVerifica con `admin listar categorias`.",
        )

    veredicto_csv = ",".join(veredicto_csv_ids)
    categoria_id = int(categoria.id)
    categoria_nombre = categoria.nombre_categoria
    categoria.estado = "EN_PROCESO"
    categoria.activa = False

    def _enqueue_veredicto() -> None:
        from services.queue_client import get_heavy_queue
        from services.tasks import procesar_veredicto_pesado

        get_heavy_queue().enqueue(
            procesar_veredicto_pesado,
            categoria_id,
            veredicto_csv,
            msg_from,
        )

    session.info.setdefault("after_commit_jobs", []).append(_enqueue_veredicto)

    enviar_mensaje(
        msg_from,
        f"⏳ Veredicto recibido para *'{categoria_nombre}'*.\n\n"
        "La calificación masiva fue enviada a la cola `calculos_pesados`.\n"
        "Te avisaré cuando termine y la categoría quede PROCESADA.",
    )
    return True


# ---------------------------------------------------------------------------
# Motor de calificación — Acierto Exacto
# ---------------------------------------------------------------------------

_BATCH_SIZE = 500


def revertir_puntos_prediccion_categoria(session: Any, categoria_id: int) -> int:
    """
    Elimina todos los ``PuntosHistorico`` tipo PREDICCION de la categoría y
    revierte ``puntos_totales`` / ``merito_categoria`` en ``Usuario``.

    No cambia el estado de la categoría ni envía mensajes (reintentos RQ /
    limpieza antes de recalcular). Devuelve la cantidad de filas eliminadas.
    """
    registros = (
        session.query(PuntosHistorico)
        .filter_by(categoria_id=categoria_id, tipo="PREDICCION")
        .all()
    )
    if not registros:
        return 0

    puntos_por_usuario: dict[int, int] = {}
    for reg in registros:
        puntos_por_usuario[reg.usuario_id] = (
            puntos_por_usuario.get(reg.usuario_id, 0) + reg.puntos
        )

    for uid, puntos_a_restar in puntos_por_usuario.items():
        session.query(Usuario).filter_by(id=uid).update(
            {
                "puntos_totales": func.greatest(
                    Usuario.puntos_totales - puntos_a_restar, 0
                ),
                "merito_categoria": 0,
            },
            synchronize_session=False,
        )

    session.query(PuntosHistorico).filter_by(
        categoria_id=categoria_id, tipo="PREDICCION"
    ).delete(synchronize_session=False)

    invalidar_cache_ranking()
    return len(registros)


def procesar_calificacion_categoria(
    session: Any,
    categoria_id: int,
    veredicto_csv: str,
) -> dict:
    """
    Motor de calificación de Acierto Exacto.

    Compara la secuencia oficial del veredicto contra la secuencia predicha
    por cada usuario, ÍNDICE POR ÍNDICE. Solo se otorgan puntos cuando el
    caballo coincide en la misma posición.

    Parámetros
    ----------
    categoria_id : int
        PK de la CategoriaPrediccion. Debe estar en estado CERRADA.
    veredicto_csv : str
        IDs de caballo del veredicto separados por coma, en orden de puesto.
        El valor ``0`` indica puesto desierto (no otorga puntos en esa posición).
        Ejemplo: "42,17,0,3,56"

    Retorna
    -------
    dict con claves:
        total_predicciones : int   – cantidad de predicciones evaluadas
        usuarios_premiados : int   – usuarios con al menos un acierto
        aciertos_totales   : int   – suma de aciertos individuales
        detalle            : list[str] – líneas de resumen por posición

    Raises
    ------
    DomainError  – categoría inexistente, estado inválido, CSV malformado
    """
    # ── 1. Validaciones de estado (opcionalmente bloquea la fila en Postgres) ─
    stmt = session.query(CategoriaPrediccion).filter_by(id=categoria_id)
    bind = session.get_bind()
    if bind is not None and getattr(bind.dialect, "name", None) == "postgresql":
        stmt = stmt.with_for_update()
    categoria = stmt.first()
    if categoria is None:
        raise DomainError(f"⚠️ Categoría ID={categoria_id} no existe.")

    if categoria.estado == "PROCESADA":
        total_pred = (
            session.query(PrediccionUsuario).filter_by(categoria_id=categoria_id).count()
        )
        premiados = (
            session.query(PuntosHistorico.usuario_id)
            .filter(
                PuntosHistorico.categoria_id == categoria_id,
                PuntosHistorico.tipo == "PREDICCION",
                PuntosHistorico.puntos > 0,
            )
            .distinct()
            .count()
        )
        return {
            "total_predicciones": total_pred,
            "usuarios_premiados": int(premiados),
            "aciertos_totales": 0,
            "detalle": [
                "  _(Sin recálculo — la categoría ya estaba PROCESADA; trabajo duplicado omitido)_"
            ],
            "job_duplicado": True,
        }

    if categoria.estado not in ("CERRADA", "EN_PROCESO"):
        raise DomainError(
            f"⚠️ La categoría '{categoria.nombre_categoria}' está en estado "
            f"'{categoria.estado}'. Se requiere CERRADA o EN_PROCESO."
        )

    # ── Reintento / estado inconsistente: limpiar puntos previos antes de insertar ─
    revertir_puntos_prediccion_categoria(session, categoria_id)

    puestos_totales = categoria.puestos_a_premiar or 5

    # ── 2. Parsear veredicto CSV → lista de IDs ──────────────────────────
    try:
        veredicto_ids: list[int] = [
            int(x) for x in veredicto_csv.split(",") if x.strip()
        ]
    except ValueError as exc:
        raise DomainError(
            f"⚠️ CSV del veredicto contiene valores no numéricos: {exc}",
        ) from exc

    if len(veredicto_ids) != puestos_totales:
        raise DomainError(
            f"⚠️ El veredicto requiere {puestos_totales} posiciones, "
            f"recibidas {len(veredicto_ids)}."
        )

    # ── Resolver escala de puntos dinámica ────────────────────────────────
    escala = _escala_for(categoria)
    if len(escala) != puestos_totales:
        raise DomainError(
            f"⚠️ puntos_config ({len(escala)} valores) no coincide con "
            f"puestos_a_premiar ({puestos_totales})."
        )

    # Mapa id→nombre para el detalle de auditoría (una sola query).
    caballos_map: dict[int, str] = {
        c.id: c.nombre_caballo
        for c in session.query(CaballoPrediccion)
        .filter_by(categoria_id=categoria_id)
        .all()
    }

    # ── 3. Calificación por lotes ─────────────────────────────────────────
    total_pred      = 0
    aciertos_total  = 0
    premiados: set[int] = set()
    # Contadores de aciertos por posición (índice 0-based).
    aciertos_por_pos: list[int] = [0] * puestos_totales

    query = session.query(PrediccionUsuario).filter_by(
        categoria_id=categoria_id
    ).yield_per(_BATCH_SIZE)

    for pred in query:
        total_pred += 1

        if not pred.secuencia_caballos:
            continue

        try:
            seq_user = [
                int(x) for x in pred.secuencia_caballos.split(",") if x.strip()
            ]
        except ValueError:
            continue

        puntos_usuario = 0

        for idx in range(min(len(seq_user), puestos_totales)):
            oficial = veredicto_ids[idx]
            if oficial == 0:
                continue
            if seq_user[idx] == oficial:
                pts = escala[idx]
                if pts > 0:
                    puntos_usuario += pts
                    aciertos_por_pos[idx] += 1

        if puntos_usuario > 0:
            session.add(PuntosHistorico(
                usuario_id=pred.usuario_id,
                categoria_id=categoria_id,
                puntos=puntos_usuario,
                puesto=None,
                tipo="PREDICCION",
            ))
            # Incremento atómico de puntos_totales + mérito de feria (reemplazo).
            session.query(Usuario).filter_by(id=pred.usuario_id).update(
                {
                    "puntos_totales": Usuario.puntos_totales + puntos_usuario,
                    "merito_categoria": puntos_usuario,
                },
                synchronize_session=False,
            )
            premiados.add(pred.usuario_id)
            aciertos_total += sum(
                1
                for i in range(min(len(seq_user), puestos_totales))
                if veredicto_ids[i] != 0 and seq_user[i] == veredicto_ids[i]
            )

        if total_pred % _BATCH_SIZE == 0:
            print(
                f"[Calificación] Procesadas {total_pred} predicciones "
                f"para la categoría {categoria_id}",
                flush=True,
            )

    # ── 4. Detalle de auditoría por posición ─────────────────────────────
    detalle: list[str] = []
    for idx, caballo_id in enumerate(veredicto_ids):
        pts = escala[idx]
        label = _label_puesto(idx, puestos_totales)
        n = aciertos_por_pos[idx]

        if caballo_id == 0:
            detalle.append(
                f"  {label}: _Puesto desierto_ · +0 pts"
                f" · {n} acierto{'s' if n != 1 else ''}"
            )
            continue

        nombre = caballos_map.get(caballo_id, f"ID {caballo_id}")

        if pts > 0:
            detalle.append(
                f"  {label}: {nombre} · +{pts} pts"
                f" · {n} acierto{'s' if n != 1 else ''}"
            )
        else:
            detalle.append(
                f"  {label}: {nombre} — _sin puntos (fuera de escala)_"
            )

    # ── 5. Cierre: estado → PROCESADA (commit por ``handle_message``) ─────
    categoria.estado = "PROCESADA"
    categoria.activa = False

    invalidar_cache_ranking()

    print(
        f"[Calificación] Procesadas {total_pred} predicciones "
        f"para la categoría {categoria_id} — COMPLETADO ✓",
        flush=True,
    )

    return {
        "total_predicciones": total_pred,
        "usuarios_premiados": len(premiados),
        "aciertos_totales":   aciertos_total,
        "detalle":            detalle,
    }


# ---------------------------------------------------------------------------
# Rollback de calificación
# ---------------------------------------------------------------------------

def anular_calificacion_categoria(session: Any, categoria_id: int) -> dict:
    """
    Revierte una calificación errónea de forma atómica.

    1. Busca todos los PuntosHistorico tipo PREDICCION de la categoría.
    2. Para cada usuario afectado, resta puntos_totales y resetea
       merito_categoria a 0 (medida de seguridad ante empates).
    3. Elimina los registros de PuntosHistorico.
    4. Devuelve la categoría a estado CERRADA (activa=True) para
       que el admin pueda re-calificar.
    5. Invalida la caché de ranking.

    La transacción la confirma el llamador (p. ej. ``handle_message``).

    Raises
    ------
    DomainError  – categoría inexistente o en estado incorrecto.
    """
    categoria: CategoriaPrediccion | None = session.get(CategoriaPrediccion, categoria_id)
    if categoria is None:
        raise DomainError(f"⚠️ Categoría ID={categoria_id} no existe.")
    if categoria.estado != "PROCESADA":
        raise DomainError(
            f"⚠️ La categoría '{categoria.nombre_categoria}' está en estado "
            f"'{categoria.estado}'. Solo se puede anular una categoría PROCESADA."
        )

    registros = (
        session.query(PuntosHistorico)
        .filter_by(categoria_id=categoria_id, tipo="PREDICCION")
        .all()
    )

    if not registros:
        raise DomainError(
            f"⚠️ No hay registros de puntos PREDICCION para la categoría "
            f"'{categoria.nombre_categoria}'. Nada que anular."
        )

    # Agrupar puntos por usuario para hacer un solo UPDATE por usuario.
    puntos_por_usuario: dict[int, int] = {}
    for reg in registros:
        puntos_por_usuario[reg.usuario_id] = (
            puntos_por_usuario.get(reg.usuario_id, 0) + reg.puntos
        )

    # Extraer teléfonos ANTES del DELETE para poder notificar después del commit.
    telefonos_afectados: list[str] = [
        u.telefono
        for u in session.query(Usuario).filter(
            Usuario.id.in_(puntos_por_usuario.keys())
        ).all()
        if u.telefono
    ]

    nombre_cat = categoria.nombre_categoria

    for uid, puntos_a_restar in puntos_por_usuario.items():
        session.query(Usuario).filter_by(id=uid).update(
            {
                "puntos_totales": func.greatest(
                    Usuario.puntos_totales - puntos_a_restar, 0
                ),
                "merito_categoria": 0,
            },
            synchronize_session=False,
        )

    session.query(PuntosHistorico).filter_by(
        categoria_id=categoria_id, tipo="PREDICCION"
    ).delete(synchronize_session=False)

    categoria.estado = "CERRADA"
    categoria.activa = True

    invalidar_cache_ranking()

    usuarios_afectados = len(puntos_por_usuario)
    print(
        f"[Rollback] Categoría {categoria_id} "
        f"('{nombre_cat}'): "
        f"revertidos puntos de {usuarios_afectados} usuarios ✓",
        flush=True,
    )

    # ── Notificar a los usuarios afectados ────────────────────────────
    _AVISO_ANULACION = (
        f"⚠️ *AVISO TÉCNICO:* Se ha detectado un error en el veredicto "
        f"de la categoría *{nombre_cat}*. Los puntos han sido anulados "
        f"para corrección. En breve recibirás el resultado definitivo. "
        f"Lamentamos las molestias."
    )
    _THROTTLE = len(telefonos_afectados) > 50
    errores_envio = 0
    for tel in telefonos_afectados:
        try:
            enviar_mensaje(tel, _AVISO_ANULACION)
        except Exception as exc:
            errores_envio += 1
            print(f"[Rollback] Error notificando a {tel}: {exc}", flush=True)
        if _THROTTLE:
            import time  # noqa: PLC0415
            time.sleep(0.05)

    if errores_envio:
        print(
            f"[Rollback] {errores_envio}/{len(telefonos_afectados)} "
            f"notificaciones fallaron.",
            flush=True,
        )

    return {
        "categoria_id": categoria_id,
        "nombre": nombre_cat,
        "usuarios_afectados": usuarios_afectados,
        "registros_eliminados": len(registros),
        "notificaciones_enviadas": len(telefonos_afectados) - errores_envio,
        "notificaciones_fallidas": errores_envio,
    }


def _anular_veredicto(session: Any, msg_from: str, categoria_id: int) -> bool:
    """Wrapper del comando admin para anular_calificacion_categoria."""
    resultado = anular_calificacion_categoria(session, categoria_id)

    n_ok = resultado["notificaciones_enviadas"]
    n_fail = resultado["notificaciones_fallidas"]
    notif_line = f"📨 Notificaciones enviadas: *{n_ok}*"
    if n_fail:
        notif_line += f" (⚠️ {n_fail} fallidas)"

    enviar_mensaje(
        msg_from,
        f"✅ *Rollback completado.*\n\n"
        f"Se restaron puntos a *{resultado['usuarios_afectados']}* usuario(s) "
        f"y se eliminaron *{resultado['registros_eliminados']}* registro(s) "
        f"de historial.\n"
        f"{notif_line}\n\n"
        f"La categoría *{resultado['nombre']}* (ID {resultado['categoria_id']}) "
        f"vuelve a estar *CERRADA* y lista para re-calificar.",
    )
    return True


# ---------------------------------------------------------------------------
# Preguntas de trivia
# ---------------------------------------------------------------------------

def _listar_preguntas(session: Any, msg_from: str) -> bool:
    preguntas = session.query(PreguntaTrivia).order_by(PreguntaTrivia.id).all()
    if not preguntas:
        enviar_mensaje(msg_from, "📋 No hay preguntas de trivia registradas.")
        return True

    lineas = ["📋 *Preguntas de Trivia:*\n"]
    for p in preguntas:
        icono = _ACTIVA if p.activa else _INACTIVA
        resumen = p.pregunta[:55] + "…" if len(p.pregunta) > 55 else p.pregunta
        lineas.append(f"{icono} *[{p.id}]* {resumen}")

    enviar_mensaje(msg_from, "\n".join(lineas))
    return True


def _activar_pregunta(session: Any, msg_from: str, preg_id: int) -> bool:
    pregunta = session.get(PreguntaTrivia, preg_id)
    if not pregunta:
        raise DomainError(f"⚠️ No existe ninguna pregunta con ID *{preg_id}*.")

    pregunta.activa = not pregunta.activa

    icono = _ACTIVA if pregunta.activa else _INACTIVA
    estado_texto = "activa" if pregunta.activa else "inactiva"
    enviar_mensaje(
        msg_from,
        f"{icono} Pregunta *[{pregunta.id}]* ahora está *{estado_texto}*.",
    )
    return True


def _desactivar_pregunta(session: Any, msg_from: str, preg_id: int) -> bool:
    pregunta = session.get(PreguntaTrivia, preg_id)
    if not pregunta:
        raise DomainError(f"⚠️ No existe ninguna pregunta con ID *{preg_id}*.")

    if not pregunta.activa:
        enviar_mensaje(msg_from, f"ℹ️ La pregunta *[{preg_id}]* ya estaba inactiva.")
        return True

    pregunta.activa = False

    enviar_mensaje(
        msg_from,
        f"{_INACTIVA} Pregunta *[{pregunta.id}]* desactivada correctamente.",
    )
    return True


# ---------------------------------------------------------------------------
# Estadísticas
# ---------------------------------------------------------------------------

def _estadisticas(session: Any, msg_from: str) -> bool:
    total_usuarios     = session.query(Usuario).count()
    total_predicciones = session.query(PrediccionUsuario).count()
    total_puntos_hist  = session.query(PuntosHistorico).count()

    top3 = (
        session.query(Usuario)
        .filter(Usuario.puntos_totales > 0)
        .order_by(
            Usuario.puntos_totales.desc(),
            Usuario.merito_categoria.desc(),
            Usuario.merito_trivia.desc(),
            Usuario.id.asc(),
        )
        .limit(3)
        .all()
    )

    lineas = [
        "📊 *Estadísticas del Bot*\n",
        f"👥 Usuarios registrados:     *{total_usuarios}*",
        f"🎯 Predicciones realizadas:  *{total_predicciones}*",
        f"📜 Registros en historial:   *{total_puntos_hist}*",
        "",
        "🏆 *Top 3 — Puntuación total:*",
    ]

    if not top3:
        lineas.append("  _(sin puntuaciones aún)_")
    else:
        for i, u in enumerate(top3):
            nombre = u.nombre or u.telefono
            lineas.append(f"  {_MEDALLAS[i]} {nombre} — {u.puntos_totales} pts")

    enviar_mensaje(msg_from, "\n".join(lineas))
    return True


# ---------------------------------------------------------------------------
# Comandos legacy (EstadoGlobal)
# ---------------------------------------------------------------------------

def _abrir_predicciones(session: Any, msg_from: str, tipo: str) -> bool:
    estado = _get_or_create_estado_global(session)
    estado.apuestas_abiertas = True
    estado.tipo_competencia = tipo
    enviar_mensaje(msg_from, f"🚀 Predicciones ABIERTAS ({tipo}).")
    return True


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _get_or_create_estado_global(session: Any) -> EstadoGlobal:
    estado = session.query(EstadoGlobal).first()
    if not estado:
        estado = EstadoGlobal()
        session.add(estado)
        session.flush()
    return estado


def _ayuda(msg_from: str) -> bool:
    texto = (
        "🛠️ *Comandos disponibles:*\n\n"
        "*Categorías — ciclo de vida*\n"
        "  `admin crear <nombre> <nro_caballos>`\n"
        "  `admin puntos <id> <p1> <p2> …`  ← escala personalizada\n"
        "  `admin listar categorias`\n"
        "  `admin listar ejemplares <categoria_id>`  ← IDs para veredicto\n"
        "  `admin activar categoria <id>` → ABIERTA\n"
        "  `admin cerrar <id>`            → CERRADA\n"
        "  `admin veredicto <n1> <n2> …`  → PROCESADA\n"
        "  `admin anular <id>`            → rollback PROCESADA→CERRADA\n\n"
        "_Si el nombre contiene 'campeonato' se crean 7 puestos; si no, 5._\n"
        "_Escala por defecto: Regular=[50,40,30,20,10] · "
        "Gran Campeonato=[50,40,30,20,10,10,10]_\n\n"
        "*Trivia*\n"
        "  `admin listar preguntas`\n"
        "  `admin activar pregunta <id>`\n"
        "  `admin desactivar pregunta <id>`\n\n"
        "*General*\n"
        "  `admin estadisticas`"
    )
    enviar_mensaje(msg_from, texto)
    return True
