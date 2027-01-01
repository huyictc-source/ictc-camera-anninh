from fastapi.testclient import TestClient
import main
from app.auth import hash_pin, reset_rate_limit
from app.config import settings
from app.licensing import generate_license_key, get_machine_hwid, verify_license_key


def test_updater_rejects_untrusted_url():
    """SEC-01: Khong cho phep tai file .exe tu URL ngoai kho phat hanh chinh thuc."""
    old_pin = settings.admin_pin
    settings.admin_pin = ""
    try:
        client = TestClient(main.app)
        r = client.post(
            "/api/update/download",
            json={"download_url": "https://evil.example.com/malware.exe", "asset_name": "malware.exe"},
        )
        assert r.status_code == 400
    finally:
        settings.admin_pin = old_pin


def test_rbac_blocks_guard_and_masks_secrets():
    """SEC-02: Bao ve /api/settings, /api/system/backup, /api/update/download bang RBAC + che mat na token."""
    old_adm, old_grd, old_vlm = settings.admin_pin, settings.guard_pin, settings.vlm_api_key
    reset_rate_limit()
    settings.admin_pin = hash_pin("123456")
    settings.guard_pin = hash_pin("0000")
    settings.vlm_api_key = "AIza-SECRET-TEST-KEY"
    try:
        client = TestClient(main.app)

        # Khong co token -> 403
        assert client.get("/api/settings").status_code == 403
        assert client.get("/api/system/backup").status_code == 403

        # Dang nhap Guard -> bi chan cac API Admin (403)
        r_grd = client.post("/api/auth/login", json={"pin": "0000"})
        assert r_grd.status_code == 200 and r_grd.json()["role"] == "guard"
        grd_headers = {"X-ICTC-Token": r_grd.json()["token"]}
        assert client.get("/api/settings", headers=grd_headers).status_code == 403
        assert client.get("/api/system/backup", headers=grd_headers).status_code == 403

        # Dang nhap Admin -> duoc phep va secret phai duoc che mat na
        r_adm = client.post("/api/auth/login", json={"pin": "123456"})
        assert r_adm.status_code == 200 and r_adm.json()["role"] == "admin"
        adm_headers = {"X-ICTC-Token": r_adm.json()["token"]}
        s_res = client.get("/api/settings", headers=adm_headers)
        assert s_res.status_code == 200
        assert s_res.json()["VLM_API_KEY"] == "••••••••"
    finally:
        settings.admin_pin, settings.guard_pin, settings.vlm_api_key = old_adm, old_grd, old_vlm
        reset_rate_limit()


def test_pin_brute_force_rate_limit():
    """SEC-04: Nhap sai PIN 5 lan lien tiep phai tra 429 khoa tam thoi."""
    old_adm = settings.admin_pin
    reset_rate_limit()
    settings.admin_pin = hash_pin("654321")
    try:
        client = TestClient(main.app)
        for _ in range(4):
            assert client.post("/api/auth/login", json={"pin": "999999"}).status_code == 401
        r5 = client.post("/api/auth/login", json={"pin": "999999"})
        assert r5.status_code == 429
    finally:
        settings.admin_pin = old_adm
        reset_rate_limit()


def test_license_hwid_roundtrip():
    hwid = get_machine_hwid()
    key = generate_license_key(hwid, tier="PRO", days=365)
    ok, info = verify_license_key(key, hwid)
    assert ok and info["tier"] == "PRO"
    bad_ok, _ = verify_license_key(key[:-2] + "XX", hwid)
    assert not bad_ok
