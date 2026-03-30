from __future__ import annotations

import re

from models import (
    CaballoPrediccion,
    CategoriaPrediccion,
    EstadoGlobal,
    PrediccionUsuario,
    PreguntaTrivia,
    PuntosHistorico,
    Usuario,
    db,
)
from logic.ranking import invalidar_cache_ranking
from services.whatsapp import enviar_mensaje

_ACTIVA   = "✅"
_INACTIVA = "⛔"
_MEDALLAS = ["🥇", "🥈", "🥉"]

# Emojis del ciclo de vida de las categorías
_ESTADO_ICONO: dict[str, str] = {
    "PREPARADA":  "🟡",
    "ABIERTA":    "🟢",
    "CERRADA":    "🔴",
    "PROCESADA":  "🏁",
}

# ---------------------------------------------------------------------------
# Patrones regex compilados (insensibles a mayúsculas).
# ---------------------------------------------------------------------------
_RE_ACT_CAT   = re.compile(r"^admin\s+activar\s+categoria\s+(\d+)\s*$",   re.IGNORECASE)
_RE_ACT_PREG  = re.compile(r"^admin\s+activar\s+pregunta\s+(\d+)\s*$",    re.IGNORECASE)
_RE_CERRAR_CAT = re.compile(r"^admin\s+cerrar\s+(\d+)\s*$",               re.IGNORECASE)
_RE_ABRIR     = re.compile(r"^admin\s+abrir(?:\s+(regular|especial))?\s*$", re.IGNORECASE)


# ---------------------------------------------------------------------------
# Punto de entrada
# ---------------------------------------------------------------------------

def handle_admin_command(
    msg_from: str,
    msg_input: str,
    msg_id: str,
    user_step: str,
) -> bool:
    """
    Despacha comandos administrativos recibidos como texto plano.

    Estrategia de enrutamiento (doble nivel):
      1. Regex compiladas para comandos que llevan argumento numérico.
      2. split() + comparación exacta del subcmd para el resto.

    Siempre retorna True cuando el texto empieza por 'admin' para que el
    dispatcher no caiga en el flujo de usuario normal.
    """
    raw = msg_input.strip()
    tokens = raw.split()

    if not tokens or tokens[0].lower() != "admin":
        return False

    subcmd = " ".join(t.lower() for t in tokens[1:])

    try:
        # ── 1. Comandos con argumento numérico (regex) ───────────────────────
        m = _RE_ACT_CAT.match(raw)
        if m:
            return _activar_categoria(msg_from, int(m.group(1)))

        m = _RE_ACT_PREG.match(raw)
        if m:
            return _activar_pregunta(msg_from, int(m.group(1)))

        m = _RE_CERRAR_CAT.match(raw)
        if m:
            return _cerrar_categoria(msg_from, int(m.group(1)))

        # ── 2. Comandos sin argumento (split + comparación exacta) ───────────
        if subcmd == "listar categorias":
            return _listar_categorias(msg_from)

        if subcmd == "listar preguntas":
            return _listar_preguntas(msg_from)

        if subcmd in ("estadisticas", "estadísticas"):
            return _estadisticas(msg_from)

        m = _RE_ABRIR.match(raw)
        if m:
            tipo = (m.group(1) or "regular").lower()
            return _abrir_predicciones(msg_from, tipo)

        if subcmd == "veredicto":
            enviar_mensaje(
                msg_from,
                "⚠️ Indica los números ganadores en orden.\n"
                "Uso: `admin veredicto <n1> <n2> <n3> …`\n"
                "Ejemplo: `admin veredicto 5 2 8 1 3`\n\n"
                "_Nota: la categoría debe estar en estado CERRADA._",
            )
            return True

        # ── 3. Comando no reconocido → mostrar ayuda ─────────────────────────
        return _ayuda(msg_from)

    except Exception as exc:
        db.session.rollback()
        print(f"logic.admin error [{subcmd!r}]: {exc}", flush=True)
        enviar_mensaje(msg_from, f"⚠️ Error al ejecutar el comando:\n_{exc}_")
        return True


# ---------------------------------------------------------------------------
# Gestión de categorías
# ---------------------------------------------------------------------------

