"""In-app notifications (the bell).

The first tests need no database. The rest run against TEST_DATABASE_URL only
(see conftest.py); that database needs db/migrations/notifications.sql applied.
Services open their own transaction with _transaction(); here it runs inside
the rolled-back conftest db_session.
"""

import uuid
from contextlib import contextmanager

import pytest
from sqlalchemy import text

import UniFlow_.notification_services as notification_services
import UniFlow_.project_services as project_services
import UniFlow_.review_services as review_services
from UniFlow_.notification_services import notify, quote_title
from UniFlow_.user_model import User


# --- no database --------------------------------------------------------------


def test_quote_title_shortens_and_collapses_spaces():
    assert quote_title("  Dock   scheduler ") == "“Dock scheduler”"
    long = quote_title("x" * 500)
    assert len(long) <= notification_services.MAX_TITLE_CHARS + 2
    assert long.endswith("…”")


@pytest.mark.parametrize("link", ["https://evil.test", "//evil.test", "javascript:x"])
def test_clean_rejects_outside_links(link):
    with pytest.raises(ValueError):
        notification_services._clean("project_assigned", "Hi", link)


def test_clean_rejects_unknown_kind():
    with pytest.raises(ValueError):
        notification_services._clean("party", "Hi", "/student/my-project")


# --- services (test database) -----------------------------------------------


@pytest.fixture
def in_test_transaction(db_session, monkeypatch):
    @contextmanager
    def _fake_transaction():
        yield db_session

    for module in (notification_services, project_services, review_services):
        monkeypatch.setattr(module, "_transaction", _fake_transaction)
    return db_session


def _make_user(session, role: str, status: str = "active") -> User:
    user = User(
        full_name=f"Test {role}",
        email=f"test-{uuid.uuid4().hex}@example.com",
        password_hash="test-only-not-a-real-password-hash",
        role=role,
        status=status,
        must_change_password=False,
    )
    session.add(user)
    session.flush()
    return user


def _rows(session, user_id: int):
    return session.execute(
        text(
            "SELECT kind, message, link, is_read FROM public.notifications "
            "WHERE user_id = :id ORDER BY id"
        ),
        {"id": user_id},
    ).all()


def test_notify_creates_one_row_per_user(in_test_transaction):
    session = in_test_transaction
    student = _make_user(session, "student")
    created = notify(
        session,
        [student.id, student.id],  # duplicates collapse
        "project_assigned",
        "You were assigned",
        "/student/my-project",
    )
    assert created == 1
    assert [(r.kind, r.link, r.is_read) for r in _rows(session, student.id)] == [
        ("project_assigned", "/student/my-project", False)
    ]


def test_submit_notifies_active_faculty_only(in_test_transaction, test_user):
    session = in_test_transaction
    active = _make_user(session, "faculty")
    pending = _make_user(session, "faculty", status="pending")

    project_id = project_services.submit_project(
        test_user.id, "Bell project", "Tests the bell.", []
    )

    rows = _rows(session, active.id)
    assert len(rows) == 1
    assert rows[0].kind == "project_submitted"
    assert "Bell project" in rows[0].message
    assert rows[0].link == f"/faculty/project/{project_id}"
    assert _rows(session, pending.id) == []


def test_review_notifies_the_sponsor(in_test_transaction, test_user, test_project):
    session = in_test_transaction
    faculty = _make_user(session, "faculty")

    review_services.review_project(
        faculty.id, test_project.id, "request_revision", "Please add a timeline."
    )

    rows = _rows(session, test_user.id)
    assert len(rows) == 1
    assert rows[0].kind == "project_revision_requested"
    assert rows[0].link == f"/sponsor/project/{test_project.id}"


def test_failed_review_creates_no_notification(in_test_transaction, test_user, test_project):
    session = in_test_transaction
    faculty = _make_user(session, "faculty")
    with pytest.raises(ValueError):
        # Notes are required to reject, so nothing is saved.
        review_services.review_project(faculty.id, test_project.id, "reject", "")
    assert _rows(session, test_user.id) == []


def test_read_functions_only_touch_own_rows(in_test_transaction):
    session = in_test_transaction
    alice = _make_user(session, "student")
    bob = _make_user(session, "student")
    notify(session, [alice.id, bob.id], "project_assigned", "Assigned", "/student/my-project")

    assert notification_services.count_unread(alice.id) == 1
    bob_item = notification_services.list_notifications(bob.id)[0]

    # Alice can't mark Bob's notification read.
    assert notification_services.mark_read(alice.id, int(bob_item["id"])) is False
    assert notification_services.count_unread(bob.id) == 1

    assert notification_services.mark_read(bob.id, int(bob_item["id"])) is True
    assert notification_services.count_unread(bob.id) == 0

    assert notification_services.mark_all_read(alice.id) == 1
    assert notification_services.count_unread(alice.id) == 0
