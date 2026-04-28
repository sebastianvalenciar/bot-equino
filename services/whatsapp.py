import logging
import os

import requests

logger = logging.getLogger(__name__)


def _mock_meta_response(payload: dict) -> requests.Response | None:
    # Evaluación determinista: previene fallos por comillas inyectadas o espacios de YAML
    estado_mock = str(os.getenv("MOCK_META", "false")).strip().replace('"', '').replace("'", "").lower()
    
    if estado_mock in ["true", "1", "yes", "t"]:
        logger.info("event=meta.mock_send payload=%s", payload)
        mock_resp = requests.Response()
        mock_resp.status_code = 200
        mock_resp._content = b'{"messages": [{"id": "mid.mock"}]}'
        return mock_resp
    return None


def _meta_url() -> str:
    """Construye la URL del endpoint de Meta leyendo META_PHONE_ID en tiempo
    de ejecución (no en importación) para evitar que quede None si load_dotenv()
    aún no se había ejecutado cuando este módulo fue importado por primera vez."""
    phone_id = os.getenv("META_PHONE_ID")
    if not phone_id:
        raise EnvironmentError(
            "[whatsapp] META_PHONE_ID no está definida en el entorno. "
            "Revisa el archivo .env o las variables del servicio."
        )
    return f"https://graph.facebook.com/v21.0/{phone_id}/messages"


def _auth_headers() -> dict:
    """Devuelve los headers de autorización leyendo META_ACCESS_TOKEN en tiempo
    de ejecución, por la misma razón que _meta_url()."""
    token = os.getenv("META_ACCESS_TOKEN")
    if not token:
        raise EnvironmentError(
            "[whatsapp] META_ACCESS_TOKEN no está definida en el entorno. "
            "Revisa el archivo .env o las variables del servicio."
        )
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


def procesar_busqueda_asociacion(
    wa_id: str,
    asociaciones: list[dict],
) -> tuple[dict, str]:
    """
    Construye el payload JSON de la API de Meta según el número de coincidencias.

    ``asociaciones`` son diccionarios con al menos ``id`` (PK en BD) y ``nombre``.

    Retorna ``(payload, nuevo_estado)``:
        · 0 resultados → texto de error, ``reg_buscar_asoc``
        · 1–3 → interactive ``button`` (ids = PK), ``reg_selec_asoc``
        · 4–10 → interactive ``list``, ``reg_selec_asoc``
        · >10 → texto de error, ``reg_buscar_asoc``
    """
    n = len(asociaciones)
    if n == 0:
        body = (
            "No encontré asociaciones con esas letras. "
            "Intenta de nuevo con otra parte del nombre "
            "(ej: *occ* para acercarte a una asociación)."
        )
        return (
            {
                "messaging_product": "whatsapp",
                "to": wa_id,
                "type": "text",
                "text": {"body": body},
            },
            "reg_buscar_asoc",
        )

    if n > 10:
        body = (
            "Hay demasiados resultados para mostrar. "
            "Escribe más letras y refina el prefijo de búsqueda."
        )
        return (
            {
                "messaging_product": "whatsapp",
                "to": wa_id,
                "type": "text",
                "text": {"body": body},
            },
            "reg_buscar_asoc",
        )

    if 1 <= n <= 3:
        button_objs = []
        for a in asociaciones[:3]:
            bid = str(int(a["id"]))
            title = str(a.get("nombre", ""))[:20]
            button_objs.append(
                {
                    "type": "reply",
                    "reply": {"id": bid, "title": title},
                }
            )
        payload = {
            "messaging_product": "whatsapp",
            "to": wa_id,
            "type": "interactive",
            "interactive": {
                "type": "button",
                "body": {"text": "🏛️ Selecciona tu asociación:"},
                "action": {"buttons": button_objs},
            },
        }
        return payload, "reg_selec_asoc"

    rows = [
        {
            "id": str(int(a["id"])),
            "title": str(a.get("nombre", ""))[:24],
        }
        for a in asociaciones[:10]
    ]
    payload = {
        "messaging_product": "whatsapp",
        "to": wa_id,
        "type": "interactive",
        "interactive": {
            "type": "list",
            "header": {"type": "text", "text": "Asociaciones"[:60]},
            "body": {"text": "🏛️ Elige tu asociación en la lista:"},
            "action": {
                "button": "Ver asociaciones"[:20],
                "sections": [{"title": "Resultados", "rows": rows}],
            },
        },
    }
    return payload, "reg_selec_asoc"


