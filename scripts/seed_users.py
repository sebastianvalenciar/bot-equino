#!/usr/bin/env python3
"""
Inserta 1.000 usuarios de prueba (ranking / carga).

Vacía antes las filas que referencian ``usuario`` (orden FK) y luego los
usuarios; todo en **una transacción** con un único ``commit`` al final, para
re-ejecutar sin errores de integridad ni de unicidad en pruebas de carga.

Ejecutar desde la raíz del repositorio:
    python scripts/seed_users.py
    python scripts/seed_users.py --prediccion-carga   # alinea con k6 + flujo pred_

Requisito para ``--prediccion-carga``:
    Debe existir una ``CategoriaPrediccion`` con ``activa`` y ``estado=ABIERTA``
    (p. ej. ``python seed.py predicciones data_sample.json``).
"""

from __future__ import annotations

import argparse
import random
import sys
import time
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from app import create_app
from models import (
    CaballoPrediccion,
    CategoriaPrediccion,
    PrediccionUsuario,
    PuntosHistorico,
    TriviaRespuesta,
    Usuario,
    db,
)


def _alinear_prediccion_carga() -> str:
    """
    Pone a los 1.000 usuarios en ``pred_seleccionando`` con ``buffer_categoria_id``
    alineado a la categoría activa ABIERTA, para que CSV en un sólo mensaje pueda
    cerrar ``PrediccionUsuario`` durante pruebas de carga.

    Devuelve una cadena de IDs de caballo (coma) para ``STRESS_HORSE_IDS`` / k6.
    """
    cat = CategoriaPrediccion.query.filter_by(activa=True, estado="ABIERTA").first()
    if cat is None:
        sys.exit(
            "[seed_users] No hay categoría activa y ABIERTA. "
            "Ejecuta antes: python seed.py predicciones data_sample.json"
        )

    puestos = cat.puestos_a_premiar or 5
    horses = (
        CaballoPrediccion.query.filter_by(categoria_id=cat.id)
        .order_by(CaballoPrediccion.id.asc())
        .limit(puestos)
        .all()
    )
    if len(horses) < puestos:
        sys.exit(
            f"[seed_users] La categoría [{cat.id}] tiene menos de {puestos} caballos "
            "(puestos_a_premiar). Añade caballos en el JSON de seed."
        )

    ids_csv = ",".join(str(h.id) for h in horses)

    n = Usuario.query.update(
        {
            Usuario.paso_actual: "pred_seleccionando",
            Usuario.buffer_categoria_id: cat.id,
            Usuario.acepto_terminos: True,
            Usuario.prediccion_actual: {},
        },
        synchronize_session=False,
    )
    db.session.commit()
    print(
        f"[seed_users] Modo predicción-carga: {n} usuarios → "
        f"pred_seleccionando, buffer_categoria_id={cat.id} "
        f"(puestos_a_premiar={puestos}).",
        flush=True,
    )
    return ids_csv


def main() -> None:
    parser = argparse.ArgumentParser(description="Sembrar 1.000 usuarios de prueba.")
    parser.add_argument(
        "--prediccion-carga",
        action="store_true",
        help="Deja usuarios en pred_seleccionando listos para CSV de k6 (requiere categoría ABIERTA).",
    )
    args = parser.parse_args()

    app = create_app()
    with app.app_context():
        t0 = time.perf_counter()
        db.session.query(PuntosHistorico).delete()
        db.session.query(PrediccionUsuario).delete()
        db.session.query(TriviaRespuesta).delete()
        db.session.query(Usuario).delete()
        mappings = [
            {
                "telefono": f"57300{i:07d}",
                "estado": "activo",
                "puntos_totales": random.randint(0, 500),
                "merito_trivia": random.randint(0, 100),
                "merito_categoria": random.randint(0, 50),
                "paso_actual": "menu_principal",
                "prediccion_actual": {},
            }
            for i in range(1000)
        ]
        db.session.bulk_insert_mappings(Usuario, mappings)
        db.session.commit()
        elapsed = time.perf_counter() - t0
        total = db.session.query(Usuario).count()

    print(f"Tiempo de ejecución (borrados + inserción + commit): {elapsed:.4f} s")
    print(f"Usuarios totales en tabla usuario: {total}")

    if args.prediccion_carga:
        with app.app_context():
            ids_csv = _alinear_prediccion_carga()
        print(
            "[seed_users] Exporta para k6 (mismo orden que puestos de la categoría):\n"
            f"  export STRESS_HORSE_IDS={ids_csv!r}",
            flush=True,
        )


if __name__ == "__main__":
    main()
