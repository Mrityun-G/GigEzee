"""Admin portal: what Google Cloud costs (app/cloud_spending.py)."""

import logging

from fastapi import APIRouter, Depends, HTTPException

from app import cloud_spending
from app.authz import require_permission
from app.models.user import User

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin/cloud-spending", tags=["Admin dashboard"])


@router.get("")
def cloud_spending_figures(admin: User = Depends(require_permission("finance"))):
    try:
        return cloud_spending.spending()
    except cloud_spending.SpendingUnavailable as error:
        logger.warning("Google Cloud spending couldn't be read: %s", error)
        raise HTTPException(
            status_code=502,
            detail="Google didn't give the spending figures just now. Try again in a minute.",
        )
