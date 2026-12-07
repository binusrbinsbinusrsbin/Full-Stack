"""Administrative dashboard reports (/admin/reports).

Runs against TEST_DATABASE_URL only (see conftest.py). The reports are
read-only; every row the tests insert is rolled back. The test database may
already hold seed data, so assertions look only at the rows made here.
"""

import csv
import io
import uuid
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from sqlalchemy import text

import UniFlow_.admin_report_services as reports
from UniFlow_.admin_report_services import export_report_csv, get_admin_reports


# --- no database --------------------------------------------------------------


def test_unknown_report_kind_is_rejected():
    with pytest.raises(ValueError):
        export_report_csv(1, "salaries")


@pytest.mark.parametrize("value", ["=SUM(A1)", "+1", "-2", "@x", "\tx", "\rx"])
def test_csv_cells_cannot_run_as_formulas(value):
    assert reports._safe_cell(value) == "'" + value


def test_percent():
    assert reports._percent(3, 4) == "75%"
    assert reports._percent(0, 0) == "–"


# --- test database ------------------------------------------------------------


@pytest.fixture
def db(db_session, monkeypatch):
    """Services read with _get_engine().connect(); point that at the
    rolled-back test session."""

    @contextmanager
    def _connect():
        with db_session.begin_nested():
            yield db_session

    class _Engine:
        def connect(self):
            return _connect()

    monkeypatch.setattr(reports, "_get_engine", lambda: _Engine())
    return db_session


def _insert(session, sql: str, params: dict) -> int:
    return int(session.execute(text(sql + " RETURNING id"), params).scalar_one())


def _user(session, role: str, name: str) -> int:
    return _insert(
        session,
        "INSERT INTO public.users "
        "(full_name, email, password_hash, role, status, must_change_password) "
        "VALUES (:name, :email, 'test-only', :role, 'active', FALSE)",
        {"name": name, "email": f"{name.lower()}-{uuid.uuid4().hex}@example.test", "role": role},
    )


def _admin(session) -> int:
    """The database allows one system admin: reuse it (made active for the
    test, rolled back afterwards) or create one on an empty database."""
    admin = session.execute(
        text("SELECT id FROM public.users WHERE role = 'system_admin' LIMIT 1")
    ).scalar_one_or_none()
    if admin is None:
        return _user(session, "system_admin", "Admin")
    session.execute(
        text(
            "UPDATE public.users SET status = 'active', must_change_password = FALSE "
            "WHERE id = :id"
        ),
        {"id": admin},
    )
    return int(admin)


