import logging

from fastapi import APIRouter, HTTPException, status
from sqlalchemy.exc import SQLAlchemyError

from app.db.session import check_database_connection


logger = logging.getLogger(__name__)
router = APIRouter(tags=["health"])


@router.get("/health")
def health_check() -> dict[str, str]:
    """Return service health after checking the PostgreSQL connection."""
    try:
        check_database_connection()
    except SQLAlchemyError as exc:
        logger.exception("PostgreSQL health check failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "DATABASE_UNAVAILABLE",
                "message": "PostgreSQL connection failed",
                "status": "unhealthy",
                "database": "unavailable",
            },
        ) from exc

    return {"status": "ok", "database": "ok"}
