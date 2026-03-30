import requests
import threading
import random
import time
from concurrent.futures import ThreadPoolExecutor

URL = "URL = "http://127.0.0.1:10000/webhook"
NUM_USUARIOS = 100
TIEMPO_TOTAL = 20 # Segundos en los que se repartirán las ráfagas

def simular_usuario(id_usuario):
    # Generamos un teléfono único para cada "persona"
    telefono = f"573999{id_usuario:06d}"
    nombre = f"Usuario_{id_usuario}"
    
    def post(msg):
        payload = {"entry": [{"changes": [{"value": {"messages": [{"from": telefono, "text": {"body": msg}}]}}]}]}
        try:
            requests.post(URL, json=payload, timeout=5)
        except:
            pass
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

def ejecutar_test():
    print(f"🚀 Iniciando ráfaga de {NUM_USUARIOS} usuarios en {TIEMPO_TOTAL}s...")
    
    # El Administrador abre la categoría primero
    admin_payload = {"entry": [{"changes": [{"value": {"messages": [{"from": "573008781862", "text": {"body": "ABRIR Categoria Estres"}}]}}]}]}
    requests.post(URL, json=admin_payload)
    
    # Usamos un Pool de hilos para lanzar a todos al tiempo
    with ThreadPoolExecutor(max_workers=20) as executor:
        for i in range(1, NUM_USUARIOS + 1):
            executor.submit(simular_usuario, i)
            # Calculamos el retraso para repartir los 100 en 20 segundos
            time.sleep(TIEMPO_TOTAL / NUM_USUARIOS)

    print("\n✅ ¡Ráfaga completada! Ahora enviando veredicto...")
    
    # El Administrador da un veredicto aleatorio para cerrar
    veredicto = "10-20-30-40-50"
    admin_final = {"entry": [{"changes": [{"value": {"messages": [{"from": "573008781862", "text": {"body": f"VEREDICTO {veredicto}"}}]}}]}]}
    requests.post(URL, json=admin_final)
    
    print(f"🏁 Prueba terminada. Revisa la terminal del Cerebro para ver si hubo errores.")

if __name__ == "__main__":
    ejecutar_test()