#!/usr/bin/env python3
"""
seed.py — Cargador de datos iniciales para PreguntaTrivia y CategoriaPrediccion.

Uso desde la raíz del proyecto:
    python seed.py trivia       data_sample.json
    python seed.py predicciones data_sample.json
    python seed.py todo         data_sample.json   # ejecuta ambas

Estructura esperada del JSON → ver data_sample.json
"""

import json
import sys
from pathlib import Path

# La importación de 'app' ejecuta create_app() y garantiza que las tablas
# existan antes de cualquier operación de escritura.
from app import app
from models import CaballoPrediccion, CategoriaPrediccion, PreguntaTrivia, db

# ─────────────────────────────────────────────────────────────────────────────
# Helpers internos
# ─────────────────────────────────────────────────────────────────────────────

def _leer_json(json_file: str) -> dict:
    """Carga y valida que el archivo JSON exista y sea parseable."""
    path = Path(json_file)
    if not path.exists():
        print(f"[ERROR] Archivo no encontrado: {json_file}")
        sys.exit(1)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        print(f"[ERROR] JSON inválido en '{json_file}': {exc}")
        sys.exit(1)


# ─────────────────────────────────────────────────────────────────────────────
# Función 1 — Trivia
# ─────────────────────────────────────────────────────────────────────────────

def seed_trivia(json_file: str) -> None:
    """
    Lee la sección 'trivia' del JSON.

    Comportamiento:
      · Desactiva TODAS las preguntas existentes (sin borrar histórico).
      · Inserta las nuevas preguntas como activas (o según el campo 'activa').

    Campos requeridos por pregunta:
        evento_id, pregunta, opciones (dict), respuesta_correcta
    Campos opcionales:
        activa (bool, default true)
    """
    data      = _leer_json(json_file)
    preguntas = data.get("trivia", [])

    if not preguntas:
        print("[AVISO] La clave 'trivia' está ausente o vacía en el JSON.")
        return

    with app.app_context():
        try:
            # Desactiva anteriores para que no aparezcan en el flujo de trivia.
            n_prev = PreguntaTrivia.query.update(
                {"activa": False}, synchronize_session=False
            )

            nuevas: list[PreguntaTrivia] = []
            for idx, item in enumerate(preguntas, start=1):
                _validar_campos(
                    item,
                    requeridos=["evento_id", "pregunta", "opciones", "respuesta_correcta"],
                    contexto=f"trivia[{idx}]",
                )
                if not isinstance(item["opciones"], dict) or not item["opciones"]:
                    print(f"[ERROR] trivia[{idx}]: 'opciones' debe ser un objeto JSON no vacío.")
                    db.session.rollback()
                    sys.exit(1)

                nuevas.append(
                    PreguntaTrivia(
                        evento_id          = str(item["evento_id"]),
                        pregunta           = str(item["pregunta"]),
                        opciones           = item["opciones"],
                        respuesta_correcta = str(item["respuesta_correcta"]),
                        activa             = bool(item.get("activa", True)),
                    )
                )

            db.session.add_all(nuevas)
            db.session.commit()

            print(
                f"[OK] Trivia → {n_prev} preguntas desactivadas | "
                f"{len(nuevas)} nuevas insertadas."
            )

        except Exception as exc:
            db.session.rollback()
            print(f"[ERROR] seed_trivia falló: {exc}")
            sys.exit(1)


# ─────────────────────────────────────────────────────────────────────────────
# Función 2 — Predicciones (categorías + caballos)
# ─────────────────────────────────────────────────────────────────────────────

def seed_predicciones(json_file: str) -> None:
    """
    Lee la sección 'predicciones' del JSON.

    Comportamiento:
      · Desactiva TODAS las categorías existentes (conserva PrediccionUsuario).
      · Crea las nuevas categorías y sus caballos asociados.
      · Las categorías con "activa": true quedan en estado ABIERTA y listas para predicciones.

    Campos requeridos por categoría:
        nombre_categoria, caballos (lista de strings)
    Campos opcionales:
        activa (bool, default false)
    """
    data       = _leer_json(json_file)
    categorias = data.get("predicciones", [])

    if not categorias:
        print("[AVISO] La clave 'predicciones' está ausente o vacía en el JSON.")
        return

    with app.app_context():
        try:
            # Desactiva categorías anteriores; los registros de PrediccionUsuario
            # siguen apuntando a sus categorías/caballos históricos sin problema.
            n_prev_cats = CategoriaPrediccion.query.update(
                {"activa": False}, synchronize_session=False
            )

            n_cats     = 0
            n_caballos = 0

            for idx, cat_data in enumerate(categorias, start=1):
                _validar_campos(
                    cat_data,
                    requeridos=["nombre_categoria", "caballos"],
                    contexto=f"predicciones[{idx}]",
                )
                if not isinstance(cat_data["caballos"], list):
                    print(f"[ERROR] predicciones[{idx}]: 'caballos' debe ser una lista.")
                    db.session.rollback()
                    sys.exit(1)

                _activa = bool(cat_data.get("activa", False))
                nombre = str(cat_data["nombre_categoria"])
                nombre_lower = nombre.lower()
                if any(p in nombre_lower for p in ["campeón", "campeona", "reservado"]):
                    puestos = 7
                else:
                    puestos = 5
                cat = CategoriaPrediccion(
                    numero_orden     = int(cat_data.get("numero_orden", 0)) or None,
                    nombre_categoria = nombre,
                    activa           = _activa,
                    estado           = "ABIERTA" if _activa else "PREPARADA",
                    puestos_a_premiar = puestos,
                )
                db.session.add(cat)
                db.session.flush()   # Obtiene cat.id sin cerrar la transacción

                for nombre in cat_data["caballos"]:
                    db.session.add(
                        CaballoPrediccion(
                            categoria_id  = cat.id,
                            nombre_caballo = str(nombre).strip(),
                        )
                    )
                    n_caballos += 1

                n_cats += 1

            db.session.commit()

            print(
                f"[OK] Predicciones → {n_prev_cats} categorías desactivadas | "
                f"{n_cats} nuevas creadas con {n_caballos} caballos en total."
            )

        except Exception as exc:
            db.session.rollback()
            print(f"[ERROR] seed_predicciones falló: {exc}")
            sys.exit(1)


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _validar_campos(obj: dict, requeridos: list[str], contexto: str) -> None:
    """Aborta con mensaje claro si algún campo obligatorio falta en el dict."""
    for campo in requeridos:
        if campo not in obj:
            print(f"[ERROR] {contexto}: falta el campo obligatorio '{campo}'.")
            sys.exit(1)


# ─────────────────────────────────────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────────────────────────────────────

def _uso() -> None:
    print(__doc__)


if __name__ == "__main__":
    if len(sys.argv) < 3:
        _uso()
        sys.exit(1)

    comando = sys.argv[1].lower()
    archivo = sys.argv[2]

    if comando == "trivia":
        seed_trivia(archivo)

    elif comando == "predicciones":
        seed_predicciones(archivo)

    elif comando == "todo":
        seed_trivia(archivo)
        seed_predicciones(archivo)

    else:
        print(f"[ERROR] Comando desconocido: '{comando}'.")
        _uso()
        sys.exit(1)
