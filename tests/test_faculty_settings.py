"""Items 3 and 4: preference slots per course, and project capacity.

The first tests need no database. The rest run against TEST_DATABASE_URL only
(see conftest.py); that database needs db/migrations/sprint5.sql applied.
Services open their own transaction with _transaction(); here it runs inside a
savepoint of the conftest db_session, so everything is rolled back.
"""

import uuid
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from sqlalchemy import text

import UniFlow_.course_assignment_services as assignment_services
import UniFlow_.preference_services as preference_services
import UniFlow_.project_capacity_services as capacity_services
from UniFlow_.preference_services import TooManyRankedError, rank_label
from UniFlow_.project_capacity_services import parse_capacity


# --- no database --------------------------------------------------------------


@pytest.mark.parametrize(
    "rank,label",
    [
        (1, "1st choice"),
        (2, "2nd choice"),
        (3, "3rd choice"),
        (4, "4th choice"),
        (10, "10th choice"),
        (11, "11th choice"),
        (12, "12th choice"),
        (13, "13th choice"),
        (21, "21st choice"),
    ],
)
def test_rank_label(rank, label):
    assert rank_label(rank) == label


@pytest.mark.parametrize(
    "value,expected", [("", None), ("  ", None), (None, None), ("4", 4), (" 12 ", 12), (7, 7)]
)
def test_parse_capacity(value, expected):
    assert parse_capacity(value) == expected


@pytest.mark.parametrize("value", ["-1", "2.5", "abc", "1000", True])
def test_parse_capacity_rejects(value):
    with pytest.raises(ValueError):
        parse_capacity(value)


def test_manual_dropdown_shows_seats():
    seat_label = assignment_services._seat_label
    assert seat_label(SimpleNamespace(title="Dock", capacity=4, taken=3)) == "Dock (3/4)"
    assert seat_label(SimpleNamespace(title="Dock", capacity=None, taken=3)) == "Dock"
    assert seat_label(SimpleNamespace(title="Dock")) == "Dock"


# --- test database ------------------------------------------------------------


@pytest.fixture
def in_test_transaction(db_session, monkeypatch):
    """Run each service call in a savepoint of the rolled-back test session,
    so a failed call (like a real transaction) changes nothing."""

    @contextmanager
    def _fake_transaction():
        with db_session.begin_nested():
            yield db_session

    class _Engine:
        # get_student_preference_forms reads with _get_engine().connect().
        def connect(self):
            return _fake_transaction()

    for module in (preference_services, assignment_services, capacity_services):
        monkeypatch.setattr(module, "_transaction", _fake_transaction)
    monkeypatch.setattr(preference_services, "_get_engine", lambda: _Engine())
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


@pytest.fixture
def world(in_test_transaction):
    """Two courses (A's and B's), three accepted projects.

    P1 is shared with both courses; P2 and P3 only with course A.
    Students s1-s4 are in course A, s5-s6 in course B.
    """
    s = in_test_transaction
    w = SimpleNamespace()
    w.faculty_a = _user(s, "faculty", "FacultyA")
    w.faculty_b = _user(s, "faculty", "FacultyB")
    w.sponsor = _user(s, "sponsor", "Sponsor")
    w.students = [_user(s, "student", f"Student{n}") for n in range(1, 7)]
    w.emails = {
        sid: s.execute(text("SELECT email FROM public.users WHERE id = :id"), {"id": sid}).scalar_one()
        for sid in w.students
    }
    w.course_a = _insert(
        s,
        "INSERT INTO public.courses (name, code, term, faculty_id) "
        "VALUES ('Course A', 'CSA', 'Fall 2026', :f)",
        {"f": w.faculty_a},
    )
    w.course_b = _insert(
        s,
        "INSERT INTO public.courses (name, code, term, faculty_id) "
        "VALUES ('Course B', 'CSB', 'Fall 2026', :f)",
        {"f": w.faculty_b},
    )
    for i, student in enumerate(w.students):
        s.execute(
            text("INSERT INTO public.course_enrollments (course_id, student_id) VALUES (:c, :s)"),
            {"c": w.course_a if i < 4 else w.course_b, "s": student},
        )
    w.titles = {}
    w.projects = []
    for n in (1, 2, 3):
        title = f"Settings Test Project {n} {uuid.uuid4().hex[:6]}"
        pid = _insert(
            s,
            "INSERT INTO public.projects (sponsor_id, title, description, status) "
            "VALUES (:sp, :t, 'x', 'accepted')",
            {"sp": w.sponsor, "t": title},
        )
        w.projects.append(pid)
        w.titles[pid] = title
        s.execute(
            text(
                "INSERT INTO public.project_course_visibility (project_id, course_id, shared_by) "
                "VALUES (:p, :c, :f)"
            ),
            {"p": pid, "c": w.course_a, "f": w.faculty_a},
        )
    s.execute(
        text(
            "INSERT INTO public.project_course_visibility (project_id, course_id, shared_by) "
            "VALUES (:p, :c, :f)"
        ),
        {"p": w.projects[0], "c": w.course_b, "f": w.faculty_b},
    )
    return w


