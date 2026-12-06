from math import asin, cos, radians, sin, sqrt
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session
from uuid import UUID

from app.auth import current_firebase_uid
from app.database import get_db
from app.models.service import Service
from app.models.partner_service import PartnerService
from app.models.partner import Partner
from app.models.user import User
from app import audit
from app.authz import require_permission, require_user
from app.escalations import can_take_bookings
from app.presence import is_present
from app.working_hours import working_hours_fields
from app.schemas.service import ServiceCreate, ServiceResponse, ServiceUpdate


router = APIRouter(
    prefix="/services",
    tags=["Services"]
)


EARTH_RADIUS_KM = 6371.0

# One degree of latitude is this far anywhere; longitude shrinks towards
# the poles, which is why the box below divides by cos(latitude)
KM_PER_DEGREE_LAT = 111.0

# Most partners a member is sent for one service tile. The home screen
# shows a handful, so this is generous; it exists to keep the response
# a fixed size however many partners sign up.
NEAREST_PER_SERVICE = 20

# Used to size the bounding box when no partner has a radius set yet
DEFAULT_SERVICE_RADIUS_KM = 5


def haversine_km(lat1, lng1, lat2, lng2) -> float:
    """Great-circle distance in km. Mirrors the app's lib/geo.js."""
    d_lat = radians(lat2 - lat1)
    d_lng = radians(lng2 - lng1)

    h = (
        sin(d_lat / 2) ** 2
        + cos(radians(lat1)) * cos(radians(lat2)) * sin(d_lng / 2) ** 2
    )

    return 2 * EARTH_RADIUS_KM * asin(sqrt(h))


# Adding or changing services is for GigEzee staff only
@router.post("/", response_model=ServiceResponse)
def create_service(
    service_data: ServiceCreate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_permission("services"))
):
    new_service = Service(
        **service_data.model_dump(exclude={"category"}),
        # Home tiles match helpers by category; one tile per service
        category=service_data.category or service_data.title,
        is_active=True
    )

    db.add(new_service)
    db.flush()
    audit.record(
        db, admin, "service.create", "service", new_service.id,
        f"Added the {new_service.title} service at ₹{new_service.price:g}",
        service_data.model_dump()
    )
    db.commit()
    db.refresh(new_service)

    return new_service


@router.get("/", response_model=list[ServiceResponse])
def get_services(
    db: Session = Depends(get_db)
):
    return (
        db.query(Service)
        .filter(Service.is_active == True)
        .order_by(Service.sort_order, Service.title)
        .all()
    )


@router.patch("/{service_id}", response_model=ServiceResponse)
def update_service(
    service_id: UUID,
    changes: ServiceUpdate,
    db: Session = Depends(get_db),
    admin: User = Depends(require_permission("services"))
):
    service = db.get(Service, service_id)

    if not service:
        raise HTTPException(
            status_code=404,
            detail="Service not found"
        )

    values = changes.model_dump(exclude_unset=True)

    if "price" in values and (values["price"] is None or values["price"] < 0):
        raise HTTPException(status_code=422, detail="A price can't be below ₹0.")

    if "duration_minutes" in values and values["duration_minutes"] is not None and not 15 <= values["duration_minutes"] <= 24 * 60:
        raise HTTPException(status_code=422, detail="A duration must be between 15 minutes and 24 hours.")

    # These can't be empty; the tiles and partner matching use them
    for field in ("title", "category"):
        if field in values and not (values[field] or "").strip():
            raise HTTPException(status_code=422, detail=f"The service needs a {field}.")

    before = {field: getattr(service, field) for field in values}

    for field, value in values.items():
        setattr(service, field, value)

    audit.record(
        db, admin, "service.update", "service", service.id,
        f"Changed {service.title}: " + ", ".join(
            f"{field.replace('_', ' ')} {before[field]!r} -> {value!r}"
            for field, value in values.items() if before[field] != value
        ) if any(before[field] != value for field, value in values.items())
        else f"Saved {service.title} with no changes",
        {"before": before, "after": values}
    )
    db.commit()
    db.refresh(service)

    return service


