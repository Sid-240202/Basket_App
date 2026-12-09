from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from sqlalchemy import and_, delete, distinct, func, select, text
from sqlalchemy.orm import Session, aliased

from .analytics import ItemCooccurrenceGraph
from .models import AccountAuditEvent, BasketItem, BasketTransaction, Item, Member, User, utc_now
from .pipeline import BasketItem as CleanBasketItem


SQL_QUERY_EXAMPLES = {
    "popular-items": """SELECT i.item_name, SUM(bi.quantity) AS purchases
FROM items AS i JOIN basket_items AS bi ON i.item_id = bi.item_id
GROUP BY i.item_id ORDER BY purchases DESC, i.item_name LIMIT 10""",
    "monthly-baskets": """SELECT substr(purchase_date, 1, 7) AS month, COUNT(*) AS baskets
FROM transactions GROUP BY month ORDER BY month""",
    "active-members": """SELECT t.member_number,
       COUNT(DISTINCT t.transaction_id) AS baskets,
       SUM(bi.quantity) AS purchases
FROM transactions AS t
JOIN basket_items AS bi ON bi.transaction_id = t.transaction_id
GROUP BY t.member_number
ORDER BY purchases DESC, t.member_number LIMIT 10""",
}


class UserRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get_by_id(self, user_id: int) -> User | None:
        return self.session.get(User, user_id)

    def lock(self, user_id: int) -> User | None:
        return self.session.scalar(
            select(User).where(User.id == user_id).with_for_update()
            .execution_options(populate_existing=True)
        )

    def serialize_moderation(self) -> None:
        # Serialise account changes so a demoted admin cannot act concurrently.
        self.session.execute(select(func.pg_advisory_xact_lock(830271, 1)))

    def record_login_failure(self, user_id: int) -> None:
        self.session.add(AccountAuditEvent(
            target_id=user_id, action="login_failed", reason="Sign-in rejected",
        ))
        self.session.commit()

    def accounts(self, search: str, limit: int, offset: int) -> list[User]:
        statement = select(User).order_by(User.id).limit(limit).offset(offset)
        if search := search.strip().casefold():
            statement = statement.where(
                User.username.contains(search, autoescape=True) | User.email.contains(search, autoescape=True)
            )
        return list(self.session.scalars(statement))

    def account_overview(self) -> dict[str, int]:
        active, blocked = self.session.execute(
            select(func.count().filter(User.is_active), func.count().filter(User.is_active.is_(False)))
            .where(User.role == "user")
        ).one()
        recent = self.session.scalar(select(func.count()).select_from(AccountAuditEvent).where(
            AccountAuditEvent.created_at >= utc_now() - timedelta(days=7),
            AccountAuditEvent.action.in_(("block", "unblock", "revoke_sessions", "admin_granted", "admin_revoked")),
        ))
        return {
            "active_analysts": active,
            "blocked_analysts": blocked,
            "moderation_actions_last_7_days": recent,
        }

    def audit_events(
        self, limit: int, *, target_id: int | None = None, action: str | None = None
    ) -> list[AccountAuditEvent]:
        statement = select(AccountAuditEvent).order_by(AccountAuditEvent.id.desc()).limit(limit)
        if target_id is not None:
            statement = statement.where(AccountAuditEvent.target_id == target_id)
        if action is not None:
            statement = statement.where(AccountAuditEvent.action == action)
        return list(self.session.scalars(statement))

    def record_account_change(
        self, target: User, action: str, reason: str, actor_id: int | None
    ) -> None:
        target.session_version += 1
        self.session.add(AccountAuditEvent(
            actor_id=actor_id, target_id=target.id, action=action, reason=reason,
        ))
        self.session.commit()

    def get_by_identifier(self, identifier: str) -> User | None:
        cleaned = identifier.strip()
        statement = select(User).where(
            (User.email == cleaned.casefold()) | (User.username == cleaned.casefold())
        )
        return self.session.scalar(statement)

    def get_by_username_or_email(self, username: str, email: str) -> User | None:
        statement = select(User).where(
            (User.username == username.casefold()) | (User.email == email.casefold())
        )
        return self.session.scalar(statement)

    def create(self, *, username: str, email: str, password_hash: str) -> User:
        user = User(
            username=username.casefold(),
            email=email.casefold(),
            password_hash=password_hash,
        )
        self.session.add(user)
        self.session.commit()
        self.session.refresh(user)
        return user


class BasketRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def replace_dataset(self, records: list[CleanBasketItem]) -> None:
        if not records:
            raise ValueError("No valid basket rows were found; existing data was not changed.")

        self.session.execute(delete(BasketItem))
        self.session.execute(delete(BasketTransaction))
        self.session.execute(delete(Item))
        self.session.execute(delete(Member))

        members = {
            member_number: Member(member_number=member_number)
            for member_number in {record.member_number for record in records}
        }
        items = {
            item_name: Item(item_name=item_name)
            for item_name in {record.item_name for record in records}
        }
        transactions: dict[tuple[int, str], BasketTransaction] = {}
        for record in records:
            key = (record.member_number, record.purchase_date)
            transactions.setdefault(
                key,
                BasketTransaction(
                    member_number=record.member_number,
                    purchase_date=key[1],
                ),
            )

        self.session.add_all(members.values())
        self.session.add_all(items.values())
        self.session.flush()
        self.session.add_all(transactions.values())
        self.session.flush()
        self.session.add_all(
            [
                BasketItem(
                    transaction_id=transactions[
                        (record.member_number, record.purchase_date)
                    ].transaction_id,
                    item_id=items[record.item_name].item_id,
                    quantity=record.quantity,
                )
                for record in records
            ]
        )
        self.session.commit()

    def summary(self) -> dict[str, int]:
        statement = (
            select(
                func.coalesce(func.sum(BasketItem.quantity), 0).label("records"),
                func.count(distinct(BasketTransaction.member_number)).label("members"),
                func.count(distinct(Item.item_id)).label("items"),
                func.count(distinct(BasketTransaction.transaction_id)).label("baskets"),
            )
            .select_from(BasketTransaction)
            .join(BasketItem)
            .join(Item)
        )
        row = self.session.execute(statement).mappings().one()
        return {key: int(value) for key, value in row.items()}

    def run_sql_example(self, query_name: str) -> dict[str, Any]:
        statement = SQL_QUERY_EXAMPLES.get(query_name)
        if statement is None:
            raise LookupError("That read-only SQL example is not available.")
        rows = self.session.execute(text(statement)).mappings()
        return {"sql": statement, "rows": [dict(row) for row in rows]}

    def top_items(self, limit: int = 10, descending: bool = True) -> list[dict[str, Any]]:
        purchases = func.sum(BasketItem.quantity).label("purchases")
        ordering = purchases.desc() if descending else purchases.asc()
        statement = (
            select(Item.item_name, purchases)
            .join(BasketItem, BasketItem.item_id == Item.item_id)
            .group_by(Item.item_id)
            .order_by(ordering, Item.item_name)
            .limit(limit)
        )
        return [dict(row) for row in self.session.execute(statement).mappings()]

    def active_members(self, limit: int = 10) -> list[dict[str, Any]]:
        baskets = func.count(distinct(BasketTransaction.transaction_id)).label("baskets")
        purchases = func.coalesce(func.sum(BasketItem.quantity), 0).label("purchases")
        statement = (
            select(BasketTransaction.member_number, baskets, purchases)
            .join(BasketItem, BasketItem.transaction_id == BasketTransaction.transaction_id)
            .group_by(BasketTransaction.member_number)
            .order_by(purchases.desc(), BasketTransaction.member_number)
            .limit(limit)
        )
        return [dict(row) for row in self.session.execute(statement).mappings()]

    def daily_activity(self) -> list[dict[str, Any]]:
        day = BasketTransaction.purchase_date.label("date")
        baskets = func.count(BasketTransaction.transaction_id).label("baskets")
        statement = select(day, baskets).group_by(day).order_by(day)
        return [dict(row) for row in self.session.execute(statement).mappings()]

    def monthly_activity(self) -> list[dict[str, Any]]:
        month = func.substr(BasketTransaction.purchase_date, 1, 7).label("month")
        baskets = func.count(BasketTransaction.transaction_id).label("baskets")
        statement = select(month, baskets).group_by(month).order_by(month)
        return [dict(row) for row in self.session.execute(statement).mappings()]

    def basket_sizes(self) -> list[dict[str, Any]]:
        basket_sizes = (
            select(
                BasketItem.transaction_id.label("transaction_id"),
                func.sum(BasketItem.quantity).label("basket_size"),
            )
            .group_by(BasketItem.transaction_id)
            .subquery()
        )
        statement = (
            select(
                basket_sizes.c.basket_size,
                func.count().label("basket_count"),
            )
            .group_by(basket_sizes.c.basket_size)
            .order_by(basket_sizes.c.basket_size)
        )
        return [dict(row) for row in self.session.execute(statement).mappings()]

    def common_pairs(self, limit: int = 10) -> list[dict[str, Any]]:
        left = aliased(BasketItem)
        right = aliased(BasketItem)
        left_item = aliased(Item)
        right_item = aliased(Item)
        item_a = func.least(left_item.item_name, right_item.item_name).label("item_a")
        item_b = func.greatest(left_item.item_name, right_item.item_name).label("item_b")
        shared_baskets = func.count(distinct(left.transaction_id)).label("baskets_together")
        statement = (
            select(item_a, item_b, shared_baskets)
            .select_from(left)
            .join(
                right,
                and_(
                    right.transaction_id == left.transaction_id,
                    right.item_id > left.item_id,
                ),
            )
            .join(left_item, left_item.item_id == left.item_id)
            .join(right_item, right_item.item_id == right.item_id)
            .group_by(
                left.item_id,
                right.item_id,
                left_item.item_name,
                right_item.item_name,
            )
            .order_by(shared_baskets.desc(), item_a, item_b)
            .limit(limit)
        )
        return [dict(row) for row in self.session.execute(statement).mappings()]

    def item_graph(self) -> ItemCooccurrenceGraph:
        statement = select(BasketItem.transaction_id, Item.item_name).join(
            Item, Item.item_id == BasketItem.item_id
        ).order_by(BasketItem.transaction_id)
        baskets: dict[int, list[str]] = defaultdict(list)
        for transaction_id, item_name in self.session.execute(statement):
            baskets[transaction_id].append(item_name)
        return ItemCooccurrenceGraph(list(baskets.values()))

    def item_names(self) -> list[str]:
        statement = select(Item.item_name).order_by(Item.item_name)
        return list(self.session.scalars(statement))

    def filtered_records(
        self,
        *,
        member_number: int | None = None,
        item_name: str | None = None,
        start_date: date | None = None,
        end_date: date | None = None,
        min_basket_size: int | None = None,
        limit: int = 50_000,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        statement = (
            select(
                BasketTransaction.transaction_id,
                BasketTransaction.member_number,
                BasketTransaction.purchase_date,
                Item.item_id,
                Item.item_name,
                BasketItem.quantity,
            )
            .join(BasketItem, BasketItem.transaction_id == BasketTransaction.transaction_id)
            .join(Item, Item.item_id == BasketItem.item_id)
        )
        if member_number is not None:
            statement = statement.where(BasketTransaction.member_number == member_number)
        if item_name:
            statement = statement.where(Item.item_name.contains(item_name.strip().casefold()))
        if start_date is not None:
            statement = statement.where(BasketTransaction.purchase_date >= start_date.isoformat())
        if end_date is not None:
            statement = statement.where(BasketTransaction.purchase_date <= end_date.isoformat())
        if min_basket_size is not None:
            qualifying_baskets = (
                select(BasketItem.transaction_id)
                .group_by(BasketItem.transaction_id)
                .having(func.sum(BasketItem.quantity) >= min_basket_size)
            )
            statement = statement.where(BasketTransaction.transaction_id.in_(qualifying_baskets))
        statement = (
            statement.order_by(
                BasketTransaction.purchase_date.desc(),
                BasketTransaction.member_number,
                Item.item_name,
            )
            .limit(limit)
            .offset(offset)
        )
        return [dict(row) for row in self.session.execute(statement).mappings()]

    def members(self) -> list[int]:
        statement = select(Member.member_number).order_by(Member.member_number)
        return list(self.session.scalars(statement))

    def add_purchase(
        self, member_number: int, purchase_date: date, item_name: str, quantity: int
    ) -> None:
        item_name = " ".join(item_name.split()).casefold()
        date_key = purchase_date.isoformat()
        member = self.session.get(Member, member_number)
        if member is None:
            member = Member(member_number=member_number)
            self.session.add(member)
        item = self.session.scalar(select(Item).where(Item.item_name == item_name))
        if item is None:
            item = Item(item_name=item_name)
            self.session.add(item)
        self.session.flush()
        transaction = self.session.scalar(
            select(BasketTransaction).where(
                BasketTransaction.member_number == member_number,
                BasketTransaction.purchase_date == date_key,
            )
        )
        if transaction is None:
            transaction = BasketTransaction(
                member_number=member_number, purchase_date=date_key
            )
            self.session.add(transaction)
        self.session.flush()
        basket_item = self.session.get(
            BasketItem, (transaction.transaction_id, item.item_id)
        )
        if basket_item is None:
            self.session.add(
                BasketItem(
                    transaction_id=transaction.transaction_id,
                    item_id=item.item_id,
                    quantity=quantity,
                )
            )
        else:
            basket_item.quantity += quantity
        self.session.commit()

    def set_quantity(self, transaction_id: int, item_id: int, quantity: int) -> None:
        basket_item = self.session.get(BasketItem, (transaction_id, item_id))
        if basket_item is None:
            raise LookupError("The selected basket item was not found.")
        basket_item.quantity = quantity
        self.session.commit()

    def delete_purchase(self, transaction_id: int, item_id: int, *, actor_id: int | None = None) -> None:
        basket_item = self.session.get(BasketItem, (transaction_id, item_id))
        if basket_item is None:
            raise LookupError("The selected basket item was not found.")
        self.session.delete(basket_item)
        transaction = self.session.get(BasketTransaction, transaction_id)
        self.session.flush()
        remaining = self.session.scalar(
            select(func.count()).select_from(BasketItem).where(
                BasketItem.transaction_id == transaction_id
            )
        )
        if not remaining and transaction is not None:
            self.session.delete(transaction)
        if actor_id is not None:
            self.session.add(AccountAuditEvent(
                actor_id=actor_id, action="basket_item_deleted",
                reason=f"Removed item {item_id} from basket {transaction_id}",
            ))
        self.session.commit()
