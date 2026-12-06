import logging

import requests
from fastapi import HTTPException

from app.config import NO_LIVE_SERVICES, RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET

logger = logging.getLogger(__name__)


# Payments and transfers are on /v1; Route linked accounts are on /v2
RAZORPAY_API = "https://api.razorpay.com"


def to_paise(rupees: float) -> int:
    return int(round((rupees or 0) * 100))


def razorpay_request(
    method: str,
    path: str,
    payload: dict = None,
    version: str = "v1",
    params: dict = None,
    headers: dict = None
) -> dict:
    if NO_LIVE_SERVICES:
        raise HTTPException(status_code=503, detail="Razorpay is switched off (GIGEZEE_NO_LIVE_SERVICES)")

    if not RAZORPAY_KEY_ID or not RAZORPAY_KEY_SECRET:
        raise HTTPException(
            status_code=500,
            detail="Razorpay keys are missing on the server"
        )

    try:
        response = requests.request(
            method,
            f"{RAZORPAY_API}/{version}{path}",
            auth=(RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET),
            json=payload,
            params=params,
            headers=headers,
            timeout=15
        )
    except requests.RequestException:
        # 504: the request may or may not have reached Razorpay
        raise HTTPException(
            status_code=504,
            detail="Couldn't reach Razorpay. Please try again."
        )

    if not response.ok:
        try:
            message = str(response.json()["error"]["description"])[:300]
        except (ValueError, KeyError, TypeError):
            # Not Razorpay's JSON error (a proxy page, an outage): the raw
            # text goes to the log, not to whoever made the request
            logger.warning("Razorpay %s %s answered %s: %s", method, path, response.status_code,
                           response.text[:500])
            message = f"unexpected answer ({response.status_code})"

        # Razorpay hasn't switched on Route (partner payouts) for the
        # GigEzee account yet; this is on GigEzee's side, not the partner's
        if "route feature not enabled" in str(message).lower():
            raise HTTPException(
                status_code=503,
                detail=(
                    "Bank payouts aren't switched on for GigEzee yet. Your "
                    "earnings are recorded and will be paid once they are. "
                    "Please try adding your bank account again later."
                )
            )

        raise HTTPException(
            status_code=502,
            detail=f"Razorpay error: {message}"
        )

    return response.json()