def is_police_verified(partner) -> bool:
    return partner.police_verification_status == "VERIFIED"


def is_bookable(partner, service=None) -> bool:
    # Services like Child Care are only offered by police-verified partners
    if (
        service is not None
        and service.requires_police_verification
        and not is_police_verified(partner)
    ):
        return False

    # Online and with the app still open; see app/presence.py
    return is_present(partner) and can_take_bookings(partner)


def partner_listing(
    partner, user, partner_service, service, distance_km=None
) -> dict:
    # No email or phone here. This list is read by every member on the
    # home screen, and a partner's contact details aren't theirs to
    # have: the booking flow asks for the number it needs, once, from
    # /partners/{id}/contact.
    return {
        "partner_id": partner.id,
        "name": user.name,
        "avatar": user.avatar,
        # How far the partner is from the member who asked, in km, or
        # null when the member's own position isn't known yet
        "distance_km": (
            round(distance_km, 2) if distance_km is not None else None
        ),
        "experience_years": partner_service.experience_years,
        "rating": partner.rating,
        "reviews_count": partner.reviews_count,
        "completion_rate": partner.completion_rate,
        # 100 = no escalations; lower partners rank lower in search
        "reliability_score": partner.reliability_score,
        # Same price the booking is charged at (see routers/booking.py)
        "hourly_rate": (
            partner_service.price_override
            if partner_service.price_override is not None
            else service.price
        ),
        "vehicle": partner.vehicle,
        "vehicle_number": partner.vehicle_number,
        "is_online": partner.is_online,
        "is_verified": partner.is_verified,
        "police_verified": is_police_verified(partner),
        "latitude": partner.latitude,
        "longitude": partner.longitude,
        "service_radius_km": partner.service_radius_km or 5,
        # The days and times they work, so the member only picks those
        **working_hours_fields(partner)
    }


