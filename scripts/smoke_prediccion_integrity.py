#!/usr/bin/env python3
"""
Smoke test de integridad: inserta N usuarios de prueba y verifica que las
predicciones persistidas coinciden con los intentos de guardado.

Uso (desde la raíz del repo, con Postgres + seed de categoría ABIERTA):

    python scripts/smoke_prediccion_integrity.py --n 50

Requiere categoría activa ABIERTA y caballos (`seed.py predicciones`).
"""
from __future__ import annotations

import sys
import time
import argparse
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from app import create_app  # noqa: E402
from extensions import db  # noqa: E402
from models import (  # noqa: E402
    CaballoPrediccion,
    CategoriaPrediccion,
    PrediccionUsuario,
    Usuario,
)
from logic.prediccion import keys_for  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Smoke test de predicciones")
    parser.add_argument("--n", type=int, default=100, help="Número de predicciones a insertar")
    args = parser.parse_args()
    n = args.n

    app = create_app()
    with app.app_context():
        cat = CategoriaPrediccion.query.filter_by(activa=True, estado="ABIERTA").first()
        if cat is None:
            print("[smoke] No hay categoría ABIERTA; ejecuta seed predicciones.")
            sys.exit(1)

        horses = (
            CaballoPrediccion.query.filter_by(categoria_id=cat.id)
            .order_by(CaballoPrediccion.id.asc())
            .limit(cat.puestos_a_premiar or 5)
            .all()
        )
        puestos = cat.puestos_a_premiar or 5
        if len(horses) < puestos:
            print("[smoke] Faltan caballos para la categoría.")
            sys.exit(1)

        ks = keys_for(puestos)
        buf = {ks[i]: horses[i].id for i in range(puestos)}
        seq = ",".join(str(buf[k]) for k in ks)

        before = PrediccionUsuario.query.filter_by(categoria_id=cat.id).count()

        # Inyección dinámica: Usamos un timestamp para que cada ejecución genere
        # teléfonos (y usuarios) únicos. Así evitamos el UniqueViolation en DB.
        run_prefix = int(time.time()) % 10000 

        for i in range(n):
            # Formato: 57999 + 4 dígitos de run_id + 3 dígitos iterador
            phone = f"57999{run_prefix:04d}{i:03d}"
            u = Usuario.query.filter_by(telefono=phone).first()
            if not u:
                u = Usuario(
                    telefono=phone,
                    paso_actual="pred_seleccionando",
                    buffer_categoria_id=cat.id,
                    acepto_terminos=True,
                    prediccion_actual={},
                )
                db.session.add(u)
                db.session.flush()
            
            db.session.add(
                PrediccionUsuario(
                    usuario_id=u.id,
                    categoria_id=cat.id,
                    secuencia_caballos=seq,
                )
            )
            try:
                db.session.commit()
            except Exception:
                db.session.rollback()
                raise

        after = PrediccionUsuario.query.filter_by(categoria_id=cat.id).count()
        inserted = after - before

    print(f"[smoke] Predicciones nuevas esperadas={n} observadas_delta={inserted}")
    sys.exit(0 if inserted == n else 2)


if __name__ == "__main__":
    main()