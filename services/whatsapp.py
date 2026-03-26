import requests

from config import ACCESS_TOKEN, PHONE_ID


def enviar_mensaje(telefono, texto):
    url = f"https://graph.facebook.com/v18.0/{PHONE_ID}/messages"
    headers = {
        "Authorization": f"Bearer {ACCESS_TOKEN}",
        "Content-Type": "application/json",
    }
    data = {
        "messaging_product": "whatsapp",
        "to": telefono,
        "type": "text",
        "text": {"body": texto},
    }
    requests.post(url, json=data, headers=headers, timeout=30)


def enviar_botones(telefono, texto, botones):
    url = f"https://graph.facebook.com/v18.0/{PHONE_ID}/messages"
    headers = {
        "Authorization": f"Bearer {ACCESS_TOKEN}",
        "Content-Type": "application/json",
    }
    buttons_json = [
        {"type": "reply", "reply": {"id": boton_id, "title": titulo[:20]}}
        for boton_id, titulo in botones[:3]
    ]
    data = {
        "messaging_product": "whatsapp",
        "to": telefono,
        "type": "interactive",
        "interactive": {
            "type": "button",
            "body": {"text": texto},
            "action": {"buttons": buttons_json},
        },
    }
    requests.post(url, json=data, headers=headers, timeout=30)