# Declared before /{service_id} so "with-partners" isn't read as an ID
@router.get("/with-partners")
def get_services_with_partners(
    lat: Optional[float] = Query(None, ge=-90, le=90),
    lng: Optional[float] = Query(None, ge=-180, le=180),
    per_service: int = Query(NEAREST_PER_SERVICE, ge=1, le=100),
    firebase_uid: str = Depends(current_firebase_uid),
    db: Session = Depends(get_db)
):
    """
    Every active service with the partners who can reach the member,
    nearest first.

    `lat`/`lng` are the member's position. Given them, the database is
    asked only for partners in a box around it, and the ones whose own
    service radius doesn't stretch that far are dropped - so the
    response is the size of the member's neighbourhood, not of the
    partner table. Without a position (location not granted yet) the
    best-rated partners come back instead, still capped at
    `per_service`, so the screen fills but the response stays bounded.
    """
    knows_where = lat is not None and lng is not None

    # Partners in the box around the member (or everyone, without a
    # position). Applied to the partner query below, never to the
    # services: every active service is a tile on the home screen,
    # whether or not anyone nearby offers it.
    in_box = None

    if knows_where:
        # The box has to be wide enough for the furthest-reaching
        # partner, because each one is kept or dropped by their own
        # radius below. One scalar query, so a partner who sets a wide
        # radius is never silently cut off.
        widest_km = (
            db.query(func.max(Partner.service_radius_km)).scalar()
            or DEFAULT_SERVICE_RADIUS_KM
        )

        d_lat = widest_km / KM_PER_DEGREE_LAT

        # cos() of a latitude near the poles approaches zero; the floor
        # keeps the box finite rather than dividing by ~0
        d_lng = widest_km / max(
            KM_PER_DEGREE_LAT * cos(radians(lat)), 1e-6
        )

        # Indexed on (latitude, longitude) - see app/main.py
        in_box = (
            Partner.latitude.isnot(None)
            & Partner.longitude.isnot(None)
            & Partner.latitude.between(lat - d_lat, lat + d_lat)
            & Partner.longitude.between(lng - d_lng, lng + d_lng)
        )

    # Three small queries rather than one services x partners join. A
    # partner's rating, review count, completion rate and reliability are
    # each a subquery (models/partner.py); in the join they ran once per
    # service the partner offers, about 200 ms for 60 partners and the
    # slowest call in the load test. Here they run once per partner.
    active_services = (
        db.query(Service)
        .filter(Service.is_active == True)
        .order_by(Service.sort_order, Service.title)
        .all()
    )

    partner_query = db.query(Partner, User).join(User, User.id == Partner.user_id)
    offer_query = (
        db.query(PartnerService)
        .join(Partner, Partner.id == PartnerService.partner_id)
        .filter(
            PartnerService.is_active == True,
            PartnerService.service_id.in_([service.id for service in active_services] or [None]),
        )
    )

    if in_box is not None:
        partner_query = partner_query.filter(in_box)
        offer_query = offer_query.filter(in_box)

    nearby = {partner.id: (partner, user) for partner, user in partner_query.all()}
    offers_by_service = {}

    for offer in offer_query.all():
        offers_by_service.setdefault(offer.service_id, []).append(offer)

    # Whether each nearby partner can be offered at all (online with the
    # app open, not suspended), and how far away they are: once per
    # partner, not once per service they offer
    offerable = {}

    for partner_id, (partner, user) in nearby.items():
        if not (is_present(partner) and can_take_bookings(partner)):
            continue

        distance_km = None

        if knows_where:
            distance_km = haversine_km(lat, lng, partner.latitude, partner.longitude)

            # The box is square and generous; this is the real test,
            # against the radius this partner actually set
            if distance_km > (partner.service_radius_km or DEFAULT_SERVICE_RADIUS_KM):
                continue

        offerable[partner_id] = (partner, user, distance_km)

    result = []

    for service in active_services:
        candidates = []

        for offer in offers_by_service.get(service.id, []):
            found = offerable.get(offer.partner_id)

            if found is None:
                continue

            partner, user, distance_km = found

            # Services like Child Care are only offered by police-verified partners
            if service.requires_police_verification and not is_police_verified(partner):
                continue

            # Nearest first when the member's position is known (on the
            # distance as shown, to 10 m), best-rated first when it isn't;
            # the partner id breaks ties, so the order never changes
            rank = (
                (round(distance_km, 2), str(partner.id))
                if knows_where
                else (-(partner.rating or 0), str(partner.id))
            )
            candidates.append((rank, partner, user, offer, distance_km))

        candidates.sort(key=lambda candidate: candidate[0])

        # The listing is built only for the partners shown
        result.append({
            **ServiceResponse.model_validate(service).model_dump(),
            "partners": [
                partner_listing(partner, user, offer, service, distance_km)
                for _, partner, user, offer, distance_km in candidates[:per_service]
            ],
        })

    return result


@router.get("/{service_id}", response_model=ServiceResponse)
def get_service(
    service_id: UUID,
    db: Session = Depends(get_db)
):
    service = db.query(Service).filter(
        Service.id == service_id
    ).first()

    if not service:
        raise HTTPException(
            status_code=404,
            detail="Service not found"
        )

    return service


@router.get("/{service_id}/partners")
def get_partners_for_service(
    service_id: UUID,
    db: Session = Depends(get_db),
    caller: User = Depends(require_user)
):
    # Check whether the service exists
    service = db.query(Service).filter(
        Service.id == service_id,
        Service.is_active == True
    ).first()

    if not service:
        raise HTTPException(
            status_code=404,
            detail="Service not found"
        )

    # Find partners who provide this service
    results = (
        db.query(
            Partner,
            User,
            PartnerService
        )
        .join(
            PartnerService,
            PartnerService.partner_id == Partner.id
        )
        .join(
            User,
            User.id == Partner.user_id
        )
        .filter(
            PartnerService.service_id == service_id,
            PartnerService.is_active == True
        )
        .all()
    )

    results = [row for row in results if is_bookable(row[0], service)]

    partners = [
        partner_listing(partner, user, partner_service, service)
        for partner, user, partner_service in results
    ]

    return partners