def _set_open(session, course_id: int, is_open: bool):
    session.execute(
        text("UPDATE public.courses SET preferences_open = :o WHERE id = :c"),
        {"o": is_open, "c": course_id},
    )


def _ranks(session, student: int, course: int) -> list[int]:
    return list(
        session.execute(
            text(
                "SELECT rank FROM public.student_preference "
                "WHERE student = :s AND course = :c ORDER BY rank"
            ),
            {"s": student, "c": course},
        ).scalars().all()
    )


# --- item 3: preference slots ---------------------------------------------------


@pytest.mark.parametrize("slots", [0, 11, -3, True, "3"])
def test_slots_must_be_1_to_10(world, slots):
    with pytest.raises(ValueError):
        preference_services.set_course_preference_slots(world.faculty_a, world.course_a, slots)


def test_slots_only_by_course_owner(world):
    with pytest.raises((PermissionError, ValueError)):
        preference_services.set_course_preference_slots(world.faculty_b, world.course_a, 2)


def test_slots_cannot_change_while_open(world, in_test_transaction):
    _set_open(in_test_transaction, world.course_a, True)
    with pytest.raises(ValueError, match="Close preferences"):
        preference_services.set_course_preference_slots(world.faculty_a, world.course_a, 2)


def test_course_slots_drive_student_form_and_saving(world, in_test_transaction):
    s1 = world.students[0]
    preference_services.set_course_preference_slots(world.faculty_a, world.course_a, 2)
    _set_open(in_test_transaction, world.course_a, True)

    form = next(
        f for f in preference_services.get_student_preference_forms(s1)
        if f["course_id"] == str(world.course_a)
    )
    assert form["slot_count"] == 2
    assert [slot["label"] for slot in form["slots"]] == ["1st choice", "2nd choice"]

    p1, p2, p3 = (str(p) for p in world.projects)
    with pytest.raises(ValueError, match="list of projects changed"):
        preference_services.save_student_preferences(s1, world.course_a, [p1, p2, p3])
    preference_services.save_student_preferences(s1, world.course_a, [p1, p2])
    assert _ranks(in_test_transaction, s1, world.course_a) == [1, 2]


def test_slots_above_shared_projects_are_capped(world, in_test_transaction):
    s1 = world.students[0]
    preference_services.set_course_preference_slots(world.faculty_a, world.course_a, 10)
    _set_open(in_test_transaction, world.course_a, True)

    form = next(
        f for f in preference_services.get_student_preference_forms(s1)
        if f["course_id"] == str(world.course_a)
    )
    assert form["slot_count"] == 3  # only 3 projects shared with course A
    preference_services.save_student_preferences(
        s1, world.course_a, [str(p) for p in world.projects]
    )

    status = preference_services.get_course_preference_status(world.faculty_a, world.course_a)
    assert status["preference_slots"] == 10
    assert status["shared_projects"] == 3
    assert len(status["rank_labels"]) == 10
    ranking = next(r for r in status["rankings"] if r["id"] == s1)
    assert ranking["choices"][:3] == [world.titles[p] for p in world.projects]
    assert ranking["choices"][3:] == [""] * 7


def test_lowering_slots_needs_confirmation(world, in_test_transaction):
    s1 = world.students[0]
    _set_open(in_test_transaction, world.course_a, True)
    preference_services.save_student_preferences(
        s1, world.course_a, [str(p) for p in world.projects]
    )
    _set_open(in_test_transaction, world.course_a, False)

    with pytest.raises(TooManyRankedError) as excinfo:
        preference_services.set_course_preference_slots(world.faculty_a, world.course_a, 2)
    assert excinfo.value.affected == 1
    assert _ranks(in_test_transaction, s1, world.course_a) == [1, 2, 3]  # unchanged

    removed = preference_services.set_course_preference_slots(
        world.faculty_a, world.course_a, 2, drop_extra=True
    )
    assert removed == 1
    assert _ranks(in_test_transaction, s1, world.course_a) == [1, 2]


def test_preferences_export_has_one_column_per_slot(world, in_test_transaction):
    s1 = world.students[0]
    _set_open(in_test_transaction, world.course_a, True)
    preference_services.save_student_preferences(
        s1, world.course_a, [str(p) for p in world.projects]
    )
    _set_open(in_test_transaction, world.course_a, False)
    preference_services.set_course_preference_slots(world.faculty_a, world.course_a, 4)

    lines = assignment_services.export_course_preferences_csv(
        world.faculty_a, world.course_a
    ).splitlines()
    assert lines[0] == "student,choice_1,choice_2,choice_3,choice_4"
    assert lines[1].endswith(",")  # 4th choice empty


