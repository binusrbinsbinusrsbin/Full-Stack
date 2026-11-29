"""Item 5: sponsor project links.

Runs against TEST_DATABASE_URL only (see conftest.py). The test database needs
the current schema plus db/migrations/sprint5.sql (for public.project_links).

The service functions open their own transaction with _transaction(); these
tests point that at the conftest db_session, so everything is rolled back.
"""

from contextlib import contextmanager

import pytest
from sqlalchemy import text

import UniFlow_.project_services as project_services
import UniFlow_.sponsor_review_services as sponsor_review_services
from UniFlow_.project_link_services import (
    MAX_LINKS,
    clean_links,
    list_project_links,
    with_row_added,
    with_row_field,
    with_row_removed,
)


# --- clean_links (no database) ----------------------------------------------


def test_clean_links_trims_and_drops_blank_rows():
    assert clean_links(
        [
            {"label": "  Repo ", "url": " https://github.com/example/repo "},
            {"label": "", "url": "   "},
            {"label": "Docs", "url": "http://example.com/docs?a=1#x"},
        ]
    ) == [
        {"label": "Repo", "url": "https://github.com/example/repo"},
        {"label": "Docs", "url": "http://example.com/docs?a=1#x"},
    ]


def test_clean_links_none_and_empty():
    assert clean_links(None) == []
    assert clean_links([]) == []


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "ftp://example.com/file",
        "example.com",
        "https://",
        "https:///path",
        "https://exa mple.com",
        "https://example.com/\nnext",
        "data:text/html,hi",
        "https://[::1",
    ],
)
def test_clean_links_rejects_bad_urls(url):
    with pytest.raises(ValueError, match="Link 1"):
        clean_links([{"label": "Bad", "url": url}])


def test_clean_links_needs_label_and_url():
    with pytest.raises(ValueError, match="Link 2: add a label"):
        clean_links([{"label": "A", "url": "https://a.test"}, {"label": "", "url": "https://b.test"}])
    with pytest.raises(ValueError, match="Link 1: add a URL"):
        clean_links([{"label": "A", "url": ""}])


def test_clean_links_limits():
    with pytest.raises(ValueError, match="80"):
        clean_links([{"label": "x" * 81, "url": "https://a.test"}])
    with pytest.raises(ValueError, match="2048"):
        clean_links([{"label": "Long", "url": "https://a.test/" + "x" * 2040}])
    with pytest.raises(ValueError, match="already listed"):
        clean_links([{"label": "A", "url": "https://a.test"}, {"label": "B", "url": "https://a.test"}])
    with pytest.raises(ValueError, match=f"at most {MAX_LINKS}"):
        clean_links(
            [{"label": f"L{i}", "url": f"https://a.test/{i}"} for i in range(MAX_LINKS + 1)]
        )


def test_form_row_helpers():
    rows = with_row_added([])
    assert rows == [{"label": "", "url": ""}]
    rows = with_row_field(rows, 0, "url", "https://a.test")
    assert rows == [{"label": "", "url": "https://a.test"}]
    assert with_row_field(rows, 5, "url", "x") == rows  # out of range: no change
    assert with_row_field(rows, 0, "id", "x") == rows  # unknown field: no change
    assert with_row_removed(rows, 0) == []
    full = [{"label": "", "url": ""}] * MAX_LINKS
    assert len(with_row_added(full)) == MAX_LINKS


# --- services (test database) -----------------------------------------------


@pytest.fixture
def in_test_transaction(db_session, monkeypatch):
    """Run the services' _transaction() inside the rolled-back test session."""

    @contextmanager
    def _fake_transaction():
        yield db_session

    monkeypatch.setattr(project_services, "_transaction", _fake_transaction)
    monkeypatch.setattr(sponsor_review_services, "_transaction", _fake_transaction)
    return db_session


def _project_count(session, sponsor_id: int) -> int:
    return int(
        session.execute(
            text("SELECT count(*) FROM public.projects WHERE sponsor_id = :id"),
            {"id": sponsor_id},
        ).scalar_one()
    )


