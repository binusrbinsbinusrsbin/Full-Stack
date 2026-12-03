"""In-app notifications: the bell in the top bar.

Writing: the services that perform an action (submit, review, assign) call
notify() / notify_active_faculty() with their own open session. The insert
runs in a SAVEPOINT inside that same transaction, so:
  - if the action rolls back, its notifications roll back with it;
  - if only the notification insert fails (for example the table is missing on
    a branch that hasn't run notifications.sql yet), it is logged and the
    action itself still succeeds.

Reading: list/count/mark functions take the signed-in user's id and only ever
touch that user's rows (every query filters on user_id).
"""

import logging
from typing import Iterable, TypedDict

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from UniFlow_.user_services import _transaction, _validate_user_id

KINDS = frozenset(
    {
        "project_submitted",
        "project_resubmitted",
        "project_accepted",
        "project_revision_requested",
        "project_rejected",
        "project_assigned",
    }
)
MAX_MESSAGE_CHARS = 300
MAX_TITLE_CHARS = 120
LIST_LIMIT = 20


class NotificationItem(TypedDict):
    id: str
    message: str
    link: str
    is_read: bool
    created_label: str


def quote_title(title: object) -> str:
    """A project title for a message, shortened so the message stays short."""
    value = " ".join(str(title or "").split())
    if len(value) > MAX_TITLE_CHARS:
        value = value[: MAX_TITLE_CHARS - 1].rstrip() + "…"
    return f"“{value}”"


def _clean(kind: str, message: str, link: str) -> tuple[str, str, str]:
    if kind not in KINDS:
        raise ValueError(f"Unknown notification kind: {kind}")
    message = " ".join(str(message).split())
    if not message:
        raise ValueError("A notification needs a message.")
    if len(message) > MAX_MESSAGE_CHARS:
        message = message[: MAX_MESSAGE_CHARS - 1].rstrip() + "…"
    link = str(link or "")
    if link and (not link.startswith("/") or link.startswith("//")):
        raise ValueError("Notification links must be in-app paths.")
    return kind, message, link


def notify(
    session: Session,
    user_ids: Iterable[int],
    kind: str,
    message: str,
    link: str = "",
) -> int:
    """Queue one notification per user inside the caller's transaction.

    Returns how many were created (0 if the insert failed; see module doc).
    """
    kind, message, link = _clean(kind, message, link)
    recipients = sorted({int(user_id) for user_id in user_ids if int(user_id) > 0})
    if not recipients:
        return 0
    try:
        with session.begin_nested():
            session.execute(
                text(
                    "INSERT INTO public.notifications (user_id, kind, message, link) "
                    "VALUES (:user_id, :kind, :message, :link)"
                ),
                [
                    {"user_id": user_id, "kind": kind, "message": message, "link": link}
                    for user_id in recipients
                ],
            )
    except SQLAlchemyError:
        logging.exception("Could not create %s notification", kind)
        return 0
    return len(recipients)


def notify_active_faculty(session: Session, kind: str, message: str, link: str = "") -> int:
    """Notify every active faculty member (any of them can review a project)."""
    faculty_ids = session.execute(
        text(
            "SELECT id FROM public.users "
            "WHERE role = 'faculty' AND status = 'active'"
        )
    ).scalars().all()
    return notify(session, faculty_ids, kind, message, link)


def _label(created_at) -> str:
    return created_at.strftime("%b %d, %I:%M %p").replace(" 0", " ")


def list_notifications(user_id: int, limit: int = LIST_LIMIT) -> list[NotificationItem]:
    """The user's newest notifications, newest first."""
    _validate_user_id(user_id)
    limit = max(1, min(int(limit), 50))
    with _transaction() as session:
        rows = session.execute(
            text(
                "SELECT id, message, link, is_read, created_at "
                "FROM public.notifications WHERE user_id = :user_id "
                "ORDER BY id DESC LIMIT :limit"
            ),
            {"user_id": user_id, "limit": limit},
        ).all()
    return [
        NotificationItem(
            id=str(row.id),
            message=str(row.message),
            link=str(row.link or ""),
            is_read=bool(row.is_read),
            created_label=_label(row.created_at),
        )
        for row in rows
    ]


def count_unread(user_id: int) -> int:
    _validate_user_id(user_id)
    with _transaction() as session:
        return int(
            session.execute(
                text(
                    "SELECT count(*) FROM public.notifications "
                    "WHERE user_id = :user_id AND NOT is_read"
                ),
                {"user_id": user_id},
            ).scalar_one()
        )


def mark_read(user_id: int, notification_id: int) -> bool:
    """Mark one of the user's notifications read. False if it isn't theirs."""
    _validate_user_id(user_id)
    notification_id = int(notification_id)
    with _transaction() as session:
        updated = session.execute(
            text(
                "UPDATE public.notifications SET is_read = TRUE "
                "WHERE id = :id AND user_id = :user_id RETURNING id"
            ),
            {"id": notification_id, "user_id": user_id},
        ).first()
    return updated is not None


def mark_all_read(user_id: int) -> int:
    _validate_user_id(user_id)
    with _transaction() as session:
        result = session.execute(
            text(
                "UPDATE public.notifications SET is_read = TRUE "
                "WHERE user_id = :user_id AND NOT is_read"
            ),
            {"user_id": user_id},
        )
    return int(result.rowcount or 0)
