"""The local server has no sign-in, so other sites and the files it writes must get nothing."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from agentgymnasium.app import app
from agentgymnasium.core.paths import data_dir
from agentgymnasium.services import api_keys, preset_service, workspace_config_service

KEY = "sk-test-do-not-store-1234567890"


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


def _config_with_key():
    config = workspace_config_service.default_workspace_config()
    config.llm_connection.api_key = KEY
    config.agents.participants[0].api_key = KEY
    return config


def test_another_host_name_is_refused(client, monkeypatch):
    monkeypatch.delenv("AGENTGYMNASIUM_ALLOWED_HOSTS", raising=False)
    local = {"host": "127.0.0.1:8000"}
    assert client.get("/api/health", headers=local).status_code == 200
    assert client.get("/api/health", headers={"host": "[::1]:8000"}).status_code == 200
    rebound = client.get("/api/setup/workspace-config", headers={"host": "evil.example.com"})
    assert rebound.status_code == 403


def test_another_site_cannot_change_anything(client):
    body = {"name": "from-elsewhere", "config": _config_with_key().model_dump(mode="json")}
    for origin in ("https://evil.example.com", "null"):
        response = client.post("/api/setup/save-preset", json=body, headers={"origin": origin})
        assert response.status_code == 403
    with pytest.raises(WebSocketDisconnect) as refused:
        with client.websocket_connect("/ws/runs/x", headers={"origin": "https://evil.example.com"}):
            pass
    assert refused.value.code == 1008


def test_allowed_hosts_can_be_widened(client, monkeypatch):
    monkeypatch.setenv("AGENTGYMNASIUM_ALLOWED_HOSTS", "gym.lan")
    assert client.get("/api/health", headers={"host": "gym.lan:8000"}).status_code == 200
    monkeypatch.setenv("AGENTGYMNASIUM_ALLOWED_HOSTS", "*")
    assert client.get("/api/health", headers={"host": "anything"}).status_code == 200


def test_unknown_api_path_is_not_the_web_page(client):
    for path in ("/api/nope", "/api/runs/x/y/z/nope", "/ws/nope"):
        assert client.get(path).status_code == 404


def test_typed_key_is_never_written_or_returned(client):
    config = _config_with_key().model_dump(mode="json")
    saved = client.post("/api/setup/workspace-config", json={"config": config})
    loaded = client.get("/api/setup/workspace-config")
    preset = client.post("/api/setup/save-preset", json={"name": "keyless", "config": config})
    for response in (saved, loaded, preset):
        assert response.status_code == 200
        assert KEY not in response.text
    assert loaded.json()["config"]["llm_connection"]["api_key"] == "saved:connection"
    for path in data_dir().rglob("*.json"):
        assert KEY not in path.read_text(encoding="utf-8"), path
    # The provider still gets the key that the placeholder stands for.
    assert api_keys.resolve("saved:connection") == KEY
    assert api_keys.resolve(loaded.json()["config"]["agents"]["participants"][0]["api_key"]) == KEY


def test_old_config_file_loses_its_key_and_impossible_limits():
    config = _config_with_key()
    config.constraints.max_attempts = 50
    config.constraints.simulation_duration_seconds = 180
    path = workspace_config_service.workspace_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(config.model_dump_json(), encoding="utf-8")

    loaded, _ = workspace_config_service.load_workspace_config()

    assert KEY not in path.read_text(encoding="utf-8")
    assert loaded.llm_connection.api_key == "saved:connection"
    assert loaded.constraints.max_attempts == 8
    assert loaded.constraints.simulation_duration_seconds == 60


def test_a_key_that_is_gone_is_not_shown_as_saved():
    config = workspace_config_service.default_workspace_config()
    config.llm_connection.api_key = "saved:agent:someone-from-before-a-restart"
    assert api_keys.keep(config).llm_connection.api_key is None
    assert api_keys.resolve("saved:agent:someone-from-before-a-restart") is None


def test_preset_file_has_no_key():
    path = preset_service.save_preset("no key here", _config_with_key())
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    assert KEY not in text and "saved:" not in text
