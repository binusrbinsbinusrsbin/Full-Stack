import reflex as rx

import logging
from typing import TypedDict

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from UniFlow_.courses_services import (
    EnrolledStudent,
    _owned_course,
    parse_course_id,
)
from UniFlow_.user_services import _get_engine, _transaction, _validate_user_id

# How many projects each student ranks is set per course by its faculty
# (courses.preference_slots, db/migrations/sprint5.sql). Students never rank
# more projects than are shared with the course.
MIN_PREFERENCE_SLOTS = 1
MAX_PREFERENCE_SLOTS = 10
DEFAULT_PREFERENCE_SLOTS = 3


def rank_label(rank: int) -> str:
    """1 -> "1st choice", 2 -> "2nd choice", 11 -> "11th choice"."""
    if 10 <= rank % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(rank % 10, "th")
    return f"{rank}{suffix} choice"


# ---------------------------------------------------------------- faculty --


class StudentRanking(TypedDict):
    id: int
    full_name: str
    email: str
    choices: list[str]  # one entry per slot, "" when not ranked


class CoursePreferenceStatus(TypedDict):
    preferences_open: bool
    preference_slots: int  # the faculty setting
    shared_projects: int  # accepted projects shared with the course
    rank_labels: list[str]  # table headers, one per slot
    enrolled: int
    submitted: int
    missing: list[EnrolledStudent]
    rankings: list[StudentRanking]


def get_course_preference_status(
    faculty_id: int, course_id: str | int
) -> CoursePreferenceStatus:
    """Open/closed flag plus who has not submitted, for the faculty's own course."""
    _validate_user_id(faculty_id)
    course_id = parse_course_id(course_id)
    with _transaction() as session:
        _owned_course(session, faculty_id, course_id)
        course = session.execute(
            text(
                "SELECT preferences_open, preference_slots FROM public.courses "
                "WHERE id = :course_id"
            ),
            {"course_id": course_id},
        ).one()
        is_open = bool(course.preferences_open)
        slots = int(course.preference_slots)
        shared_projects = len(
            session.execute(text(_VISIBLE_IN_COURSE), {"course_id": course_id}).all()
        )
        rows = session.execute(
            text("""
                SELECT u.id, u.full_name, u.email,
                       EXISTS (
                           SELECT 1 FROM public.student_preference sp
                           WHERE sp.student = u.id AND sp.course = e.course_id
                       ) AS submitted
                FROM public.course_enrollments e
                JOIN public.users u ON u.id = e.student_id
                WHERE e.course_id = :course_id
                ORDER BY lower(u.full_name), lower(u.email), u.id
            """),
            {"course_id": course_id},
        ).all()
        ranked = session.execute(
            text("""
                SELECT u.id, u.full_name, u.email, sp.rank, p.title
                FROM public.student_preference sp
                JOIN public.users u ON u.id = sp.student
                JOIN public.projects p ON p.id = sp.project
                JOIN public.course_enrollments e
                  ON e.student_id = sp.student AND e.course_id = sp.course
                WHERE sp.course = :course_id
                ORDER BY lower(u.full_name), lower(u.email), u.id, sp.rank
            """),
            {"course_id": course_id},
        ).all()
    rankings: dict[int, StudentRanking] = {}
    for r in ranked:
        row = rankings.setdefault(
            int(r.id),
            StudentRanking(
                id=int(r.id),
                full_name=str(r.full_name),
                email=str(r.email),
                choices=[""] * slots,
            ),
        )
        if 1 <= int(r.rank) <= slots:
            row["choices"][int(r.rank) - 1] = str(r.title)
    missing = [
        EnrolledStudent(id=int(r.id), full_name=str(r.full_name), email=str(r.email))
        for r in rows
        if not r.submitted
    ]
    return CoursePreferenceStatus(
        preferences_open=bool(is_open),
        preference_slots=slots,
        shared_projects=shared_projects,
        rank_labels=[rank_label(rank) for rank in range(1, slots + 1)],
        enrolled=len(rows),
        submitted=len(rows) - len(missing),
        missing=missing,
        rankings=list(rankings.values()),
    )


def set_course_preferences_open(
    faculty_id: int, course_id: str | int, is_open: bool
) -> None:
    """Open or close preference submission for one of the faculty's courses."""
    _validate_user_id(faculty_id)
    course_id = parse_course_id(course_id)
    if not isinstance(is_open, bool):
        raise ValueError("Invalid preferences setting.")
    with _transaction() as session:
        _owned_course(session, faculty_id, course_id)
        session.execute(
            text(
                "UPDATE public.courses SET preferences_open = :is_open "
                "WHERE id = :course_id"
            ),
            {"is_open": is_open, "course_id": course_id},
        )


