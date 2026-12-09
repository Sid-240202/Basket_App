import csv
from collections import Counter
from dataclasses import asdict
from io import StringIO
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .auth import get_current_user
from .database import get_db
from .models import PrivateDataset, User, utc_now
from .pipeline import DataCleaner, DataLoader


router = APIRouter(prefix="/api/private-dataset", tags=["private dataset"])
MAX_CSV_BYTES = 2 * 1024 * 1024
PREVIEW_ROWS = 25


async def read_csv_upload(request: Request) -> bytes:
    if request.headers.get("content-type", "").split(";", 1)[0].lower() != "text/csv":
        raise HTTPException(status_code=415, detail="Upload a UTF-8 CSV file.")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_CSV_BYTES:
            raise HTTPException(status_code=413, detail="The CSV must be 2 MiB or smaller.")
        data.extend(chunk)
    return bytes(data)


def describe(dataset: PrivateDataset) -> dict[str, Any]:
    counts: Counter[str] = Counter()
    baskets = set()
    for row in dataset.rows:
        counts[row["item_name"]] += row["quantity"]
        baskets.add((row["member_number"], row["purchase_date"]))
    ranking = sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:10]
    return {
        "source_rows": dataset.source_rows,
        "rejected_rows": dataset.rejected_rows,
        "repeated_rows": dataset.repeated_rows,
        "cleaned_rows": len(dataset.rows),
        "item_occurrences": counts.total(),
        "baskets": len(baskets),
        "members": len({member for member, _ in baskets}),
        "top_items": [{"item_name": name, "purchases": count} for name, count in ranking],
        "preview": dataset.rows[:PREVIEW_ROWS],
        "updated_at": dataset.updated_at,
    }


@router.put("")
def replace_csv(
    user: User = Depends(get_current_user),
    data: bytes = Depends(read_csv_upload),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        text = data.decode("utf-8-sig")
        if "\0" in text:
            raise ValueError("The CSV contains invalid null characters.")
        result = DataCleaner().clean(DataLoader().read(StringIO(text, newline="")))
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=400, detail="The CSV must use UTF-8 encoding.") from exc
    except (csv.Error, ValueError) as exc:
        raise HTTPException(status_code=400, detail=f"Invalid CSV: {exc}") from exc
    if not result.items:
        raise HTTPException(status_code=400, detail="The CSV contains no valid basket rows.")

    values = {
        "rows": [asdict(row) for row in result.items],
        "source_rows": result.source_rows,
        "rejected_rows": result.rejected_rows,
        "repeated_rows": result.repeated_rows,
        "updated_at": utc_now(),
    }
    statement = insert(PrivateDataset).values(user_id=user.id, **values)
    statement = statement.on_conflict_do_update(index_elements=[PrivateDataset.user_id], set_=values)
    db.execute(statement)
    db.commit()
    return describe(PrivateDataset(user_id=user.id, **values))


@router.get("")
def private_summary(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any] | None:
    dataset = db.get(PrivateDataset, user.id)
    return describe(dataset) if dataset else None


@router.get("/export")
def export_csv(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> Response:
    dataset = db.get(PrivateDataset, user.id)
    if dataset is None:
        raise HTTPException(status_code=404, detail="No private dataset is available.")
    output = StringIO(newline="")
    columns = ("member_number", "purchase_date", "item_name", "quantity")
    writer = csv.writer(output)
    writer.writerow(columns)
    for row in dataset.rows:
        name = row["item_name"]
        if name.startswith(("=", "+", "-", "@")):
            name = "'" + name
        writer.writerow((row["member_number"], row["purchase_date"], name, row["quantity"]))
    return Response(output.getvalue(), media_type="text/csv", headers={
        "Content-Disposition": 'attachment; filename="private_basket_dataset.csv"',
    })


@router.delete("", status_code=204)
def delete_csv(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> Response:
    dataset = db.get(PrivateDataset, user.id)
    if dataset is not None:
        db.delete(dataset)
        db.commit()
    return Response(status_code=204)