@pytest.fixture
def world(db):
    """Course A (faculty A): students s1-s3. Course B (faculty B): s4.

    P1 (capacity 3): s1, s2 assigned via A. Milestones: one overdue with an
        open ticket for s1 and one in Review for s2, one overdue with only Done
        tickets, one in the future.
    P2 (no limit): shared with A, nobody assigned -> unstaffed.
    P3 (capacity 1): s3 assigned -> full. Overdue milestone with an open
        ticket for s3, and one for s4 who is not on P3's team.
    P4 (capacity 2): s4 assigned via B -> open seats.
    P5: pending, never shown.
    Rankings in A: s1 ranked P1 first; s2 ranked P2 and P3 but got P1;
    s3 ranked nothing.
    """
    s = db
    w = SimpleNamespace()
    tag = uuid.uuid4().hex[:6]
    w.admin = _admin(s)
    w.faculty_a = _user(s, "faculty", "ReportFacultyA")
    w.faculty_b = _user(s, "faculty", "ReportFacultyB")
    w.sponsor = _user(s, "sponsor", "ReportSponsor")
    w.s = [_user(s, "student", f"ReportStudent{n}") for n in range(1, 5)]
    w.course_a = _insert(
        s,
        "INSERT INTO public.courses (name, code, term, faculty_id) "
        f"VALUES ('Course A', 'RA{tag}', 'Fall 2026', :f)",
        {"f": w.faculty_a},
    )
    w.course_b = _insert(
        s,
        "INSERT INTO public.courses (name, code, term, faculty_id) "
        f"VALUES ('Course B', 'RB{tag}', 'Fall 2026', :f)",
        {"f": w.faculty_b},
    )
    w.titles = {}
    w.p = []
    for n, (status, capacity) in enumerate(
        [("accepted", 3), ("accepted", None), ("accepted", 1), ("accepted", 2), ("pending", None)],
        start=1,
    ):
        title = f"Report Project {n} {tag}"
        pid = _insert(
            s,
            "INSERT INTO public.projects (sponsor_id, title, description, status, capacity) "
            "VALUES (:sp, :t, 'x', :st, :cap)",
            {"sp": w.sponsor, "t": title, "st": status, "cap": capacity},
        )
        w.p.append(pid)
        w.titles[pid] = title
    for pid, course, faculty in [
        (w.p[0], w.course_a, w.faculty_a),
        (w.p[1], w.course_a, w.faculty_a),
        (w.p[2], w.course_a, w.faculty_a),
        (w.p[3], w.course_b, w.faculty_b),
    ]:
        s.execute(
            text(
                "INSERT INTO public.project_course_visibility (project_id, course_id, shared_by) "
                "VALUES (:p, :c, :f)"
            ),
            {"p": pid, "c": course, "f": faculty},
        )
    for student, course in [(w.s[0], w.course_a), (w.s[1], w.course_a), (w.s[2], w.course_a), (w.s[3], w.course_b)]:
        s.execute(
            text("INSERT INTO public.course_enrollments (course_id, student_id) VALUES (:c, :s)"),
            {"c": course, "s": student},
        )
    for student, project, course, faculty in [
        (w.s[0], w.p[0], w.course_a, w.faculty_a),
        (w.s[1], w.p[0], w.course_a, w.faculty_a),
        (w.s[2], w.p[2], w.course_a, w.faculty_a),
        (w.s[3], w.p[3], w.course_b, w.faculty_b),
    ]:
        s.execute(
            text(
                "INSERT INTO public.project_assignment (student, project, course, assigned_by) "
                "VALUES (:s, :p, :c, :by)"
            ),
            {"s": student, "p": project, "c": course, "by": faculty},
        )
    for student, project, rank in [
        (w.s[0], w.p[0], 1),
        (w.s[1], w.p[1], 1),
        (w.s[1], w.p[2], 2),
    ]:
        s.execute(
            text(
                "INSERT INTO public.student_preference (student, project, course, rank) "
                "VALUES (:s, :p, :c, :r)"
            ),
            {"s": student, "p": project, "c": w.course_a, "r": rank},
        )

    def milestone(project: int, title: str, due: str) -> int:
        return _insert(
            s,
            "INSERT INTO public.milestone (project, title, description, due_date, created_by) "
            "VALUES (:p, :t, 'x', CAST(:d AS date), :by)",
            {"p": project, "t": title, "d": due, "by": w.faculty_a},
        )

    def ticket(project: int, milestone_id: int, title: str, status: str, assignee: int):
        s.execute(
            text(
                "INSERT INTO public.ticket "
                "(project, title, description, status, priority, assignee, milestone, created_by) "
                "VALUES (:p, :t, 'x', :st, 'Low', :a, :m, :by)"
            ),
            {"p": project, "t": title, "st": status, "a": assignee, "m": milestone_id, "by": w.faculty_a},
        )

    late = milestone(w.p[0], "Late", "2000-01-01")
    done = milestone(w.p[0], "Late but done", "2000-01-02")
    future = milestone(w.p[0], "Future", "2999-01-01")
    late3 = milestone(w.p[2], "Late P3", "2001-05-01")
    w.ticket_open = f"Open ticket {tag}"
    w.ticket_review = f"Review ticket {tag}"
    w.ticket_done = f"Done ticket {tag}"
    w.ticket_future = f"Future ticket {tag}"
    w.ticket_p3 = f"P3 ticket {tag}"
    w.ticket_outsider = f"Outsider ticket {tag}"
    ticket(w.p[0], late, w.ticket_open, "To Do", w.s[0])
    ticket(w.p[0], late, w.ticket_review, "Review", w.s[1])
    ticket(w.p[0], done, w.ticket_done, "Done", w.s[0])
    ticket(w.p[0], future, w.ticket_future, "To Do", w.s[0])
    ticket(w.p[2], late3, w.ticket_p3, "In Progress", w.s[2])
    ticket(w.p[2], late3, w.ticket_outsider, "To Do", w.s[3])
    return w


def _by(rows: list[dict], key: str, value: str) -> dict | None:
    return next((r for r in rows if r[key] == value), None)


def test_only_the_system_admin_can_view(world):
    for actor in (world.faculty_a, world.s[0], world.sponsor):
        with pytest.raises(PermissionError):
            get_admin_reports(actor)
        with pytest.raises(PermissionError):
            export_report_csv(actor, "behind")


def test_inactive_admin_is_refused(world, db):
    db.execute(
        text("UPDATE public.users SET must_change_password = TRUE WHERE id = :id"),
        {"id": world.admin},
    )
    with pytest.raises(PermissionError):
        get_admin_reports(world.admin)


