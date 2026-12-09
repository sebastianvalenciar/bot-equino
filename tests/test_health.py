from __future__ import annotations

import logging
import importlib
from unittest.mock import MagicMock


def test_health_ok(client, mock_queue):
    mock_queue.__len__.return_value = 3

    resp = client.get("/health")

    assert resp.status_code == 200
    body = resp.get_json()
    assert body["status"] == "ok"
    assert body["checks"]["postgresql"]["status"] == "ok"
    assert body["checks"]["redis"]["status"] == "ok"
    assert body["checks"]["rq"]["pending"] == 3


def test_health_warns_when_rq_backlog_exceeds_threshold(client, mock_queue, caplog):
    mock_queue.__len__.return_value = 101

    with caplog.at_level(logging.WARNING, logger="bot.equino.app"):
        resp = client.get("/health")

    assert resp.status_code == 200
    assert any(
        record.__dict__.get("event") == "rq.queue_backlog"
        and record.__dict__.get("pending") == 101
        for record in caplog.records
    )


def test_health_redis_error_returns_503(client, monkeypatch):
    def boom():
        redis_client = MagicMock()
        redis_client.ping.side_effect = RuntimeError("redis down")
        return redis_client

    queue_client = importlib.import_module("services.queue_client")
    monkeypatch.setattr(queue_client, "get_redis", boom)

    resp = client.get("/health")

    assert resp.status_code == 503
    assert resp.get_json()["checks"]["redis"]["status"] == "error"


def test_stats_ok(client):
    resp = client.get("/stats")

    assert resp.status_code == 200
    body = resp.get_json()
    assert body["status"] == "ok"
    stats = body["stats"]
    assert "usuarios_registrados" in stats
    assert "total_predicciones" in stats
    assert "predicciones_hoy" in stats
    assert "categorias" in stats
    assert "total_puntos_otorgados" in stats