class TooManyRankedError(ValueError):
    """Lowering the slots would cut off choices students already made."""

    def __init__(self, affected: int, slots: int):
        self.affected = affected
        super().__init__(
            f"{affected} student(s) already ranked more than {slots} "
            f"project{'s' if slots != 1 else ''}. Confirm to remove their extra choices."
        )


def set_course_preference_slots(
    faculty_id: int,
    course_id: str | int,
    slots: int,
    *,
    drop_extra: bool = False,
) -> int:
    """Set how many projects students rank in one of the faculty's courses.

    Only while preferences are closed, so a student never sees the form change
    size mid-submission. If students already ranked more projects than the new
    number, raises TooManyRankedError unless drop_extra is True, in which case
    their extra (lowest) choices are deleted. Returns how many students lost
    choices.
    """
    _validate_user_id(faculty_id)
    course_id = parse_course_id(course_id)
    if (
        isinstance(slots, bool)
        or not isinstance(slots, int)
        or not MIN_PREFERENCE_SLOTS <= slots <= MAX_PREFERENCE_SLOTS
    ):
        raise ValueError(
            f"Choose between {MIN_PREFERENCE_SLOTS} and "
            f"{MAX_PREFERENCE_SLOTS} preferences."
        )
    with _transaction() as session:
        _owned_course(session, faculty_id, course_id)  # locks the course row
        is_open = session.execute(
            text("SELECT preferences_open FROM public.courses WHERE id = :course_id"),
            {"course_id": course_id},
        ).scalar_one()
        if is_open:
            raise ValueError(
                "Close preferences before changing how many projects students rank."
            )
        affected = int(
            session.execute(
                text(
                    "SELECT count(DISTINCT student) FROM public.student_preference "
                    "WHERE course = :course_id AND rank > :slots"
                ),
                {"course_id": course_id, "slots": slots},
            ).scalar_one()
        )
        if affected and not drop_extra:
            raise TooManyRankedError(affected, slots)
        if affected:
            session.execute(
                text(
                    "DELETE FROM public.student_preference "
                    "WHERE course = :course_id AND rank > :slots"
                ),
                {"course_id": course_id, "slots": slots},
            )
        session.execute(
            text(
                "UPDATE public.courses SET preference_slots = :slots "
                "WHERE id = :course_id"
            ),
            {"slots": slots, "course_id": course_id},
        )
        return affected


# ---------------------------------------------------------------- student --


class ProjectOption(TypedDict):
    id: str
    title: str
    label: str  # what the dropdown shows: the title, plus "(full)" when full


class PreferenceSlot(TypedDict):
    rank: int
    label: str
    selected: str  # project id as text, "" when empty
    selected_title: str


class CoursePreferenceForm(TypedDict):
    course_id: str
    course_label: str
    preferences_open: bool
    slot_count: int
    options: list[ProjectOption]
    slots: list[PreferenceSlot]
    submitted: bool



def _require_active_student(connection, student_id: int) -> None:
    student = connection.execute(
        text(
            "SELECT id FROM public.users WHERE id = :student_id "
            "AND role = 'student' AND status = 'active' "
            "AND must_change_password = FALSE"
        ),
        {"student_id": student_id},
    ).first()
    if student is None:
        raise PermissionError("Only active students can rank projects.")


# is_full: capacity counts students from every course (one team per project).
# Students may still rank a full project; capacity is enforced at assignment.
_VISIBLE_IN_COURSE = """
    SELECT p.id, p.title,
           (p.capacity IS NOT NULL AND (
               SELECT count(*) FROM public.project_assignment pa
               WHERE pa.project = p.id
           ) >= p.capacity) AS is_full
    FROM public.projects p
    WHERE p.status = 'accepted'
      AND EXISTS (
          SELECT 1 FROM public.project_course_visibility v
          WHERE v.project_id = p.id AND v.course_id = :course_id
      )
    ORDER BY lower(p.title), p.id
"""