def test_projects_behind_schedule(world):
    behind = get_admin_reports(world.admin)["behind"]
    p1 = _by(behind, "title", world.titles[world.p[0]])
    assert p1 is not None
    # Only the late milestone with open tickets counts; both its tickets are open.
    assert p1["overdue_milestones"] == "1"
    assert p1["open_tickets"] == "2"
    assert p1["oldest_due"] == "2000-01-01"
    assert p1["href"] == f"/project/{world.p[0]}/workspace"
    p3 = _by(behind, "title", world.titles[world.p[2]])
    assert p3 is not None and p3["open_tickets"] == "2"
    assert _by(behind, "title", world.titles[world.p[1]]) is None


def test_students_with_overdue_tickets(world):
    overdue = get_admin_reports(world.admin)["overdue"]
    tickets = {r["ticket"] for r in overdue}
    assert {world.ticket_open, world.ticket_review, world.ticket_p3} <= tickets
    # Done, not yet due, and a student no longer on the team are left out.
    assert not {world.ticket_done, world.ticket_future, world.ticket_outsider} & tickets
    row = _by(overdue, "ticket", world.ticket_open)
    assert row["due_date"] == "2000-01-01"
    assert int(row["days_overdue"]) > 0


def test_faculty_teams(world):
    faculty = get_admin_reports(world.admin)["faculty"]
    names = [r["faculty"] for r in faculty]
    a = faculty[names.index("ReportFacultyA")]
    b = faculty[names.index("ReportFacultyB")]
    assert (a["courses"], a["teams"], a["students"]) == ("1", "2", "3")
    assert (b["courses"], b["teams"], b["students"]) == ("1", "1", "1")
    # Sorted by teams, most first.
    assert names.index("ReportFacultyA") < names.index("ReportFacultyB")


def test_top_three_choices(world):
    rows = get_admin_reports(world.admin)["top_three"]
    a = next(r for r in rows if r["course"].startswith("RA"))
    # s1 got their 1st choice; s2 ranked but got an unranked project; s3 never ranked.
    assert (a["assigned"], a["top_three"], a["first_choice"], a["no_rankings"]) == ("3", "1", "1", "1")
    assert a["rate"] == "33%"


def test_unstaffed_projects(world):
    gaps = get_admin_reports(world.admin)["unstaffed"]
    p2 = _by(gaps, "title", world.titles[world.p[1]])
    p4 = _by(gaps, "title", world.titles[world.p[3]])
    assert p2["status"] == "Unstaffed" and p2["seats"] == "0 / no limit"
    assert p4["status"] == "Open seats" and p4["seats"] == "1 / 2"
    # P1 has open seats (2 / 3); P3 is full; P5 is pending.
    assert _by(gaps, "title", world.titles[world.p[0]])["seats"] == "2 / 3"
    assert _by(gaps, "title", world.titles[world.p[2]]) is None
    assert _by(gaps, "title", world.titles[world.p[4]]) is None


def test_summary_counts_match_the_tables(world):
    data = get_admin_reports(world.admin)
    summary = data["summary"]
    assert summary["behind_projects"] == len(data["behind"])
    assert summary["overdue_tickets"] == len(data["overdue"])
    assert summary["overdue_students"] == len({r["email"] for r in data["overdue"]})
    assert summary["unstaffed_projects"] == sum(r["status"] == "Unstaffed" for r in data["unstaffed"])


@pytest.mark.parametrize(
    "kind,header",
    [
        ("behind", ["project", "courses", "overdue_milestones", "open_tickets", "oldest_due"]),
        ("overdue", ["student", "email", "project", "ticket", "status", "milestone", "due_date", "days_overdue"]),
        ("faculty", ["faculty", "email", "courses", "teams", "students"]),
        ("top_three", ["course", "faculty", "assigned", "top_three", "first_choice", "no_rankings", "top_three_rate"]),
        ("unstaffed", ["project", "courses", "seats", "status"]),
    ],
)
def test_csv_exports(world, kind, header):
    filename, content = export_report_csv(world.admin, kind)
    assert filename.startswith(f"uniflow_{kind}_") and filename.endswith(".csv")
    rows = list(csv.reader(io.StringIO(content)))
    assert rows[0] == header
    assert len(rows) > 1


def test_csv_export_escapes_formula_titles(world, db):
    """A project titled like a formula comes out of the CSV as text."""
    title = "=1+1 " + world.titles[world.p[1]]
    db.execute(
        text("UPDATE public.projects SET title = :t WHERE id = :id"),
        {"t": title, "id": world.p[1]},
    )
    _, content = export_report_csv(world.admin, "unstaffed")
    projects = [row[0] for row in csv.reader(io.StringIO(content))]
    assert "'" + title in projects
    assert title not in projects
