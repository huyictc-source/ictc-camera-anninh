import numpy as np
from fastapi.testclient import TestClient
import main
from app.config import settings
from app.wifi_csi import WiFiCSIEngine, parse_esp_csi_line


def test_parse_esp_csi_line():
    vals = ",".join(str(i % 15) for i in range(128))
    line = f"CSI_DATA,CSI_DATA,AA:BB:CC:DD:EE:FF,-58,11,128,[{vals}]"
    parsed = parse_esp_csi_line(line)
    assert parsed is not None
    rssi, amps = parsed
    assert rssi == -58
    assert len(amps) == 56  # 64 pairs - 8 guard subcarriers


def test_wifi_csi_empty_vs_active_motion():
    eng = WiFiCSIEngine()
    eng.configure(mode="webhook")
    base = np.full(52, 20.0, dtype=np.float32)

    # 1. Phong trong (nhieu nho) -> EMPTY
    for i in range(15):
        eng.ingest_amplitudes(base + np.random.normal(0.0, 0.4, 52), rssi=-52)
    assert eng.get_status()["presence_state"] == "EMPTY"
    assert not eng.is_active_motion()

    # 2. Chuyen dong manh (bien do dao dong lon) -> ACTIVE_MOTION
    for i in range(25):
        delta = 10.0 if (i % 2 == 0) else -10.0
        eng.ingest_amplitudes(base + delta + np.random.normal(0.0, 2.0, 52), rssi=-62)
    st = eng.get_status()
    assert st["presence_state"] == "ACTIVE_MOTION"
    assert st["motion_index"] >= 3.2
    assert eng.is_active_motion()


def test_wifi_csi_api_endpoints():
    old_pin = settings.admin_pin
    settings.admin_pin = ""
    try:
        client = TestClient(main.app)
        assert client.get("/api/status").json()["version"] == "3.3.0"
        assert client.get("/api/wifi-csi/status").status_code == 200
        assert client.get("/api/wifi-csi/ports").status_code == 200

        r_ing = client.post(
            "/api/wifi-csi/ingest",
            json={"node_id": "test-esp32", "rssi": -54, "amplitudes": [20.0 + (i % 3) for i in range(40)]},
        )
        assert r_ing.status_code == 200 and r_ing.json()["ok"] is True

        r_cfg = client.post("/api/wifi-csi/config", json={"mode": "off"})
        assert r_cfg.status_code == 200 and r_cfg.json()["status"]["mode"] == "off"
    finally:
        settings.admin_pin = old_pin
