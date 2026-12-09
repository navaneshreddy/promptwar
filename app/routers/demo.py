"""Demo data seeding endpoint for instant judge testing."""

from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
from io import BytesIO
import uuid

from fastapi import APIRouter, Depends, Request
from PIL import Image, ImageDraw

from app.dependencies import AppServices, get_services
from app.models import ItemCategory, ItemRecord, ItemType
from app.services.rate_limiter import client_ip_from_request

router = APIRouter(prefix="/api/demo", tags=["demo"])


def _generate_sample_image_data_url(bg_rgb: tuple[int, int, int], accent_rgb: tuple[int, int, int], shape: str) -> str:
    """Generate a tiny in-memory JPEG data URL (keeps repo zero-bloat)."""
    img = Image.new("RGB", (240, 180), color=bg_rgb)
    draw = ImageDraw.Draw(img)
    if shape == "backpack":
        draw.rounded_rectangle([65, 30, 175, 155], radius=18, fill=accent_rgb, outline=(255, 255, 255), width=3)
        draw.rectangle([85, 95, 155, 138], fill=(30, 41, 59), outline=(226, 232, 240), width=2)
    elif shape == "headphones":
        draw.arc([60, 30, 180, 145], start=180, end=360, fill=accent_rgb, width=10)
        draw.ellipse([48, 92, 82, 142], fill=accent_rgb)
        draw.ellipse([158, 92, 192, 142], fill=accent_rgb)
    else:
        draw.rounded_rectangle([55, 50, 185, 130], radius=10, fill=accent_rgb, outline=(248, 250, 252), width=3)
        draw.line([55, 85, 185, 85], fill=(15, 23, 42), width=3)
    buf = BytesIO()
    img.save(buf, format="JPEG", quality=75)
    encoded = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{encoded}"


@router.post("/seed")
def seed_demo_data(
    request: Request,
    services: AppServices = Depends(get_services),
) -> dict[str, object]:
    """Populate realistic lost & found items and run autonomous matching."""
    services.rate_limiter.check(client_ip_from_request(request))
    services.store.clear()

    now = datetime.now(timezone.utc)
    samples = [
        ItemRecord(
            id=f"itm_{uuid.uuid4().hex[:10]}",
            item_type=ItemType.LOST,
            title="Navy Canvas Laptop Backpack",
            description="Lost my navy blue canvas backpack with tan leather straps near Central Metro Gate B. Contained a silver laptop charger and a green spiral notebook.",
            category=ItemCategory.BAG_LUGGAGE,
            occurred_at=now - timedelta(hours=18),
            location_text="Central Metro Station, Gate B",
            latitude=12.9716,
            longitude=77.5946,
            reporter_name="Maya Nair",
            reporter_contact="maya.nair@example.com",
            image_data_url=_generate_sample_image_data_url((224, 231, 255), (30, 58, 138), "backpack"),
        ),
        ItemRecord(
            id=f"itm_{uuid.uuid4().hex[:10]}",
            item_type=ItemType.FOUND,
            title="Dark Blue Backpack Found at Metro",
            description="Found a navy canvas backpack left on a bench near the north escalator at Central Metro Station with brown trim.",
            private_details="Inside front pocket: silver 65W USB-C charger, green spiral notebook with 'Physics Lab' written on cover, and an enamel space-rocket pin on the left strap.",
            category=ItemCategory.BAG_LUGGAGE,
            occurred_at=now - timedelta(hours=14),
            location_text="Central Metro North Escalator",
            latitude=12.9722,
            longitude=77.5951,
            reporter_name="Rohan Kapoor",
            reporter_contact="rohan.k@example.com",
            image_data_url=_generate_sample_image_data_url((219, 234, 254), (29, 78, 216), "backpack"),
        ),
        ItemRecord(
            id=f"itm_{uuid.uuid4().hex[:10]}",
            item_type=ItemType.LOST,
            title="Matte Black Wireless Headphones",
            description="Left over-ear noise-canceling matte black headphones in a grey zip case at Bean & Leaf Cafe.",
            category=ItemCategory.ELECTRONICS,
            occurred_at=now - timedelta(days=1, hours=4),
            location_text="Bean & Leaf Cafe, Indiranagar",
            latitude=12.9784,
            longitude=77.6408,
            reporter_name="Arjun Verma",
            reporter_contact="arjun.v@example.com",
            image_data_url=_generate_sample_image_data_url((241, 245, 249), (15, 23, 42), "headphones"),
        ),
        ItemRecord(
            id=f"itm_{uuid.uuid4().hex[:10]}",
            item_type=ItemType.FOUND,
            title="Black Over-Ear Headphones in Grey Case",
            description="Picked up matte black Bluetooth headphones inside a soft grey zippered pouch at a window table.",
            private_details="Small white scratch on the right earcup hinge, USB-C audio cable tucked in mesh pocket, and a yellow smiley sticker inside the case lid.",
            category=ItemCategory.ELECTRONICS,
            occurred_at=now - timedelta(days=1, hours=2),
            location_text="Bean & Leaf Cafe, 100ft Road",
            latitude=12.9789,
            longitude=77.6412,
            reporter_name="Priya Menon",
            reporter_contact="priya.m@example.com",
            image_data_url=_generate_sample_image_data_url((226, 232, 240), (30, 41, 59), "headphones"),
        ),
        ItemRecord(
            id=f"itm_{uuid.uuid4().hex[:10]}",
            item_type=ItemType.FOUND,
            title="Brown Leather Bifold Wallet",
            description="Found a stitched brown leather wallet near Cubbon Park east entrance.",
            private_details="Contains a library card ending in 4821, two transit smartcards, and a folded coffee shop punch card.",
            category=ItemCategory.WALLET_KEYS,
            occurred_at=now - timedelta(hours=8),
            location_text="Cubbon Park East Gate",
            latitude=12.9763,
            longitude=77.5929,
            reporter_name="Security Desk",
            reporter_contact="security@park.local",
            image_data_url=_generate_sample_image_data_url((254, 243, 199), (146, 64, 14), "wallet"),
        ),
    ]

    for item in samples:
        services.store.save_item(item)

    # Trigger matcher for lost items
    matches_created = 0
    for item in samples:
        if item.item_type == ItemType.LOST:
            matches = services.matcher.run_for_item(item)
            matches_created += len(matches)

    return {
        "seeded_items": len(samples),
        "matches_created": matches_created,
        "hint": "Click 'Start Verification' on any match in the dashboard to test Verifier -> Judge -> Notifier -> Recovery.",
    }