def _listar_categorias(msg_from: str) -> bool:
    cats = CategoriaPrediccion.query.order_by(CategoriaPrediccion.id).all()
    if not cats:
        enviar_mensaje(msg_from, "📋 No hay categorías registradas.\nUsa el panel para crearlas.")
        return True

    lineas = ["📋 *Categorías de Predicción:*\n"]
    for c in cats:
        icono = _ESTADO_ICONO.get(c.estado, "⚪")
        n_caballos = CaballoPrediccion.query.filter_by(categoria_id=c.id).count()
        lineas.append(
            f"{icono} *[{c.id}]* {c.nombre_categoria}"
            f"  _[{c.estado}]_  _{n_caballos} caballos_"
        )

    enviar_mensaje(msg_from, "\n".join(lineas))
    return True


def _activar_categoria(msg_from: str, cat_id: int) -> bool:
    """Abre una categoría para recibir predicciones (estado → ABIERTA)."""
    cat = db.session.get(CategoriaPrediccion, cat_id)
    if not cat:
        enviar_mensaje(msg_from, f"⚠️ No existe ninguna categoría con ID *{cat_id}*.")
        return True

    # Desactiva todas; sólo la elegida queda activa.
    CategoriaPrediccion.query.update({"activa": False}, synchronize_session="fetch")
    cat.activa = True
    cat.estado = "ABIERTA"
    db.session.commit()

    enviar_mensaje(
        msg_from,
        f"🟢 Categoría *[{cat.id}] {cat.nombre_categoria}* → estado *ABIERTA*.\n"
        "Los usuarios ya pueden realizar sus predicciones.",
    )
    return True


def _cerrar_categoria(msg_from: str, cat_id: int) -> bool:
    """Cierra las predicciones de una categoría (estado → CERRADA).

    Una vez cerrada, no se aceptan más predicciones y el veredicto puede ejecutarse.
    """
    cat = db.session.get(CategoriaPrediccion, cat_id)
    if not cat:
        enviar_mensaje(msg_from, f"⚠️ No existe ninguna categoría con ID *{cat_id}*.")
        return True

    if cat.estado != "ABIERTA":
        enviar_mensaje(
            msg_from,
            f"⚠️ La categoría *{cat.nombre_categoria}* está en estado *{cat.estado}*.\n"
            "Sólo se pueden cerrar categorías en estado ABIERTA.",
        )
        return True

    cat.estado = "CERRADA"
    cat.activa = False
    db.session.commit()

    enviar_mensaje(
        msg_from,
        f"🔴 Categoría *[{cat.id}] {cat.nombre_categoria}* → estado *CERRADA*.\n"
        "Ya no se aceptan predicciones. Puedes ejecutar:\n"
        "`admin veredicto <n1> <n2> <n3> …`",
    )
    return True


# ---------------------------------------------------------------------------
# Veredicto dinámico con auditoría e idempotencia
# ---------------------------------------------------------------------------

