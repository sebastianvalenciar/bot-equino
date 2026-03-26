import requests
import json
from config import Config

def enviar_mensaje(to_phone, text_body):
    """Envía un mensaje de texto simple vía WhatsApp Business API"""
    url = f"https://graph.facebook.com/v21.0/{Config.PHONE_NUMBER_ID}/messages"
    headers = {
        "Authorization": f"Bearer {Config.ACCESS_TOKEN}",
        "Content-Type": "application/json"
    }
    payload = {
        "messaging_product": "whatsapp",
        "to": to_phone,
        "type": "text",
        "text": {"body": text_body}
    }
    
    try:
        response = requests.post(url, headers=headers, json=payload)
        response.raise_for_status()
        return response.json()
    except Exception as e:
        print(f"Error enviando mensaje: {e}")
        return None

def enviar_botones(to_phone, text_body, buttons):
    """
    Envía botones de respuesta rápida.
    buttons: lista de strings con los textos de los botones.
    """
    url = f"https://graph.facebook.com/v21.0/{Config.PHONE_NUMBER_ID}/messages"
    headers = {
        "Authorization": f"Bearer {Config.ACCESS_TOKEN}",
        "Content-Type": "application/json"
    }
    
    # Construcción de botones para la API de Meta
    button_objs = []
    for i, btn_text in enumerate(buttons):
        button_objs.append({
            "type": "reply",
            "reply": {
                "id": f"btn_{i}",
                "title": btn_text[:20] # Límite de Meta: 20 caracteres
            }
        })

    payload = {
        "messaging_product": "whatsapp",
        "to": to_phone,
        "type": "interactive",
        "interactive": {
            "type": "button",
            "body": {"text": text_body},
            "action": {"buttons": button_objs}
        }
    }

    try:
        response = requests.post(url, headers=headers, json=payload)
        response.raise_for_status()
        return response.json()
    except Exception as e:
        print(f"Error enviando botones: {e}")
        return None