# --- item 4: capacity -----------------------------------------------------------


def test_capacity_counts_students_from_every_course(world):
    p1 = world.projects[0]
    s1, s2, _, _, s5, _ = world.students
    capacity_services.set_project_capacity(world.faculty_a, p1, 2)

    assignment_services.update_manual_assignment(world.faculty_a, world.course_a, s1, p1)
    assignment_services.update_manual_assignment(world.faculty_b, world.course_b, s5, p1)
    with pytest.raises(ValueError, match="full"):
        assignment_services.update_manual_assignment(world.faculty_a, world.course_a, s2, p1)

    # Re-saving a student already on the full project is fine.
    assignment_services.update_manual_assignment(world.faculty_a, world.course_a, s1, p1)

    info = capacity_services.get_project_capacity(world.faculty_a, p1)
    assert (info["capacity"], info["taken"]) == (2, 2)
    assert {a["course_label"] for a in info["assignees"]} == {"CSA Fall 2026", "CSB Fall 2026"}


def test_import_skips_rows_past_capacity(world, in_test_transaction):
    p1, p2, _ = world.projects
    s1, s2, s3, _, s5, _ = world.students
    capacity_services.set_project_capacity(world.faculty_a, p1, 2)
    assignment_services.update_manual_assignment(world.faculty_b, world.course_b, s5, p1)

    content = "\n".join(
        [
            f"{world.emails[s1]} joins {world.titles[p1]}",
            f"{world.emails[s2]} joins {world.titles[p1]}",
            f"{world.emails[s3]} joins {world.titles[p2]}",
        ]
    )
    preview = assignment_services.preview_course_assignments(
        world.faculty_a, world.course_a, content
    )
    assert [row["student"] for row in preview["valid"]] == [s1, s3]
    assert [(row["line"], "full" in row["reason"]) for row in preview["skipped"]] == [(2, True)]

    result = assignment_services.save_course_assignments(
        world.faculty_a, world.course_a, content
    )
    assert result["saved"] == 2
    taken = in_test_transaction.execute(
        text("SELECT count(*) FROM public.project_assignment WHERE project = :p"), {"p": p1}
    ).scalar_one()
    assert taken == 2


def test_capacity_cannot_go_below_assigned(world):
    p2 = world.projects[1]
    s1, s2 = world.students[:2]
    assignment_services.update_manual_assignment(world.faculty_a, world.course_a, s1, p2)
    assignment_services.update_manual_assignment(world.faculty_a, world.course_a, s2, p2)

    with pytest.raises(ValueError, match="already assigned"):
        capacity_services.set_project_capacity(world.faculty_a, p2, 1)
    capacity_services.set_project_capacity(world.faculty_a, p2, 2)
    capacity_services.set_project_capacity(world.faculty_a, p2, None)
    assert capacity_services.get_project_capacity(world.faculty_a, p2)["capacity"] is None


def test_who_can_set_capacity(world):
    p1, p2, _ = world.projects
    # Faculty B's course only has P1.
    capacity_services.set_project_capacity(world.faculty_b, p1, 5)
    with pytest.raises(PermissionError):
        capacity_services.set_project_capacity(world.faculty_b, p2, 5)
    with pytest.raises(PermissionError):
        capacity_services.set_project_capacity(world.sponsor, p1, 5)
    assert capacity_services.get_project_capacity(world.faculty_b, p2)["can_edit"] is False
    with pytest.raises(ValueError):
        capacity_services.set_project_capacity(world.faculty_a, p1, 0)


def test_capacities_export_and_full_badge(world, in_test_transaction):
    p1, p2, p3 = world.projects
    s5 = world.students[4]
    capacity_services.set_project_capacity(world.faculty_a, p1, 1)
    capacity_services.set_project_capacity(world.faculty_a, p3, 3)
    assignment_services.update_manual_assignment(world.faculty_b, world.course_b, s5, p1)

    rows = dict(
        line.split(",")
        for line in assignment_services.export_course_capacities_csv(
            world.faculty_a, world.course_a
        ).splitlines()[1:]
    )
    assert rows[world.titles[p1]] == "0"  # its one seat went to course B
    assert rows[world.titles[p2]] == "4"  # no limit -> course A's enrollment
    assert rows[world.titles[p3]] == "3"

    _set_open(in_test_transaction, world.course_a, True)
    form = next(
        f for f in preference_services.get_student_preference_forms(world.students[0])
        if f["course_id"] == str(world.course_a)
    )
    labels = {o["id"]: o["label"] for o in form["options"]}
    assert labels[str(p1)] == f"{world.titles[p1]} (full)"
    assert labels[str(p2)] == world.titles[p2]