def _procesar_veredicto(msg_from: str, resultados_str: str) -> bool:
    """
    Distribuye puntos del veredicto e inserta registros en PuntosHistorico.

    Flujo esperado
    --------------
        1. La categoría debe estar en estado 'CERRADA'.
        2. No deben existir registros previos en PuntosHistorico para esa
           categoria_id (guarda de idempotencia: protege contra doble-click).
        3. Los números de paleta deben ser únicos entre sí.
        4. Cada número debe corresponder a un CaballoPrediccion existente
           (nombre_caballo == f"Ejemplar #{num}") dentro de la categoría.
        5. Por cada puesto válido se inserta un PuntosHistorico por usuario.
        6. Se actualiza Usuario.puntos_totales de forma acumulativa.
        7. Estado final de la categoría: PROCESADA (activa=False).
        8. Un único db.session.commit() garantiza la atomicidad.

    Escala de puntos: 1.° 50 | 2.° 40 | 3.° 30 | 4.° 20 | 5.° 10
    Posiciones adicionales (> 5.°) no reciben puntos.
    """
    try:
        # ── 1. Categoría en estado CERRADA ───────────────────────────────────
        categoria: CategoriaPrediccion | None = (
            db.session.query(CategoriaPrediccion).filter_by(estado="CERRADA").first()
        )
        if categoria is None:
            enviar_mensaje(
                msg_from,
                "⚠️ No hay ninguna categoría en estado *CERRADA*.\n\n"
                "Flujo correcto:\n"
                "  1️⃣ `admin activar categoria <id>` → ABIERTA\n"
                "  2️⃣ `admin cerrar <id>` → CERRADA\n"
                "  3️⃣ `admin veredicto <n1> <n2> …` → PROCESADA",
            )
            return True

        # ── 2. Idempotencia: el veredicto no debe ejecutarse dos veces ────────
        ya_procesado = (
            PuntosHistorico.query.filter_by(categoria_id=categoria.id).first()
        )
        if ya_procesado:
            enviar_mensaje(
                msg_from,
                f"⚠️ El veredicto para *'{categoria.nombre_categoria}'* ya fue procesado.\n"
                "Los registros de auditoría existen en PuntosHistorico.",
            )
            return True

        # ── 3. Parseo de la cadena de entrada ────────────────────────────────
        try:
            lista_ganadores: list[int] = [
                int(token) for token in resultados_str.split() if token.strip()
            ]
        except ValueError:
            enviar_mensaje(
                msg_from,
                "⚠️ La secuencia sólo puede contener números enteros.\n"
                "Ejemplo: `admin veredicto 5 2 8 1 3`",
            )
            return True

        if not lista_ganadores:
            enviar_mensaje(
                msg_from,
                "⚠️ La secuencia de puestos está vacía.\n"
                "Ejemplo: `admin veredicto 5 2 8 1 3`",
            )
            return True

        # ── 4. Validar unicidad de paletas ────────────────────────────────────
        vistos: set[int] = set()
        duplicados: list[int] = []
        for n in lista_ganadores:
            if n in vistos:
                duplicados.append(n)
            vistos.add(n)
        if duplicados:
            enviar_mensaje(
                msg_from,
                f"⚠️ Números de paleta duplicados en la secuencia: *{duplicados}*\n"
                "Cada paleta debe aparecer una sola vez.",
            )
            return True

        # ── 5. Validar que todos los caballos existen en la categoría ─────────
        invalidos: list[str] = []
        for num in lista_ganadores:
            nombre = f"Ejemplar #{num}"
            if not CaballoPrediccion.query.filter_by(
                nombre_caballo=nombre, categoria_id=categoria.id
            ).first():
                invalidos.append(nombre)

        if invalidos:
            enviar_mensaje(
                msg_from,
                "⚠️ Los siguientes ejemplares no existen en la categoría "
                f"*'{categoria.nombre_categoria}'*:\n"
                + "\n".join(f"  · {n}" for n in invalidos)
                + "\n\nVerifica los números de paleta con `admin listar categorias`.",
            )
            return True

        # ── 6. Bucle de asignación ────────────────────────────────────────────
        escala_puntos: list[int] = [50, 40, 30, 20, 10]
        usuarios_premiados = 0
        detalle: list[str] = []

        for puesto, num_paleta in enumerate(lista_ganadores):
            nombre = f"Ejemplar #{num_paleta}"
            pts = escala_puntos[puesto] if puesto < len(escala_puntos) else 0

            caballo: CaballoPrediccion = CaballoPrediccion.query.filter_by(
                nombre_caballo=nombre,
                categoria_id=categoria.id,
            ).first()  # type: ignore[assignment]  — existencia garantizada en paso 5

            predicciones: list[PrediccionUsuario] = (
                PrediccionUsuario.query.filter_by(caballo_id=caballo.id).all()
            )

            for pred in predicciones:
                usuario: Usuario | None = db.session.get(Usuario, pred.usuario_id)
                if usuario and pts > 0:
                    # PuntosHistorico es la Única Fuente de Verdad del ranking.
                    # total_score se calcula como SUM() sobre esta tabla.
                    db.session.add(
                        PuntosHistorico(
                            usuario_id=usuario.id,
                            categoria_id=categoria.id,
                            puntos=pts,
                            puesto=puesto + 1,
                            tipo="PREDICCION",
                        )
                    )
                    usuarios_premiados += 1

            if pts > 0:
                detalle.append(
                    f"  {puesto + 1}.° {nombre} → +{pts} pts "
                    f"({len(predicciones)} predictor{'es' if len(predicciones) != 1 else ''})"
                )
            else:
                detalle.append(
                    f"  {puesto + 1}.° {nombre} — _sin puntos (fuera de escala)_"
                )

        # ── 7. Cierre de la categoría ─────────────────────────────────────────
        categoria.estado = "PROCESADA"
        categoria.activa = False

        # ── 8. Commit único (operación atómica) ───────────────────────────────
        db.session.commit()

        # ── 9. Invalidar caché del ranking ────────────────────────────────────
        # Debe ejecutarse después del commit para que la próxima consulta
        # lea los puntos ya persistidos.
        invalidar_cache_ranking()

        resumen = "\n".join(detalle) if detalle else "  _(sin coincidencias)_"
        enviar_mensaje(
            msg_from,
            f"🏆 Veredicto exitoso para *'{categoria.nombre_categoria}'*.\n\n"
            f"{resumen}\n\n"
            f"👥 Usuarios premiados: *{usuarios_premiados}*\n"
            "Puntos repartidos y competencia PROCESADA. ✅",
        )
        return True

    except Exception as exc:
        db.session.rollback()
        print(f"logic.admin._procesar_veredicto error: {exc}", flush=True)
        enviar_mensaje(msg_from, f"⚠️ Error procesando el veredicto:\n_{exc}_")
        return True


