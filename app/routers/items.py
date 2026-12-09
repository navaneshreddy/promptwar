"""Items reporting and listing routes."""

from __future__ import annotations

import uuid
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from app.dependencies import AppServices, get_services
from app.models import ItemCreate, ItemPublic, ItemRecord, ItemType, MatchPublic
from app.routers.matches import to_match_public
from app.services.image_utils import ImageValidationError, decode_and_sanitize_image
from app.services.rate_limiter import client_ip_from_request

router = APIRouter(prefix="/api/items", tags=["items"])


@router.get("", response_model=list[ItemPublic])
def list_items(
    item_type: ItemType | None = Query(default=None),
    services: AppServices = Depends(get_services),
) -> list[ItemPublic]:
    """List reported items with found-item sensitive details safely redacted."""
    records = services.store.list_items(item_type=item_type)
    return [ItemPublic.from_record(rec, redact_found_details=True) for rec in records]


@router.post("", status_code=status.HTTP_201_CREATED)
def report_item(
    payload: ItemCreate,
    request: Request,
    services: AppServices = Depends(get_services),
) -> dict[str, object]:
    """Report a lost or found item and autonomously trigger the Matcher agent."""
    services.rate_limiter.check(client_ip_from_request(request))

    image_data_url: str | None = None
    if payload.image_base64:
        try:
            _, _, image_data_url = decode_and_sanitize_image(
                payload.image_base64,
                max_bytes=services.settings.max_image_bytes,
                max_dimension=services.settings.max_image_dimension,
            )
        except ImageValidationError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    record = ItemRecord(
        id=f"itm_{uuid.uuid4().hex[:10]}",
        item_type=payload.item_type,
        title=payload.title,
        description=payload.description,
        private_details=payload.private_details,
        category=payload.category,
        occurred_at=payload.occurred_at,
        location_text=payload.location_text,
        latitude=payload.latitude,
        longitude=payload.longitude,
        reporter_name=payload.reporter_name,
        reporter_contact=payload.reporter_contact,
        image_data_url=image_data_url,
    )
    services.store.save_item(record)

    matches = services.matcher.run_for_item(record)
    public_matches: list[MatchPublic] = [
        to_match_public(m, services) for m in matches
    ]

    return {
        "item": ItemPublic.from_record(record, redact_found_details=True),
        "matches_created": len(public_matches),
        "matches": public_matches,
    }
