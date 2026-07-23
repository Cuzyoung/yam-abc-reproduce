"""M5: GUI backend smoke test against a mock session (no hardware)."""

import time

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from yam_abc_reproduce.config import CameraConfig, RobotConfig, StationConfig  # noqa: E402
from yam_abc_reproduce.gui.server import create_app  # noqa: E402


@pytest.fixture
def client(tmp_path):
    cfg = StationConfig(
        robot=RobotConfig(type="mock", num_arm_joints=6),
        cameras=[CameraConfig(name="top", type="mock", role="top", mode="mono")],
        control_hz=200.0,
        save_root=str(tmp_path / "episodes"),
    )
    app = create_app(cfg, mock=True)
    with TestClient(app) as c:
        yield c


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["mock"] is True


def test_teleop_record_and_preview(client):
    assert client.post("/api/collect/start-teleop").json()["teleop_running"] is True
    time.sleep(0.2)  # let the loop push some frames

    # Live JPEG preview is served.
    img = client.get("/api/cameras/top/preview.jpg")
    assert img.status_code == 200
    assert img.headers["content-type"] == "image/jpeg"
    assert img.content[:2] == b"\xff\xd8"  # JPEG magic

    # Record a short episode.
    assert "episode" in client.post(
        "/api/collect/start-recording", json={"task_name": "pp"}
    ).json()
    time.sleep(0.2)
    res = client.post("/api/collect/stop-recording").json()
    assert res["frames"] > 0

    client.post("/api/collect/stop-teleop")
    assert client.get("/api/collect/episodes").json()["count"] == 1


def test_ws_status(client):
    with client.websocket_connect("/ws") as ws:
        s = ws.receive_json()
        assert "teleop_running" in s and "cameras" in s


def test_job_lifecycle(client):
    job = client.post("/api/jobs", json={"kind": "train", "params": {"steps": 3}}).json()
    jid = job["id"]
    # Wait for the stub job to emit logs and exit.
    deadline = time.time() + 5
    logs = []
    while time.time() < deadline:
        logs = client.get(f"/api/jobs/{jid}/logs").json()["lines"]
        if client.get(f"/api/jobs/{jid}").json()["status"] == "exited":
            break
        time.sleep(0.2)
    assert any("step" in line for line in logs)
    assert client.post(f"/api/jobs/{jid}/stop").json()["stopped"] is True


def test_estop(client):
    client.post("/api/collect/start-teleop")
    r = client.post("/api/estop").json()
    assert r["estopped"] is True
    assert client.get("/api/collect/status").json()["estopped"] is True
