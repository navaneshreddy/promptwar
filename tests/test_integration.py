"""End-to-end integration tests using FastAPI TestClient with mocked Gemini client."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from app.config import Settings
from app.dependencies import AppServices
from app.main import create_app
from app.models import (
    JudgeEvaluation,
    MatchScoreBreakdown,
    VerificationDecision,
    VerificationQuestion,
)
from app.services.store import DataStore


def _build_test_client() -> tuple[TestClient, MagicMock]:
    settings = Settings(
        gemini_api_key="",
        allowed_origins=["http://testserver"],
        ai_rate_limit_max=50,
    )
    store = DataStore(enable_firestore=False)
    mock_gemini = MagicMock()
    mock_gemini.is_live = True
    mock_gemini.score_pair.return_value = MatchScoreBreakdown(
        score=91,
        reasons=["Both reports describe a navy canvas backpack near Central Metro within 3 hours."],
        matching_attributes=["navy canvas", "backpack", "Central Metro"],
        mismatches=[],
        source="gemini",
    )
    mock_gemini.generate_verification_questions.return_value = (
        [
            VerificationQuestion(id="q1", prompt="What pin or badge is attached to the shoulder strap?"),
            VerificationQuestion(id="q2", prompt="What color notebook is inside the front pocket?"),
            VerificationQuestion(id="q3", prompt="What wattage charger was packed inside?"),
        ],
        [
            "enamel space-rocket pin on left strap",
            "green spiral notebook with Physics Lab on cover",
            "silver 65W USB-C charger",
        ],
    )
    mock_gemini.evaluate_answers.return_value = JudgeEvaluation(
        confidence=94,
        decision=VerificationDecision.VERIFIED,
        rationale="Claimant accurately identified the rocket pin, green Physics Lab notebook, and 65W charger.",
        matched_clues=["space-rocket pin", "green notebook", "65W USB-C charger"],
        missing_or_wrong_clues=[],
    )

    services = AppServices(settings=settings, store=store, gemini=mock_gemini)
    app = create_app(services=services)
    return TestClient(app), mock_gemini


def test_full_lost_found_recovery_workflow() -> None:
    client, mock_gemini = _build_test_client()
    now = datetime.now(timezone.utc)

    # 1. Health check + security headers
    health = client.get("/healthz")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert health.headers["x-content-type-options"] == "nosniff"
    assert health.headers["x-frame-options"] == "DENY"
    assert "default-src 'self'" in health.headers["content-security-policy"]

    # 2. Report lost item
    lost_resp = client.post(
        "/api/items",
        json={
            "item_type": "lost",
            "title": "Navy Canvas Backpack",
            "description": "Lost my navy backpack near Central Metro Gate B.",
            "category": "bag_luggage",
            "occurred_at": (now - timedelta(hours=5)).isoformat(),
            "location_text": "Central Metro Gate B",
            "latitude": 12.9716,
            "longitude": 77.5946,
            "reporter_name": "Maya Nair",
            "reporter_contact": "maya@example.com",
        },
    )
    assert lost_resp.status_code == 201
    assert lost_resp.json()["matches_created"] == 0

    # 3. Report found item with private_details -> auto-match triggered
    secret_clue = "SECRET_PIN_ROCKET_991_PHYSICS_NOTEBOOK"
    found_resp = client.post(
        "/api/items",
        json={
            "item_type": "found",
            "title": "Blue Backpack Found at Metro",
            "description": "Found navy backpack near north escalator with brown trim.",
            "private_details": secret_clue,
            "category": "bag_luggage",
            "occurred_at": (now - timedelta(hours=2)).isoformat(),
            "location_text": "Central Metro North Escalator",
            "latitude": 12.9722,
            "longitude": 77.5951,
            "reporter_name": "Rohan Kapoor",
            "reporter_contact": "rohan@example.com",
        },
    )
    assert found_resp.status_code == 201
    found_data = found_resp.json()
    assert found_data["matches_created"] == 1
    match_id = found_data["matches"][0]["id"]
    assert found_data["matches"][0]["score"] == 91
    assert found_data["matches"][0]["status"] == "matched"
    mock_gemini.score_pair.assert_called_once()

    # Ensure public APIs NEVER leak private_details or unverified found description
    items_resp = client.get("/api/items")
    assert items_resp.status_code == 200
    assert secret_clue not in items_resp.text
    found_public = next(i for i in items_resp.json() if i["item_type"] == "found")
    assert found_public["description"] == "Details protected until ownership is verified."

    # 4. Verifier agent generates 3 questions without leaking answers
    verify_resp = client.post(f"/api/matches/{match_id}/verify")
    assert verify_resp.status_code == 200
    verify_body = verify_resp.json()
    assert verify_body["status"] == "verifying"
    assert len(verify_body["questions"]) == 3
    assert "expected_clues" not in verify_body
    assert secret_clue not in verify_resp.text

    # 5. Judge agent evaluates claimant answers -> VERIFIED -> Notifier sends 2 notifications
    judge_resp = client.post(
        f"/api/matches/{match_id}/judge",
        json={
            "claimant_name": "Maya Nair",
            "answers": [
                "Enamel space-rocket pin on left strap",
                "Green spiral notebook labeled Physics Lab",
                "Silver 65W USB-C laptop charger",
            ],
        },
    )
    assert judge_resp.status_code == 200
    judge_body = judge_resp.json()
    assert judge_body["status"] == "verified"
    assert judge_body["judge_evaluation"]["decision"] == "verified"
    assert judge_body["judge_evaluation"]["confidence"] == 94
    assert judge_body["pickup_instructions"]

    notif_resp = client.get("/api/notifications")
    assert notif_resp.status_code == 200
    notifications = notif_resp.json()
    assert len(notifications) == 2
    assert {n["recipient_role"] for n in notifications} == {"owner", "finder"}

    # 6. Mark as recovered
    recover_resp = client.post(f"/api/matches/{match_id}/recover")
    assert recover_resp.status_code == 200
    assert recover_resp.json()["status"] == "recovered"

    # 7. Timeline captures every agent step
    timeline_resp = client.get("/api/timeline")
    assert timeline_resp.status_code == 200
    agents_seen = {ev["agent"] for ev in timeline_resp.json()}
    assert {"matcher", "verifier", "judge", "notifier", "recovery"}.issubset(agents_seen)


def test_demo_seed_friendly_404_and_rate_limit() -> None:
    client, _ = _build_test_client()

    # Homepage loads
    home = client.get("/")
    assert home.status_code == 200
    assert "Lost &amp; Found Detective" in home.text

    # Demo seed populates items and matches
    seed = client.post("/api/demo/seed")
    assert seed.status_code == 200
    assert seed.json()["seeded_items"] >= 4
    assert seed.json()["matches_created"] >= 2

    # Friendly HTML 404 for unknown browser page
    not_found_html = client.get("/nonexistent-page", headers={"accept": "text/html"})
    assert not_found_html.status_code == 404
    assert "Return to Lost &amp; Found Detective" in not_found_html.text

    # Recover before verify returns 409
    matches = client.get("/api/matches").json()
    match_id = matches[0]["id"]
    early_recover = client.post(f"/api/matches/{match_id}/recover")
    assert early_recover.status_code == 409


def test_rejected_verification_invalid_upload_and_rate_limit() -> None:
    settings = Settings(
        gemini_api_key="",
        allowed_origins=["http://testserver"],
        ai_rate_limit_max=5,
        ai_rate_limit_window_sec=60,
    )
    store = DataStore(enable_firestore=False)
    app = create_app(services=AppServices(settings=settings, store=store))
    client = TestClient(app)
    now = datetime.now(timezone.utc)

    # Invalid image magic bytes -> 400
    bad_upload = client.post(
        "/api/items",
        json={
            "item_type": "lost",
            "title": "Silver Laptop",
            "description": "Silver 14 inch laptop lost at cafe",
            "category": "electronics",
            "occurred_at": now.isoformat(),
            "location_text": "Main Cafe",
            "image_base64": "data:image/png;base64,bm90LWEtcG5n",
        },
    )
    assert bad_upload.status_code == 400

    # Report lost + found using deterministic fallback (no API key)
    client.post(
        "/api/items",
        json={
            "item_type": "lost",
            "title": "Black Leather Wallet",
            "description": "Black leather wallet with silver zipper",
            "category": "wallet_keys",
            "occurred_at": (now - timedelta(hours=3)).isoformat(),
            "location_text": "City Library",
        },
    )
    found = client.post(
        "/api/items",
        json={
            "item_type": "found",
            "title": "Black Leather Wallet Found",
            "description": "Black leather wallet found on second floor desk",
            "private_details": "Contains university ID ending 9412 and red metro card",
            "category": "wallet_keys",
            "occurred_at": (now - timedelta(hours=1)).isoformat(),
            "location_text": "City Library",
        },
    )
    assert found.status_code == 201
    match_id = found.json()["matches"][0]["id"]

    # Verify + submit completely wrong answers -> rejected or needs_more_info
    client.post(f"/api/matches/{match_id}/verify")
    verdict = client.post(
        f"/api/matches/{match_id}/judge",
        json={
            "claimant_name": "Wrong Claimant",
            "answers": ["green plastic", "nothing inside", "unknown brand"],
        },
    )
    assert verdict.status_code == 200
    assert verdict.json()["judge_evaluation"]["decision"] in {"rejected", "needs_more_info"}
    assert len(client.get("/api/notifications").json()) == 0

    # Rate limit exceeded (ai_rate_limit_max=5, already made 5 AI-triggering requests above)
    limited = client.post("/api/demo/seed")
    assert limited.status_code == 429

