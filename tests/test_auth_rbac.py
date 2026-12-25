"""Production multi-user tests: auth, RBAC, consent codes, revocation, media upload, and audit logs."""
import importlib
import shutil

from fastapi.testclient import TestClient


def _auth_app(tmp_path, monkeypatch):
    monkeypatch.setenv("SPA_DB_PATH", str(tmp_path / "prod.db"))
    monkeypatch.setenv("SPA_REQUIRE_AUTH", "1")
    monkeypatch.delenv("SPA_PUBLIC_DEMO", raising=False)
    import spa.api as api

    importlib.reload(api)
    return api


def test_unauthenticated_requests_are_rejected(tmp_path, monkeypatch):
    api = _auth_app(tmp_path, monkeypatch)
    c = TestClient(api.app)
    assert c.get("/api/health").json()["require_auth"] is True
    assert c.get("/login").status_code == 200
    assert c.get("/api/auth/me").status_code == 401
    assert c.get("/api/entries").status_code == 401
    assert c.get("/api/doctor/card").status_code == 401
    assert c.get("/api/profile").status_code == 401


def test_multi_patient_multi_doctor_consent_media_and_revocation(tmp_path, monkeypatch):
    api = _auth_app(tmp_path, monkeypatch)
    alice_id = ""
    try:
        pat_a = TestClient(api.app)
        pat_b = TestClient(api.app)
        doc_1 = TestClient(api.app)
        doc_2 = TestClient(api.app)

        r = pat_a.post("/api/auth/register", json={
            "email": "alice@test.tn", "password": "Password123!", "role": "patient", "display_name": "Alice"
        })
        assert r.status_code == 200
        alice_id = r.json()["user"]["id"]

        r = pat_b.post("/api/auth/register", json={
            "email": "bob@test.tn", "password": "Password123!", "role": "patient", "display_name": "Bob"
        })
        assert r.status_code == 200

        r = doc_1.post("/api/auth/register", json={
            "email": "doc1@test.tn", "password": "Password123!", "role": "doctor", "display_name": "Dr. One"
        })
        assert r.status_code == 200
        doc1_id = r.json()["user"]["id"]

        r = doc_2.post("/api/auth/register", json={
            "email": "doc2@test.tn", "password": "Password123!", "role": "doctor", "display_name": "Dr. Two"
        })
        assert r.status_code == 200

        # Patient A updates profile & allergies, logs an entry, and uploads a photo.
        assert pat_a.put("/api/profile", json={"age": 40, "allergies_text": "Pénicilline"}).status_code == 200
        assert pat_a.post("/api/entries", json={"text": "fatigue 7/10, slept 5 hours", "date": "2026-12-01"}).status_code == 200

        png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
        up = pat_a.post(
            "/api/media/upload",
            files={"file": ("test.png", png_bytes, "image/png")},
            data={"date": "2026-12-01", "time": "10:00", "note": "Ordonnance"},
        )
        assert up.status_code == 200
        att_id = up.json()["attachment"]["id"]

        # Patient A generates a share code; Doctor 1 redeems it; Doctor 2 cannot reuse it.
        code = pat_a.post("/api/patient/share-code").json()["code"]
        assert doc_1.post("/api/doctor/link", json={"code": code}).status_code == 200
        assert doc_2.post("/api/doctor/link", json={"code": code}).status_code == 400

        # Doctor 1 sees Alice (including allergies & uploaded photo); Doctor 2 is blocked (403).
        patients_1 = doc_1.get("/api/doctor/patients").json()["patients"]
        assert len(patients_1) == 1 and patients_1[0]["patient_id"] == alice_id
        assert doc_2.get("/api/doctor/patients").json()["patients"] == []

        card = doc_1.get("/api/doctor/card", headers={"X-Patient-Id": alice_id})
        assert card.status_code == 200 and card.json()["allergies"] == "Pénicilline"

        assert doc_2.get("/api/doctor/card", headers={"X-Patient-Id": alice_id}).status_code == 403
        assert doc_2.get("/api/entries", headers={"X-Patient-Id": alice_id}).status_code == 403
        assert doc_2.get(f"/api/media/{att_id}?patient_id={alice_id}").status_code == 403

        # Doctor 1 can stream Alice's photo and ask on an isolated doctor-patient thread, but cannot edit her record.
        media_res = doc_1.get(f"/api/media/{att_id}?patient_id={alice_id}")
        assert media_res.status_code == 200 and media_res.content == png_bytes
        assert doc_1.post("/api/doctor/ask", headers={"X-Patient-Id": alice_id}, json={"question": "Quels sont les motifs ?"}).status_code == 200
        assert doc_1.put("/api/profile", headers={"X-Patient-Id": alice_id}, json={"age": 99}).status_code == 403
        assert doc_1.post("/api/entries", headers={"X-Patient-Id": alice_id}, json={"text": "fake"}).status_code == 403

        # Audit log captured Doctor 1's access, and Alice can revoke Doctor 1 immediately.
        logs = pat_a.get("/api/audit").json()["logs"]
        actions = {l["action"] for l in logs}
        assert {"view_card", "view_media", "doctor_ask"} <= actions

        assert pat_a.delete(f"/api/patient/doctors/{doc1_id}").status_code == 200
        assert doc_1.get("/api/doctor/card", headers={"X-Patient-Id": alice_id}).status_code == 403

        # Logout invalidates session cookie.
        assert pat_b.post("/api/auth/logout").status_code == 200
        assert pat_b.get("/api/auth/me").status_code == 401
    finally:
        if alice_id:
            shutil.rmtree(api.MEDIA_ROOT / "uploads" / alice_id, ignore_errors=True)
        monkeypatch.setenv("SPA_REQUIRE_AUTH", "0")
        importlib.reload(api)


def test_demo_accounts_seed_isolates_doctors(tmp_path, monkeypatch):
    api = _auth_app(tmp_path, monkeypatch)
    try:
        c = TestClient(api.app)
        assert c.post("/api/seed/demo-accounts").status_code == 200

        amine = TestClient(api.app)
        leila = TestClient(api.app)
        assert amine.post("/api/auth/login", json={"email": "dr.amine@demo.wa3y", "password": "DemoPass123!"}).status_code == 200
        assert leila.post("/api/auth/login", json={"email": "dr.leila@demo.wa3y", "password": "DemoPass123!"}).status_code == 200

        amine_ids = {p["patient_id"] for p in amine.get("/api/doctor/patients").json()["patients"]}
        leila_ids = {p["patient_id"] for p in leila.get("/api/doctor/patients").json()["patients"]}
        assert amine_ids == {"demo_ali", "demo_salma"}
        assert leila_ids == {"demo_salma"}
        assert leila.get("/api/doctor/card", headers={"X-Patient-Id": "demo_ali"}).status_code == 403
        assert leila.get("/api/doctor/card", headers={"X-Patient-Id": "demo_salma"}).status_code == 200
    finally:
        monkeypatch.setenv("SPA_REQUIRE_AUTH", "0")
        importlib.reload(api)
