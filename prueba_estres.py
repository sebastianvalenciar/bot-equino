from __future__ import annotations

import argparse
import itertools
import random
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Any

import requests

DEFAULT_URL = "http://127.0.0.1:10000/webhook"
NUM_USUARIOS = 100
TIEMPO_TOTAL = 20  # Segundos en los que se repartirán las ráfagas

_message_seq = itertools.count(1)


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
) -> None:
    # Generamos un teléfono único para cada "persona"
    telefono = f"573999{id_usuario:06d}"
    nombre = f"Usuario_{id_usuario}"

    session = requests.Session()

    def post(msg):
        payload = build_text_payload(telefono, msg, run_id=run_id)
        post_webhook(session, url, payload, stats, timeout)
        # Pequeña pausa entre pasos del mismo usuario para no "atropellarse" a sí mismo
        time.sleep(random.uniform(0.1, 0.3))

    # --- FLUJO DE REGISTRO ---
    post("Hola")
    post("SI")
    post(nombre)
    post(f"ID-{id_usuario}")
    
    # --- FLUJO DE VOTACIÓN ---
    post("VOTAR")
    # El usuario envía sus 5 puestos (aleatorios del 1 al 100)
    for _ in range(5):
        post(str(random.randint(1, 100)))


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
            stats.add_health(response.status_code, pending if isinstance(pending, int) else None)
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
) -> StressStats:
    run_id = str(time.time_ns())
    stats = StressStats()
    stop_health = threading.Event()
    health_url = url.rsplit("/", 1)[0] + "/health"

    print(f"🚀 Iniciando ráfaga de {usuarios} usuarios en {tiempo_total}s...")
    print(f"Endpoint: {url}")
    print(f"Run ID: {run_id}")

    health_thread = threading.Thread(
        target=monitor_health,
        args=(health_url, stats, stop_health, health_interval, timeout),
        daemon=True,
    )
    health_thread.start()

    # Usamos un Pool de hilos para lanzar a todos al tiempo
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
                )
            )
            # Calculamos el retraso para repartir los 100 en 20 segundos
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
    args = parser.parse_args()

    ejecutar_test(
        url=args.url,
        usuarios=args.usuarios,
        tiempo_total=args.tiempo_total,
        timeout=args.timeout,
        health_interval=args.health_interval,
    )