# ---------------------------------------------------------------------------
# Preguntas de trivia
# ---------------------------------------------------------------------------

def _listar_preguntas(msg_from: str) -> bool:
    preguntas = PreguntaTrivia.query.order_by(PreguntaTrivia.id).all()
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


def _activar_pregunta(msg_from: str, preg_id: int) -> bool:
    pregunta = db.session.get(PreguntaTrivia, preg_id)
    if not pregunta:
        enviar_mensaje(msg_from, f"⚠️ No existe ninguna pregunta con ID *{preg_id}*.")
        return True

    pregunta.activa = not pregunta.activa
    db.session.commit()

    icono = _ACTIVA if pregunta.activa else _INACTIVA
    estado_texto = "activa" if pregunta.activa else "inactiva"
    enviar_mensaje(
        msg_from,
        f"{icono} Pregunta *[{pregunta.id}]* ahora está *{estado_texto}*.",
    )
    return True


# ---------------------------------------------------------------------------
# Estadísticas
# ---------------------------------------------------------------------------

def _estadisticas(msg_from: str) -> bool:
    total_usuarios     = Usuario.query.count()
    total_predicciones = PrediccionUsuario.query.count()
    total_puntos_hist  = PuntosHistorico.query.count()

    # Leaderboard unificado: total_score = trivia + predicciones (via PuntosHistorico)
    top3 = (
        db.session.query(Usuario)
        .filter(Usuario.total_score > 0)
        .order_by(Usuario.total_score.desc())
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
            lineas.append(f"  {_MEDALLAS[i]} {nombre} — {u.total_score} pts")

    enviar_mensaje(msg_from, "\n".join(lineas))
    return True


# ---------------------------------------------------------------------------
# Comandos legacy (EstadoGlobal)
# ---------------------------------------------------------------------------

def _abrir_predicciones(msg_from: str, tipo: str) -> bool:
    estado = _get_or_create_estado_global()
    estado.apuestas_abiertas = True
    estado.tipo_competencia = tipo
    db.session.commit()
    enviar_mensaje(msg_from, f"🚀 Predicciones ABIERTAS ({tipo}).")
    return True


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _get_or_create_estado_global() -> EstadoGlobal:
    estado = EstadoGlobal.query.first()
    if not estado:
        estado = EstadoGlobal()
        db.session.add(estado)
        db.session.commit()
    return estado


def _ayuda(msg_from: str) -> bool:
    texto = (
        "🛠️ *Comandos disponibles:*\n\n"
        "*Categorías — ciclo de vida*\n"
        "  `admin listar categorias`\n"
        "  `admin activar categoria <id>` → ABIERTA\n"
        "  `admin cerrar <id>`            → CERRADA\n"
        "  `admin veredicto <n1> <n2> …`  → PROCESADA\n\n"
        "*Trivia*\n"
        "  `admin listar preguntas`\n"
        "  `admin activar pregunta <id>`\n\n"
        "*General*\n"
        "  `admin estadisticas`"
    )
    enviar_mensaje(msg_from, texto)
    return True