def enviar_payload_whatsapp(to_phone: str, payload: dict):
    """Envía un payload ya armado (text o interactive) a la API de Graph."""
    out = dict(payload)
    out.setdefault("messaging_product", "whatsapp")
    out["to"] = to_phone
    mock_resp = _mock_meta_response(out)
    if mock_resp is not None:
        try:
            mock_resp.raise_for_status()
            return mock_resp.json()
        except Exception as e:
            print(f"Error enviando payload: {e}")
            return None
    url = _meta_url()
    headers = _auth_headers()
    try:
        response = requests.post(url, headers=headers, json=out)
        response.raise_for_status()
        return response.json()
    except Exception as e:
        print(f"Error enviando payload: {e}")
        return None


def enviar_mensaje(to_phone, text_body):
    """Envía un mensaje de texto simple vía WhatsApp Business API"""
    payload = {
        "messaging_product": "whatsapp",
        "to": to_phone,
        "type": "text",
        "text": {"body": text_body}
    }
    mock_resp = _mock_meta_response(payload)
    if mock_resp is not None:
        try:
            mock_resp.raise_for_status()
            return mock_resp.json()
        except Exception as e:
            print(f"Error enviando mensaje: {e}")
            return None
    url = _meta_url()
    headers = _auth_headers()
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

    mock_resp = _mock_meta_response(payload)
    if mock_resp is not None:
        try:
            mock_resp.raise_for_status()
            return mock_resp.json()
        except Exception as e:
            print(f"Error enviando botones: {e}")
            return None
    url = _meta_url()
    headers = _auth_headers()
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
    mock_resp = _mock_meta_response(payload)
    if mock_resp is not None:
        try:
            mock_resp.raise_for_status()
            return mock_resp.json()
        except Exception as e:
            print(f"Error enviando lista: {e}")
            return None
    url = _meta_url()
    headers = _auth_headers()
    try:
        response = requests.post(url, headers=headers, json=payload)
        response.raise_for_status()
        return response.json()
    except Exception as e:
        print(f"Error enviando lista: {e}")
        return None


def enviar_lista_paginada(
    to_phone: str,
    categoria_nombre: str,
    puesto_label: str,
    items: list,
    page: int = 0,
) -> None:
    """
    Envía una página de lista interactiva de caballos con soporte de paginación.

    Contrato de IDs de fila:
      · Caballo:    'caballo_{id}'   → handle_pred_flow extrae el ID y valida
      · Siguiente:  'page_{page+1}' → handle_pred_flow reenvía la página sin tocar el estado

    items : lista de (id, nombre) con TODOS los caballos disponibles (ya filtrados).
            La función hace el slice internamente para que la paginación sea stateless.

    Límite de Meta: máximo 10 filas por sección. Se usan 9 caballos + 1 fila de
    navegación cuando hay más, cumpliendo el límite sin truncar silenciosamente.
    """
    _PAGE_SIZE = 9
    start = page * _PAGE_SIZE
    end   = start + _PAGE_SIZE
    total = len(items)
    slice_items = items[start:end]

    if not slice_items:
        return

    rows = [
        {"id": f"caballo_{c_id}", "title": str(title)[:24]}
        for c_id, title in slice_items
    ]

    if total > end:
        rows.append({
            "id":          f"page_{page + 1}",
            "title":       "Ver más ejemplares ➡️",
            "description": f"Página siguiente · {total - end} restantes",
        })

    page_suffix = f" · pág. {page + 1}" if page > 0 else ""
    payload = {
        "messaging_product": "whatsapp",
        "to": to_phone,
        "type": "interactive",
        "interactive": {
            "type": "list",
            "header": {"type": "text", "text": str(categoria_nombre)[:60]},
            "body": {
                "text": (
                    f"🏇 Elige el caballo para el puesto *{puesto_label}*{page_suffix}\n\n"
                    f"*Categoría:* {categoria_nombre}"
                )
            },
            "action": {
                "button": "Ver caballos",
                "sections": [
                    {
                        "title": f"Ejemplares — pág. {page + 1}",
                        "rows": rows,
                    }
                ],
            },
        },
    }

    mock_resp = _mock_meta_response(payload)
    if mock_resp is not None:
        try:
            mock_resp.raise_for_status()
        except Exception as exc:
            print(f"[whatsapp] Error enviando lista paginada (pág. {page}): {exc}", flush=True)
        return

    url = _meta_url()
    headers = _auth_headers()
    try:
        response = requests.post(url, headers=headers, json=payload)
        response.raise_for_status()
    except Exception as exc:
        print(f"[whatsapp] Error enviando lista paginada (pág. {page}): {exc}", flush=True)


def enviar_menu_principal(to_phone: str) -> None:
    """Envía el menú principal de la Feria Equina con las 3 opciones de acción."""
    enviar_botones(
        to_phone,
        "🐴 *Menú Principal*\n¿Qué deseas hacer?",
        [
            ("btn_ranking",    "🏆 Ranking"),
            ("btn_trivia",     "Mide tu conocimiento"),
            ("btn_prediccion", "¿Quién ganará?"),
        ],
    )