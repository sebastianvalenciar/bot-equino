"""
Prueba de estrés contra el webhook de WhatsApp (ráfaga concurrente de usuarios sintéticos).

Cómo ejecutar
-------------
Desde la raíz del repo (con el servidor en marcha):

    python prueba_estres.py

Opciones útiles:

    python prueba_estres.py --url http://127.0.0.1:10000/webhook --usuarios 50

Requisitos previos
------------------
1. Servidor Flask del bot en ejecución (p. ej. puerto 10000).
2. Redis y worker RQ si el webhook encola trabajos (entorno realista).
3. **Categoría ABIERTA y activa** si quieres que el paso de predicción llegue a
   persistir filas: el flujo envía un CSV de IDs de ``CaballoPrediccion`` en un
   solo mensaje de texto (igual que en producción / k6).
4. Variable opcional ``STRESS_HORSE_IDS``: CSV con tantos IDs como puestos a
   premiar de la categoría activa (p. ej. ``1,2,3,4,5`` o siete IDs en Gran
   Campeonato). Si no se define, se usa ``1,2,3,4,5``.

Notas sobre el flujo simulado
-----------------------------
- El registro usa **botones interactivos** donde el bot lo exige (términos:
  ``btn_acepto``; criador: ``btn_no`` para aficionado sin asociación; menú:
  ``btn_prediccion``).
- Los pasos de nombre y cédula son texto, como en WhatsApp.
- La URL por defecto del webhook es ``http://127.0.0.1:10000/webhook``.
"""
from __future__ import annotations

import argparse
import itertools
import os
import random
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Any

import requests

DEFAULT_URL = "http://127.0.0.1:10000/webhook"
DEFAULT_HORSE_IDS = "1,2,3,4,5"
NUM_USUARIOS = 100
TIEMPO_TOTAL = 20  # Segundos en los que se repartirán las ráfagas

_message_seq = itertools.count(1)


def _stress_horse_csv() -> str:
    raw = (os.environ.get("STRESS_HORSE_IDS") or "").strip()
    return raw if raw else DEFAULT_HORSE_IDS


@dataclass
class StressStats:
    statuses: Counter[int] = field(default_factory=Counter)
    request_errors: Counter[str] = field(default_factory=Counter)
    health_statuses: Counter[int] = field(default_factory=Counter)
    max_rq_pending: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock)

    def add_status(self, status_code: int) -> None:
        with self.lock:
            self.statuses[status_code] += 1

    def add_error(self, error_name: str) -> None:
        with self.lock:
            self.request_errors[error_name] += 1

    def add_health(self, status_code: int, pending: int | None) -> None:
        with self.lock:
            self.health_statuses[status_code] += 1
            if pending is not None:
                self.max_rq_pending = max(self.max_rq_pending, pending)


def build_text_payload(phone: str, body: str, *, run_id: str) -> dict[str, Any]:
    """Payload compatible con schemas/whatsapp.py y deduplicación por message_id."""
    message_id = f"wamid.stress.{run_id}.{phone}.{next(_message_seq)}"
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "WABA_STRESS",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {
                                "display_phone_number": "573000000000",
                                "phone_number_id": "PHONE_STRESS",
                            },
                            "contacts": [
                                {
                                    "profile": {"name": f"Stress {phone}"},
                                    "wa_id": phone,
                                }
                            ],
                            "messages": [
                                {
                                    "from": phone,
                                    "id": message_id,
                                    "timestamp": str(int(time.time())),
                                    "type": "text",
                                    "text": {"body": body},
                                }
                            ],
                        },
                    }
                ],
            }
        ],
    }


def build_interactive_button_payload(
    phone: str,
    button_id: str,
    button_title: str,
    *,
    run_id: str,
) -> dict[str, Any]:
    """
    Simula respuesta rápida (button_reply). ``button_id`` debe coincidir con
    el esperado en ``logic/registro.py`` y ``logic/menu.py`` (p. ej. btn_acepto).
    """
    message_id = f"wamid.stress.{run_id}.{phone}.{next(_message_seq)}"
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "WABA_STRESS",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {
                                "display_phone_number": "573000000000",
                                "phone_number_id": "PHONE_STRESS",
                            },
                            "contacts": [
                                {
                                    "profile": {"name": f"Stress {phone}"},
                                    "wa_id": phone,
                                }
                            ],
                            "messages": [
                                {
                                    "from": phone,
                                    "id": message_id,
                                    "timestamp": str(int(time.time())),
                                    "type": "interactive",
                                    "interactive": {
                                        "type": "button_reply",
                                        "button_reply": {
                                            "id": button_id,
                                            "title": button_title,
                                        },
                                    },
                                }
                            ],
                        },
                    }
                ],
            }
        ],
    }


def post_webhook(
    session: requests.Session,
    url: str,
    payload: dict[str, Any],
    stats: StressStats,
    timeout: float,
) -> None:
    try:
        response = session.post(url, json=payload, timeout=timeout)
        stats.add_status(response.status_code)
    except requests.RequestException as exc:
        stats.add_error(exc.__class__.__name__)