def test_submit_saves_links_in_order(in_test_transaction, test_user):
    links = [
        {"label": "Repo", "url": "https://github.com/example/repo"},
        {"label": "", "url": ""},
        {"label": "Demo", "url": "https://demo.example.com"},
        {"label": "Docs", "url": "https://docs.example.com"},
    ]
    project_id = project_services.submit_project(
        test_user.id, "Linked project", "Has links.", [], links
    )

    assert list_project_links(in_test_transaction, project_id) == [
        {"label": "Repo", "url": "https://github.com/example/repo"},
        {"label": "Demo", "url": "https://demo.example.com"},
        {"label": "Docs", "url": "https://docs.example.com"},
    ]
    positions = in_test_transaction.execute(
        text(
            "SELECT position FROM public.project_links "
            "WHERE project_id = :id ORDER BY position"
        ),
        {"id": project_id},
    ).scalars().all()
    assert positions == [0, 1, 2]

    details = project_services.get_faculty_project_details(project_id)
    assert [link["label"] for link in details["links"]] == ["Repo", "Demo", "Docs"]


def test_submit_with_bad_url_saves_nothing(in_test_transaction, test_user):
    before = _project_count(in_test_transaction, test_user.id)
    with pytest.raises(ValueError):
        project_services.submit_project(
            test_user.id,
            "Bad link",
            "Should not be saved.",
            [],
            [{"label": "Bad", "url": "javascript:alert(1)"}],
        )
    assert _project_count(in_test_transaction, test_user.id) == before


def test_submit_rejects_six_links(in_test_transaction, test_user):
    before = _project_count(in_test_transaction, test_user.id)
    with pytest.raises(ValueError, match=f"at most {MAX_LINKS}"):
        project_services.submit_project(
            test_user.id,
            "Too many links",
            "Should not be saved.",
            [],
            [{"label": f"L{i}", "url": f"https://a.test/{i}"} for i in range(6)],
        )
    assert _project_count(in_test_transaction, test_user.id) == before


def test_database_rejects_unsafe_url(db_session, test_project):
    """The check constraint backs up clean_links for any other writer."""
    with pytest.raises(Exception):
        with db_session.begin_nested():
            db_session.execute(
                text(
                    "INSERT INTO public.project_links (project_id, label, url) "
                    "VALUES (:id, 'x', 'javascript:alert(1)')"
                ),
                {"id": test_project.id},
            )


def test_resubmit_replaces_links_and_none_keeps_them(
    in_test_transaction, test_user, test_project
):
    session = in_test_transaction
    session.execute(
        text("UPDATE public.projects SET status = 'revision_requested' WHERE id = :id"),
        {"id": test_project.id},
    )
    session.execute(
        text(
            "INSERT INTO public.project_links (project_id, label, url, position) "
            "VALUES (:id, 'Old', 'https://old.test', 0)"
        ),
        {"id": test_project.id},
    )

    detail = sponsor_review_services.get_sponsor_project(test_user.id, test_project.id)
    assert detail["links"] == [{"label": "Old", "url": "https://old.test"}]

    sponsor_review_services.resubmit_project(
        test_user.id,
        test_project.id,
        "New title",
        "New description",
        [{"label": "New", "url": "https://new.test"}],
    )
    assert list_project_links(session, test_project.id) == [
        {"label": "New", "url": "https://new.test"}
    ]

    session.execute(
        text("UPDATE public.projects SET status = 'revision_requested' WHERE id = :id"),
        {"id": test_project.id},
    )
    sponsor_review_services.resubmit_project(
        test_user.id, test_project.id, "Again", "Again", None
    )
    assert list_project_links(session, test_project.id) == [
        {"label": "New", "url": "https://new.test"}
    ]


def test_resubmit_with_bad_link_changes_nothing(
    in_test_transaction, test_user, test_project
):
    session = in_test_transaction
    session.execute(
        text("UPDATE public.projects SET status = 'revision_requested' WHERE id = :id"),
        {"id": test_project.id},
    )
    with pytest.raises(ValueError):
        sponsor_review_services.resubmit_project(
            test_user.id,
            test_project.id,
            "Changed",
            "Changed",
            [{"label": "Bad", "url": "ftp://x.test"}],
        )
    row = session.execute(
        text("SELECT title, status FROM public.projects WHERE id = :id"),
        {"id": test_project.id},
    ).one()
    assert (row.title, row.status) == ("Test Project", "revision_requested")
