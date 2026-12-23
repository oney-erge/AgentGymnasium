from fastapi.testclient import TestClient

from agentgymnasium.app import app
from agentgymnasium.services import run_service
from agentgymnasium.services.design_trials import bridge_example


def test_bridge_pair_has_opposite_outcomes_and_causal_evidence():
    fail = bridge_example(60)
    win = bridge_example(70)
    assert fail["score"].success is False
    assert 7 < fail["score"].metrics["first_fall_s"] < 8
    assert "last_supported_x_m" in fail["score"].metrics
    assert fail["score"].metrics["deck_end_x_m"] == fail["endpoint_m"][0]
    assert win["score"].success is True
    assert win["score"].metrics["goal_time_s"] < 8
    assert win["length_m"] > fail["length_m"]
    client = TestClient(app)
    assert client.get("/api/bridge-comparison/v1?deck=24").status_code == 422
    replay = client.get("/api/bridge-comparison/v1/replay?deck=60")
    assert replay.status_code == 200
    assert "AGENTGYMNASIUM_BRIDGE_PAIR" in replay.text


def test_saved_design_trial_preserves_original_and_records_provenance():
    from agentgymnasium.agents.runner import _inject_challenge_goal, _seed_scaffold, _seed_world
    from agentgymnasium.core.schemas.design import DesignSpec
    from agentgymnasium.services.challenge_pack import case_config
    from agentgymnasium.services.preset_service import get_scenario_preset

    config = case_config("bridge_builder-standard")
    design = DesignSpec()
    _seed_world(design, config)
    _seed_scaffold(design, get_scenario_preset("bridge_builder"))
    _inject_challenge_goal(config, design)
    source_id = run_service.create_run_from_design(design, config.world, 8, config)
    client = TestClient(app)
    endpoint = f"/api/runs/{source_id}/test-design"
    assert client.get(endpoint).json()["beams"] == []
    assert client.post(endpoint, json={"beam_id": "crate", "length_percent": 60}).status_code == 422
    response = client.post(endpoint, json={"gravity": -7})
    assert response.status_code == 200
    trial_id = response.json()["run_id"]
    provenance = client.get(f"/api/runs/{trial_id}/config").json()["provenance"]
    assert provenance["source_run_id"] == source_id
    assert provenance["source_design_sha256"] == provenance["design_sha256"]
    assert provenance["changes"]["gravity_before"] == -9.81
    assert provenance["changes"]["gravity_after"] == -7
    assert run_service.get_launch_config(source_id).world.gravity == -9.81
