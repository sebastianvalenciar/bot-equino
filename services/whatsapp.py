import requests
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

    buttons: lista de tuplas (id, titulo).
        id     – identificador que llega de vuelta en button_reply.id
        titulo – texto visible en el botón (máx. 20 caracteres, límite de Meta)
    """
    url = f"https://graph.facebook.com/v21.0/{Config.PHONE_NUMBER_ID}/messages"
    headers = {
        "Authorization": f"Bearer {Config.ACCESS_TOKEN}",
        "Content-Type": "application/json"
    }

    # Construcción de botones para la API de Meta
    button_objs = []
    for btn_id, btn_title in buttons[:3]:   # Meta permite máximo 3 botones
        button_objs.append({
            "type": "reply",
            "reply": {
                "id": str(btn_id),
                "title": str(btn_title)[:20]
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


def enviar_lista(
    to_phone: str,
    header: str,
    cuerpo: str,
    btn_text: str,
    items: list,
) -> None:
    """
    Envía un mensaje de lista interactiva (tipo 'list') de WhatsApp.
    Úsalo cuando haya más de 3 opciones (botones sólo admiten hasta 3).

    items  : lista de tuplas (id, titulo) — Meta permite hasta 10 filas.
    header : texto de cabecera (máx. 60 caracteres).
    btn_text: texto del botón CTA que despliega la lista (máx. 20 caracteres).
    """
    url = f"https://graph.facebook.com/v21.0/{Config.PHONE_NUMBER_ID}/messages"
    headers = {
        "Authorization": f"Bearer {Config.ACCESS_TOKEN}",
        "Content-Type": "application/json",
    }
    rows = [
        {"id": str(item_id), "title": str(title)[:24]}
        for item_id, title in items[:10]
    ]
    payload = {
        "messaging_product": "whatsapp",
        "to": to_phone,
        "type": "interactive",
        "interactive": {
            "type": "list",
            "header": {"type": "text", "text": str(header)[:60]},
            "body": {"text": str(cuerpo)},
            "action": {
                "button": str(btn_text)[:20],
                "sections": [{"title": "Opciones", "rows": rows}],
            },
        },
    }
    try:
        response = requests.post(url, headers=headers, json=payload)
        response.raise_for_status()
        return response.json()
    except Exception as e:
        print(f"Error enviando lista: {e}")
        return None


def enviar_menu_principal(to_phone: str) -> None:
    """Envía el menú principal de la Feria Equina con las 3 opciones de acción."""
    enviar_botones(
        to_phone,
        "🐴 *Menú Principal*\n¿Qué deseas hacer?",
        [
            ("btn_ranking",    "Conoce el ranking"),
            ("btn_trivia",     "Mide tu conocimiento"),
            ("btn_prediccion", "¿Quién ganará?"),
        ],
    )