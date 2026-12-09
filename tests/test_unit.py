"""Unit tests for geo, pre-filtering, validation, uploads, and deterministic fallback."""

from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
from io import BytesIO
from unittest.mock import MagicMock

from PIL import Image
from pydantic import ValidationError
import pytest

from app.config import Settings
from app.models import ItemCategory, ItemCreate, ItemRecord, ItemStatus, ItemType
from app.services.gemini_client import GeminiAgentClient
from app.services.geo import haversine_km
from app.services.image_utils import ImageValidationError, decode_and_sanitize_image
from app.services.matcher import MatcherAgent
from app.services.store import DataStore


def _make_item(
    item_id: str,
    item_type: ItemType,
    title: str = "Black Wireless Headphones",
    description: str = "Matte black over-ear headphones in grey case",
    category: ItemCategory = ItemCategory.ELECTRONICS,
    hours_offset: float = 0.0,
    lat: float | None = 12.9716,
    lon: float | None = 77.5946,
    status: ItemStatus = ItemStatus.OPEN,
    private_details: str | None = None,
) -> ItemRecord:
    base_time = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    return ItemRecord(
        id=item_id,
        item_type=item_type,
        title=title,
        description=description,
        private_details=private_details,
        category=category,
        occurred_at=base_time + timedelta(hours=hours_offset),
        location_text="Central Metro",
        latitude=lat,
        longitude=lon,
        reporter_name="Tester",
        reporter_contact="tester@example.com",
        status=status,
        created_at=base_time,
    )


def _encode_test_image(fmt: str = "PNG", size: tuple[int, int] = (1200, 900)) -> str:
    img = Image.new("RGB", size, color=(30, 64, 175))
    buf = BytesIO()
    img.save(buf, format=fmt)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    mime = f"image/{fmt.lower()}"
    return f"data:{mime};base64,{b64}"


def test_haversine_distance_accuracy() -> None:
    assert haversine_km(12.9716, 77.5946, 12.9716, 77.5946) == 0.0
    # Bangalore Central Metro to Indiranagar (~5.1 km)
    dist = haversine_km(12.9716, 77.5946, 12.9784, 77.6408)
    assert 4.5 <= dist <= 5.8


def test_prefilter_logic_filters_distance_time_category_and_recovered() -> None:
    settings = Settings(prefilter_max_distance_km=20.0, prefilter_max_days=14)
    store = DataStore(enable_firestore=False)
    gemini = GeminiAgentClient(Settings(gemini_api_key=""))
    matcher = MatcherAgent(store, gemini, settings)

    lost = _make_item("lost_1", ItemType.LOST)
    good_found = _make_item("f_good", ItemType.FOUND, hours_offset=2, lat=12.975, lon=77.600)
    far_found = _make_item("f_far", ItemType.FOUND, hours_offset=2, lat=13.9, lon=78.9)
    old_found = _make_item("f_old", ItemType.FOUND, hours_offset=24 * 30)
    wrong_cat = _make_item("f_cat", ItemType.FOUND, category=ItemCategory.PETS)
    recovered = _make_item("f_rec", ItemType.FOUND, status=ItemStatus.RECOVERED)
    other_cat = _make_item("f_other", ItemType.FOUND, category=ItemCategory.OTHER)

    results = matcher.prefilter_candidates(
        lost, [good_found, far_found, old_found, wrong_cat, recovered, other_cat]
    )
    result_ids = [item.id for item, _ in results]
    assert "f_good" in result_ids
    assert "f_other" in result_ids
    assert "f_far" not in result_ids
    assert "f_old" not in result_ids
    assert "f_cat" not in result_ids
    assert "f_rec" not in result_ids


def test_input_validation_and_sanitization() -> None:
    valid = ItemCreate(
        item_type=ItemType.LOST,
        title="  Blue\x00 Backpack  ",
        description="Canvas backpack with leather bottom",
        category=ItemCategory.BAG_LUGGAGE,
        occurred_at=datetime(2026, 12, 1, 9, 0),
        location_text="Station Gate A",
        latitude=12.97,
        longitude=77.59,
    )
    assert valid.title == "Blue Backpack"
    assert valid.occurred_at.tzinfo == timezone.utc

    # Unpaired latitude/longitude should fail
    with pytest.raises(ValidationError):
        ItemCreate(
            item_type=ItemType.LOST,
            title="Wallet",
            description="Brown leather wallet",
            category=ItemCategory.WALLET_KEYS,
            occurred_at=datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc),
            location_text="Library",
            latitude=12.97,
        )

    # Too-short title should fail
    with pytest.raises(ValidationError):
        ItemCreate(
            item_type=ItemType.LOST,
            title="A",
            description="Valid description text",
            category=ItemCategory.OTHER,
            occurred_at=datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc),
            location_text="Library",
        )


def test_upload_validation_magic_bytes_resize_and_size_limit() -> None:
    # Valid oversized-dimension PNG should be resized to <= 768 and re-encoded as JPEG
    data_url = _encode_test_image("PNG", size=(1400, 1000))
    raw_bytes, mime, out_url = decode_and_sanitize_image(data_url, max_bytes=2 * 1024 * 1024, max_dimension=768)
    assert mime == "image/jpeg"
    assert out_url.startswith("data:image/jpeg;base64,")
    with Image.open(BytesIO(raw_bytes)) as sanitized:
        assert max(sanitized.size) <= 768

    # Valid WEBP accepted
    webp_url = _encode_test_image("WEBP", size=(300, 200))
    _, webp_mime, _ = decode_and_sanitize_image(webp_url)
    assert webp_mime == "image/jpeg"

    # Spoofed non-image bytes with jpeg data URI header rejected
    fake_b64 = base64.b64encode(b"<html><script>alert(1)</script></html>").decode("ascii")
    with pytest.raises(ImageValidationError):
        decode_and_sanitize_image(f"data:image/jpeg;base64,{fake_b64}")

    # Oversized > 2 MB rejected
    too_big = base64.b64encode(b"\xff\xd8\xff" + b"a" * (2 * 1024 * 1024 + 50)).decode("ascii")
    with pytest.raises(ImageValidationError):
        decode_and_sanitize_image(too_big, max_bytes=2 * 1024 * 1024)


def test_scoring_fallback_and_cache_deduplication() -> None:
    store = DataStore(enable_firestore=False)
    settings = Settings(gemini_api_key="test-key", gemini_max_retries=0)
    gemini = GeminiAgentClient(settings)
    # Simulate Gemini SDK failure -> must fall back deterministically without raising
    gemini._client = MagicMock()
    gemini._types = MagicMock()
    gemini._client.models.generate_content.side_effect = RuntimeError("API down")

    lost = _make_item(
        "l1",
        ItemType.LOST,
        title="Navy Canvas Laptop Backpack",
        description="Navy blue canvas backpack lost near Central Metro with laptop charger",
    )
    found = _make_item(
        "f1",
        ItemType.FOUND,
        title="Navy Canvas Backpack",
        description="Found navy canvas backpack near Central Metro",
        hours_offset=3,
    )
    store.save_item(lost)
    store.save_item(found)

    matcher = MatcherAgent(store, gemini, settings)
    first_matches = matcher.run_for_item(lost)
    assert len(first_matches) == 1
    assert first_matches[0].score_source == "fallback"
    assert first_matches[0].score >= 50
    assert gemini._client.models.generate_content.call_count == 1

    # Running matcher again for found item must hit cache and NOT invoke Gemini again
    second_matches = matcher.run_for_item(found)
    assert len(second_matches) == 1
    assert second_matches[0].score_source == "cache"
    assert gemini._client.models.generate_content.call_count == 1
