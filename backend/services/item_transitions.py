"""
Item state machine — THE ONLY MODULE THAT MAY WRITE item._status.

The lint gate (scripts/lint_status.sh) enforces this: it greps for
`._status =`, `.status =`, `setattr(..., "status"`, `.values(status=`, and
`UPDATE items SET status` outside this file and fails CI on any hit.

Reference: backend/CLAUDE.md §Item State Machine (authoritative table).
Findings: I-1, I-3, I-5 from deep_system_review.md.

── On the 11-row table vs 8 unique (from, to) pairs ─────────────────────────
CLAUDE.md lists 11 transition rows. They collapse to 8 unique (from, to) pairs
because two pairs share a status edge but differ only in business context and
co-required records, NOT in actor-permission requirements:

  rows 2+3  →  in_stock → sold   (checkout AND exchange replacement)
  rows 6+7  →  sold → in_stock   (void AND return-resellable)

Both entries in each pair require the SAME minimum role (staff/admin
respectively). The distinction — is_exchange_item flag, clear_exchange_fields
flag, what Sale/Return/Exchange records the CALLER writes — lives in the caller,
not in this function. `transition_item_status` enforces only the (from, to, role)
triple. 8 edges fully cover the 11-row spec.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from models.audit import AuditLog
from models.exchange import Exchange, ExchangeStatus
from models.item import Item, ItemStatus


# ── Exceptions ────────────────────────────────────────────────────────────────

class ItemNotFoundError(Exception):
    """Item does not exist or has been soft-deleted."""


class ItemTransitionError(Exception):
    """Transition is illegal, from_status mismatch, role insufficient, or guard failed."""


# ── Transition table ──────────────────────────────────────────────────────────
# Authoritative source: backend/CLAUDE.md §Item State Machine.
# 8 unique (from, to) pairs covering the 11 table rows.
# See module docstring for why 11 rows map to 8 edges.

LEGAL_TRANSITIONS: frozenset[tuple[ItemStatus, ItemStatus]] = frozenset(
    {
        (ItemStatus.in_stock, ItemStatus.sold),      # checkout + exchange replacement
        (ItemStatus.in_stock, ItemStatus.archived),  # admin archive
        (ItemStatus.in_stock, ItemStatus.reserved),  # reservation (future)
        (ItemStatus.sold, ItemStatus.in_stock),      # void + return (resellable)
        (ItemStatus.sold, ItemStatus.archived),      # return (not resellable)
        (ItemStatus.sold, ItemStatus.exchanged),     # exchange completion (original item)
        (ItemStatus.reserved, ItemStatus.in_stock),  # reservation cancelled (future)
        (ItemStatus.reserved, ItemStatus.sold),      # reservation fulfilled (future)
    }
)

TERMINAL_STATES: frozenset[ItemStatus] = frozenset(
    {ItemStatus.archived, ItemStatus.exchanged}
)

# Minimum role required per transition.  Sets are role strings — actor_role
# must be a member.  superadmin inherits everything admin can do.
_ADMIN = frozenset({"admin", "superadmin"})
_STAFF = frozenset({"staff", "admin", "superadmin"})

TRANSITION_MIN_ROLES: dict[tuple[ItemStatus, ItemStatus], frozenset[str]] = {
    (ItemStatus.in_stock, ItemStatus.sold): _STAFF,
    (ItemStatus.in_stock, ItemStatus.archived): _ADMIN,
    (ItemStatus.in_stock, ItemStatus.reserved): _STAFF,
    (ItemStatus.sold, ItemStatus.in_stock): _ADMIN,
    (ItemStatus.sold, ItemStatus.archived): _ADMIN,
    (ItemStatus.sold, ItemStatus.exchanged): _STAFF,
    (ItemStatus.reserved, ItemStatus.in_stock): _STAFF,
    (ItemStatus.reserved, ItemStatus.sold): _STAFF,
}


# ── State machine ─────────────────────────────────────────────────────────────

async def transition_item_status(
    db: AsyncSession,
    item_id: int,
    from_status: ItemStatus,
    to_status: ItemStatus,
    actor_id: int,
    reason: str,
    *,
    actor_role: str,
    # Co-required fields for in_stock → sold (exchange-replacement path; rows 2 vs 3)
    is_exchange_item: bool = False,
    original_item_id: Optional[int] = None,
    # Co-required field for sold → in_stock (return path only; void does not clear)
    clear_exchange_fields: bool = False,
) -> Item:
    """
    The only function permitted to write item._status.

    Steps (backend/CLAUDE.md §What transition_item_status does):
    1.  Acquire SELECT … FOR UPDATE on the item row (P-1).
    2.  Read item._status from DB.
    3.  **Terminal-state guard on item._status** — fires BEFORE from_status
        comparison, so it is independent of the caller's argument.
    4.  Assert item._status == from_status (optimistic TOCTOU guard).
    5.  Assert (from_status, to_status) in LEGAL_TRANSITIONS.
    6.  Assert actor_role in TRANSITION_MIN_ROLES[(from_status, to_status)].
    7.  Run per-transition guards.
    8.  Write item._status and co-required fields.
    9.  Write audit_log entry in THIS session (P-14).
    10. Return item.  DO NOT COMMIT — caller owns the transaction (P-15).
    """
    # ── 1. Lock ───────────────────────────────────────────────────────────────
    result = await db.execute(
        select(Item)
        .where(Item.id == item_id, Item.deleted_at.is_(None))
        .with_for_update()
    )
    item = result.scalar_one_or_none()
    if item is None:
        raise ItemNotFoundError(f"Item {item_id} not found or has been deleted")

    # ── 2+3. Terminal-state guard (checked against item._status, not from_status) ──
    # This guard fires BEFORE the from_status comparison so it is independent of
    # whatever the caller passes as from_status.  Terminality is a property of
    # the actual persisted status, not the caller's claim about it.
    if item._status in TERMINAL_STATES:
        raise ItemTransitionError(
            f"Item {item_id} is in terminal state '{item._status.value}' — "
            f"no transitions are permitted"
        )

    # ── 4. from_status assertion (optimistic TOCTOU check) ───────────────────
    if item._status != from_status:
        raise ItemTransitionError(
            f"Item {item_id} is in status '{item._status.value}', "
            f"expected '{from_status.value}'"
        )

    # ── 5. Legal-transition check ─────────────────────────────────────────────
    if (from_status, to_status) not in LEGAL_TRANSITIONS:
        raise ItemTransitionError(
            f"Transition '{from_status.value}' → '{to_status.value}' is not in "
            f"the legal transition table"
        )

    # ── 6. Role check ─────────────────────────────────────────────────────────
    allowed_roles = TRANSITION_MIN_ROLES[(from_status, to_status)]
    if actor_role not in allowed_roles:
        raise ItemTransitionError(
            f"Role '{actor_role}' is not permitted to transition item "
            f"from '{from_status.value}' to '{to_status.value}' "
            f"(minimum: {sorted(allowed_roles)})"
        )

    # ── 7. Per-transition guards ──────────────────────────────────────────────
    if from_status == ItemStatus.sold and to_status == ItemStatus.in_stock:
        # Blocks void AND return: item in a pending exchange cannot be reversed.
        # Query only the ID (scalar) to avoid lazy-loading the Exchange object.
        pending_exchange_id = await db.scalar(
            select(Exchange.id).where(
                Exchange.original_item_id == item_id,
                Exchange.status == ExchangeStatus.pending,
            )
        )
        if pending_exchange_id is not None:
            raise ItemTransitionError(
                f"Item {item_id} has a pending exchange (id={pending_exchange_id}) "
                f"— resolve or cancel it before voiding or returning"
            )

    # ── 7.5. Validate actor ───────────────────────────────────────────────────
    # Every transition requires a committed users row. Background workers do not
    # call this function; all callers are authenticated HTTP handlers (P-11).
    actor_exists = await db.scalar(
        text("SELECT 1 FROM users WHERE id = :id"), {"id": actor_id}
    )
    if actor_exists is None:
        raise ItemTransitionError(
            f"Actor user_id={actor_id} does not exist — "
            "transitions require a committed users row"
        )

    # ── 8. Write status and co-required fields ────────────────────────────────
    now = datetime.now(timezone.utc)

    # THE ONLY LEGAL _status ASSIGNMENT SITE.
    item._status = to_status  # noqa: protected-access — intentional, lint gate exempts this file

    if to_status == ItemStatus.sold:
        item.sold_at = now
        if is_exchange_item:
            item.is_exchange_item = True
            if original_item_id is not None:
                item.original_item_id = original_item_id

    elif to_status == ItemStatus.exchanged:
        item.exchanged_at = now
        item.exchange_eligible = False

    if from_status == ItemStatus.sold and to_status == ItemStatus.in_stock:
        item.sold_at = None
        if clear_exchange_fields:
            item.exchange_eligible = False
            item.exchange_fee_paid = None

    if from_status == ItemStatus.sold and to_status == ItemStatus.archived:
        item.sold_at = None
        if clear_exchange_fields:
            item.exchange_eligible = False
            item.exchange_fee_paid = None

    # ── 9. Audit log (same transaction, P-14) ─────────────────────────────────
    db.add(
        AuditLog(
            table_name="items",
            record_id=item_id,
            action="UPDATE",
            old_values={"status": from_status.value},
            new_values={"status": to_status.value, "reason": reason},
            user_id=actor_id,
        )
    )

    # ── 10. Return — DO NOT COMMIT ────────────────────────────────────────────
    return item