def simular_usuario(
    id_usuario: int,
    *,
    url: str,
    run_id: str,
    stats: StressStats,
    timeout: float,
    horse_csv: str,
) -> None:
    telefono = f"573999{id_usuario:06d}"
    nombre = f"Usuario_{id_usuario}"

    session = requests.Session()

    def post_text(msg: str) -> None:
        payload = build_text_payload(telefono, msg, run_id=run_id)
        post_webhook(session, url, payload, stats, timeout)
        time.sleep(random.uniform(0.1, 0.3))

    def post_button(btn_id: str, title: str) -> None:
        payload = build_interactive_button_payload(
            telefono, btn_id, title, run_id=run_id
        )
        post_webhook(session, url, payload, stats, timeout)
        time.sleep(random.uniform(0.1, 0.3))

    # --- Registro: primero términos (texto o botón según mensaje inicial) ---
    post_text("Hola")
    # El bot exige ``btn_acepto`` para aceptar términos (texto "SI" no basta).
    post_button("btn_acepto", "ACEPTO")
    post_text(nombre)
    post_text(f"ID-{id_usuario}")
    # Aficionado: sin flujo de asociación / criadero
    post_button("btn_no", "NO")

    # --- Menú → predicción (un solo CSV de IDs de caballo, ver logic/prediccion) ---
    post_button("btn_prediccion", "¿Quién ganará?")
    post_text(horse_csv)


def monitor_health(
    health_url: str,
    stats: StressStats,
    stop_event: threading.Event,
    interval: float,
    timeout: float,
) -> None:
    session = requests.Session()
    while not stop_event.is_set():
        try:
            response = session.get(health_url, timeout=timeout)
            pending = None
            try:
                body = response.json()
                pending = body.get("checks", {}).get("rq", {}).get("pending")
            except ValueError:
                pending = None
            stats.add_health(
                response.status_code,
                pending if isinstance(pending, int) else None,
            )
        except requests.RequestException as exc:
            stats.add_error(f"health:{exc.__class__.__name__}")
        stop_event.wait(interval)


def ejecutar_test(
    *,
    url: str = DEFAULT_URL,
    usuarios: int = NUM_USUARIOS,
    tiempo_total: float = TIEMPO_TOTAL,
    timeout: float = 5.0,
    health_interval: float = 1.0,
    horse_csv: str | None = None,
) -> StressStats:
    run_id = str(time.time_ns())
    stats = StressStats()
    stop_health = threading.Event()
    horse_ids = horse_csv if horse_csv is not None else _stress_horse_csv()
    base = url.rsplit("/", 1)[0]
    health_url = f"{base}/health"

    print(f"🚀 Iniciando ráfaga de {usuarios} usuarios en {tiempo_total}s...")
    print(f"Endpoint: {url}")
    print(f"Run ID: {run_id}")
    print(f"CSV caballos (predicción): {horse_ids}")

    health_thread = threading.Thread(
        target=monitor_health,
        args=(health_url, stats, stop_health, health_interval, timeout),
        daemon=True,
    )
    health_thread.start()

    with ThreadPoolExecutor(max_workers=20) as executor:
        futures = []
        for i in range(1, usuarios + 1):
            futures.append(
                executor.submit(
                    simular_usuario,
                    i,
                    url=url,
                    run_id=run_id,
                    stats=stats,
                    timeout=timeout,
                    horse_csv=horse_ids,
                )
            )
            time.sleep(tiempo_total / usuarios)
        for future in as_completed(futures):
            future.result()

    stop_health.set()
    health_thread.join(timeout=timeout)

    total = sum(stats.statuses.values())
    ok = sum(count for status, count in stats.statuses.items() if 200 <= status < 300)
    success_rate = (ok / total * 100) if total else 0.0

    print("\n🏁 Prueba terminada.")
    print(f"Total requests webhook: {total}")
    print(f"Tasa de éxito HTTP 2xx: {success_rate:.2f}%")
    print(f"Status codes: {dict(sorted(stats.statuses.items()))}")
    print(f"Errores de request: {dict(stats.request_errors)}")
    print(f"Health status codes: {dict(sorted(stats.health_statuses.items()))}")
    print(f"Máximo RQ pending observado por /health: {stats.max_rq_pending}")
    print(f"Errores 503 webhook: {stats.statuses.get(503, 0)}")
    return stats


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default=DEFAULT_URL)
    parser.add_argument("--usuarios", type=int, default=NUM_USUARIOS)
    parser.add_argument("--tiempo-total", type=float, default=TIEMPO_TOTAL)
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--health-interval", type=float, default=1.0)
    parser.add_argument(
        "--horse-ids",
        default=None,
        help="CSV de IDs CaballoPrediccion (sobreescribe STRESS_HORSE_IDS)",
    )
    args = parser.parse_args()

    ejecutar_test(
        url=args.url,
        usuarios=args.usuarios,
        tiempo_total=args.tiempo_total,
        timeout=args.timeout,
        health_interval=args.health_interval,
        horse_csv=args.horse_ids,
    )
