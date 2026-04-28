import requests
import time

def enviar(telefono, mensaje):
    url = "http://127.0.0.1:5000/webhook"
    payload = {"entry": [{"changes": [{"value": {"messages": [{"from": telefono, "text": {"body": mensaje}}]}}]}]}
    requests.post(url, json=payload)
    print(f"Enviado [{telefono}]: {mensaje}")
    time.sleep(0.5)

# PRUEBA
enviar("573111111111", "Hola")
enviar("573111111111", "SI")
enviar("573111111111", "Sebastian")
enviar("573111111111", "123456")
enviar("573008781862", "ABRIR Gran Final")
enviar("573111111111", "VOTAR")
enviar("573111111111", "10")
enviar("573111111111", "20")
enviar("573111111111", "30")
enviar("573111111111", "40")
enviar("573111111111", "50")
enviar("573008781862", "VEREDICTO 10-20-30-40-50")
enviar("573111111111", "RANKING")