def get_student_preference_forms(student_id: int) -> list[CoursePreferenceForm]:
    """One ranking form per course the student is enrolled in."""
    _validate_user_id(student_id)
    try:
        with _get_engine().connect() as connection:
            _require_active_student(connection, student_id)
            courses = connection.execute(
                text("""
                    SELECT c.id, c.code, c.name, c.term, c.preferences_open,
                           c.preference_slots
                    FROM public.course_enrollments e
                    JOIN public.courses c ON c.id = e.course_id
                    WHERE e.student_id = :student_id
                    ORDER BY c.term DESC, c.code, c.id
                """),
                {"student_id": student_id},
            ).all()
            forms: list[CoursePreferenceForm] = []
            for course in courses:
                projects = connection.execute(
                    text(_VISIBLE_IN_COURSE), {"course_id": int(course.id)}
                ).all()
                saved = {
                    int(r.rank): str(r.project)
                    for r in connection.execute(
                        text(
                            "SELECT rank, project FROM public.student_preference "
                            "WHERE student = :student_id AND course = :course_id"
                        ),
                        {"student_id": student_id, "course_id": int(course.id)},
                    ).all()
                }
                titles = {str(p.id): str(p.title) for p in projects}
                slot_count = min(int(course.preference_slots), len(projects))
                forms.append(
                    CoursePreferenceForm(
                        course_id=str(course.id),
                        course_label=f"{course.code} · {course.name} ({course.term})",
                        preferences_open=bool(course.preferences_open),
                        slot_count=slot_count,
                        options=[
                            ProjectOption(
                                id=str(p.id),
                                title=str(p.title),
                                label=f"{p.title} (full)" if p.is_full else str(p.title),
                            )
                            for p in projects
                        ],
                        slots=[
                            PreferenceSlot(
                                rank=rank,
                                label=rank_label(rank),
                                selected=saved.get(rank, ""),
                                selected_title=titles.get(saved.get(rank, ""), ""),
                            )
                            for rank in range(1, slot_count + 1)
                        ],
                        submitted=bool(saved),
                    )
                )
        return forms
    except Exception as e:
        logging.exception(f"Error: {e}")
        raise


def _parse_project_id(value: str) -> int:
    value = str(value).strip()
    if not value.isdigit() or len(value) > 19:
        raise ValueError("Choose a project for every rank.")
    return int(value)


def save_student_preferences(
    student_id: int, course_id: str | int, choices: list[str]
) -> None:
    """Replace this student's ranking for one course.

    Rules: preferences must be open, the student must be enrolled, every rank
    must be filled, no project twice, and every project must be visible to
    the course.
    """
    _validate_user_id(student_id)
    course_id = parse_course_id(course_id)
    project_ids = [_parse_project_id(c) for c in choices]
    if len(set(project_ids)) != len(project_ids):
        raise ValueError("Each project can only be ranked once.")
    try:
        with _transaction() as session:
            _require_active_student(session, student_id)
            course = session.execute(
                text(
                    "SELECT c.preferences_open, c.preference_slots FROM public.courses c "
                    "JOIN public.course_enrollments e ON e.course_id = c.id "
                    "AND e.student_id = :student_id "
                    "WHERE c.id = :course_id FOR SHARE OF c"
                ),
                {"student_id": student_id, "course_id": course_id},
            ).first()
            if course is None:
                raise PermissionError("You are not enrolled in this course.")
            if not course.preferences_open:
                raise ValueError("Preferences are closed for this course.")
            visible = {
                int(r.id)
                for r in session.execute(
                    text(_VISIBLE_IN_COURSE), {"course_id": course_id}
                ).all()
            }
            expected = min(int(course.preference_slots), len(visible))
            if expected == 0:
                raise ValueError("No projects have been shared with this course yet.")
            if len(project_ids) != expected:
                # The form sends one choice per slot it showed, so a mismatch
                # means projects were shared/unshared (or the setting changed)
                # while the form was open.
                raise ValueError(
                    "The list of projects changed. Reload the page and "
                    "choose a project for every rank."
                )
            if not set(project_ids) <= visible:
                raise ValueError("One of the chosen projects is not available.")
            session.execute(
                text(
                    "DELETE FROM public.student_preference "
                    "WHERE student = :student_id AND course = :course_id"
                ),
                {"student_id": student_id, "course_id": course_id},
            )
            for rank, project_id in enumerate(project_ids, start=1):
                session.execute(
                    text(
                        "INSERT INTO public.student_preference "
                        "(student, project, course, rank) "
                        "VALUES (:student_id, :project_id, :course_id, :rank)"
                    ),
                    {
                        "student_id": student_id,
                        "project_id": project_id,
                        "course_id": course_id,
                        "rank": rank,
                    },
                )
    except IntegrityError as e:
        # Constraints are per course (#115), so this only happens on a
        # duplicate or concurrent submit.
        logging.exception(f"Error: {e}")
        raise ValueError(
            "Your preferences could not be saved. Please try again."
        ) from e
