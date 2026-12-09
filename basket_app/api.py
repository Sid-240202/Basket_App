import csv
from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from .auth import get_current_user, require_admin
from .models import User
from .config import DEFAULT_CSV
from .database import get_db
from .logging_service import ActivityLogger
from .pipeline import DataCleaner, DataLoader
from .repositories import BasketRepository
from .schemas import (
    BasketRecordResponse,
    ImportResponse,
    PurchaseCreate,
    PurchaseUpdate,
    SummaryResponse,
)


api_router = APIRouter(
    prefix="/api",
    tags=["basket analytics"],
    dependencies=[Depends(get_current_user)],
)
activity_logger = ActivityLogger()


def _repository(db: Session) -> BasketRepository:
    return BasketRepository(db)


@api_router.post("/import", response_model=ImportResponse, dependencies=[Depends(require_admin)])
def import_dataset(db: Session = Depends(get_db),) -> ImportResponse:
    try:
        rows = DataLoader().load(DEFAULT_CSV)
        cleaned = DataCleaner().clean(rows)
        _repository(db).replace_dataset(cleaned.items)
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The source dataset is unavailable.",
        ) from exc
    except (ValueError, csv.Error) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    activity_logger.record(
        "dataset_imported",
        f"source_rows={cleaned.source_rows}; rejected_rows={cleaned.rejected_rows}; "
        f"repeated_rows={cleaned.repeated_rows}",
    )
    return ImportResponse(
        source_rows=cleaned.source_rows,
        imported_rows=cleaned.source_rows - cleaned.rejected_rows,
        rejected_rows=cleaned.rejected_rows,
        repeated_rows=cleaned.repeated_rows,
        summary=SummaryResponse(**_repository(db).summary()),
    )


@api_router.get("/summary", response_model=SummaryResponse)
def get_summary(db: Session = Depends(get_db)) -> dict[str, int]:
    return _repository(db).summary()


@api_router.get("/queries/{query_name}")
def run_sql_example(query_name: str, db: Session = Depends(get_db),) -> dict[str, Any]:
    try:
        return _repository(db).run_sql_example(query_name)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@api_router.get("/items", response_model=list[str])
def get_items( db: Session = Depends(get_db),) -> list[str]:
    return _repository(db).item_names()


@api_router.get("/members", response_model=list[int])
def get_members(
    db: Session = Depends(get_db),
) -> list[int]:
    return _repository(db).members()


@api_router.get("/records", response_model=list[BasketRecordResponse])
def get_records(
    member_number: int | None = Query(default=None, gt=0),
    item_name: str | None = Query(default=None, max_length=200),
    start_date: date | None = None,
    end_date: date | None = None,
    min_basket_size: int | None = Query(default=None, ge=1),
    limit: int = Query(default=50_000, ge=1, le=50_000),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    if start_date and end_date and start_date > end_date:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="start_date must be on or before end_date.",
        )
    return _repository(db).filtered_records(
        member_number=member_number,
        item_name=item_name,
        start_date=start_date,
        end_date=end_date,
        min_basket_size=min_basket_size,
        limit=limit,
        offset=offset,
    )


@api_router.get("/analytics/top-items")
def get_top_items(
    limit: int = Query(default=10, ge=1, le=100),
    descending: bool = True,
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    return _repository(db).top_items(limit, descending)


@api_router.get("/analytics/active-members")
def get_active_members(
    limit: int = Query(default=10, ge=1, le=100),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    return _repository(db).active_members(limit)


@api_router.get("/analytics/monthly-activity")
def get_monthly_activity(
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    return _repository(db).monthly_activity()


@api_router.get("/analytics/daily-activity")
def get_daily_activity(
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    return _repository(db).daily_activity()


@api_router.get("/analytics/basket-sizes")
def get_basket_sizes(
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    return _repository(db).basket_sizes()


@api_router.get("/analytics/common-pairs")
def get_common_pairs(
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    return _repository(db).common_pairs(limit)


@api_router.get("/analytics/recommendations")
def get_recommendations(
    item_name: Annotated[str, Query(min_length=1, max_length=200)],
    limit: int = Query(default=5, ge=1, le=50),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    graph = _repository(db).item_graph()
    return [
        {"item_name": name, "baskets_together": count}
        for name, count in graph.recommend(item_name, limit)
    ]


@api_router.post("/purchases", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_admin)])
def add_purchase(
    payload: PurchaseCreate,
    db: Session = Depends(get_db),
) -> dict[str, str]:
    try:
        _repository(db).add_purchase(
            payload.member_number,
            payload.purchase_date,
            payload.item_name,
            payload.quantity,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    activity_logger.record(
        "purchase_created",
        f"member_number={payload.member_number}; date={payload.purchase_date}; "
        f"item={payload.item_name.casefold()}; quantity={payload.quantity}",
    )
    return {"status": "created"}


@api_router.patch("/purchases/{transaction_id}/{item_id}", dependencies=[Depends(require_admin)])
def update_purchase(
    transaction_id: int,
    item_id: int,
    payload: PurchaseUpdate,
    db: Session = Depends(get_db),
) -> dict[str, str]:
    try:
        _repository(db).set_quantity(transaction_id, item_id, payload.quantity)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    activity_logger.record(
        "purchase_updated",
        f"transaction_id={transaction_id}; item_id={item_id}; quantity={payload.quantity}",
    )
    return {"status": "updated"}


@api_router.delete("/purchases/{transaction_id}/{item_id}", status_code=status.HTTP_204_NO_CONTENT,
                   dependencies=[Depends(require_admin)])
def delete_purchase(
    transaction_id: int,
    item_id: int,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> None:
    try:
        _repository(db).delete_purchase(transaction_id, item_id, actor_id=admin.id)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    activity_logger.record(
        "purchase_deleted", f"transaction_id={transaction_id}; item_id={item_id}"
    )
