import pytest

from services.handler import procesar_tarea_mensaje

VALID_MESSAGE_PAYLOAD = {
    "object": "whatsapp_business_account",
    "entry": [
        {
            "id": "WABA_ID",
            "changes": [
                {
                    "field": "messages",
                    "value": {
                        "messages": [
                            {
                                "from": "573001234567890",
                                "type": "text",
                                "text": {"body": "hola"},
                            }
                        ]
                    },
                }
            ],
        }
    ],
}


def test_webhook_post_sin_mensajes_no_encola(client, mock_queue):
    resp = client.post("/webhook", json={"object": "whatsapp_business_account"})
    assert resp.status_code == 200
    assert resp.get_json() == {"status": "ignored", "reason": "no_inbound_messages"}
    mock_queue.enqueue.assert_not_called()


def test_webhook_post_encola_cuando_hay_mensaje(client, mock_queue):
    resp = client.post("/webhook", json=VALID_MESSAGE_PAYLOAD)
    assert resp.status_code == 200
    assert resp.get_json() == {"status": "enqueued"}
    mock_queue.enqueue.assert_called_once_with(procesar_tarea_mensaje, VALID_MESSAGE_PAYLOAD)


def test_webhook_json_invalido_400(client, mock_queue):
    resp = client.post("/webhook", json={})
    assert resp.status_code == 400
    mock_queue.enqueue.assert_not_called()


def test_webhook_sin_json_400(client, mock_queue):
    resp = client.post("/webhook", data="not-json", content_type="text/plain")
    assert resp.status_code == 400
    mock_queue.enqueue.assert_not_called()


@pytest.mark.skip(reason="Sin Redis real no provoca RedisError tras reintentos.")
def test_webhook_redis_down_503_placeholder():
    """Ejecutar en integración con Redis pausado (docker pause)."""
    assert True
