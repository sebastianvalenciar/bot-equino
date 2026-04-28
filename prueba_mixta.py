"""
Prueba de carga mixta: admin veredicto (cola calculos_pesados) + ráfaga de usuarios (mensajes_whatsapp).

Requiere el servidor en marcha (p. ej. http://127.0.0.1:10000) y ADMIN_PHONE como admin registrado.
"""
import concurrent.futures
import uuid

import requests

# Configuración del entorno local
BASE_URL = "http://127.0.0.1:10000/webhook"
ADMIN_PHONE = "573008781862"  # NUMERO_ADMIN / admin canónico (config.is_admin_sender)


def enviar_mensaje_usuario(i):
    """Simula un mensaje de usuario estándar (Alta Prioridad)"""
    payload = {
        "object": "whatsapp_business_account",
        "entry": [{
            "changes": [{
                "value": {
                    "messaging_product": "whatsapp",
                    "messages": [{
                        "from": f"573{str(i).zfill(7)}",
                        "id": f"wamid.{uuid.uuid4().hex}",
                        "type": "text",
                        "text": {"body": f"{i % 10} {i % 10} {i % 10} {i % 10} {i % 10}"}
                    }]
                }
            }]
        }]
    }
    try:
        r = requests.post(BASE_URL, json=payload, timeout=10)
        return r.status_code
    except Exception as e:
        return str(e)


def disparar_veredicto():
    """Simula comando admin que dispara tarea pesada (Baja Prioridad)"""
    payload = {
        "object": "whatsapp_business_account",
        "entry": [{
            "changes": [{
                "value": {
                    "messaging_product": "whatsapp",
                    "messages": [{
                        "from": ADMIN_PHONE,
                        "id": f"admin.{uuid.uuid4().hex}",
                        "type": "text",
                        "text": {"body": "admin veredicto 1 1,2,3,4,5"}
                    }]
                }
            }]
        }]
    }
    try:
        r = requests.post(BASE_URL, json=payload, timeout=10)
        return r.status_code
    except Exception as e:
        return str(e)


if __name__ == "__main__":
    print("--- INICIANDO PRUEBA DE CARGA MIXTA ---")

    # 1. Encolar trabajo pesado primero
    print("Disparando veredicto masivo...")
    status_admin = disparar_veredicto()
    print(f"Respuesta Admin Webhook: {status_admin}")

    # 2. Inundar con mensajes de usuario
    print("Iniciando ráfaga concurrente de 500 mensajes...")
    with concurrent.futures.ThreadPoolExecutor(max_workers=25) as executor:
        results = list(executor.map(enviar_mensaje_usuario, range(500)))

    exitos = results.count(200)
    print(f"Resultados: {exitos}/500 peticiones exitosas (200 OK).")
    print("--- PRUEBA FINALIZADA ---")
