import reflex as rx

import csv
import io
import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import TypedDict

from sqlalchemy import text
from sqlalchemy.orm import Session

from UniFlow_.notification_services import notify, quote_title
from UniFlow_.courses_services import _owned_course, parse_course_id
from UniFlow_.user_services import _transaction, _validate_user_id


class AssignmentCourseContext(TypedDict):
    name: str
    code: str
    term: str


def _require_course_access(
    session: Session, actor_id: int, course_id: int
) -> AssignmentCourseContext:
    _validate_user_id(actor_id)
    course_id = parse_course_id(course_id)
    account = session.execute(
        text(
            "SELECT role, status, must_change_password FROM public.users "
            "WHERE id = :actor_id FOR SHARE"
        ),
        {"actor_id": actor_id},
    ).first()
    if (
        account is None
        or account.status != "active"
        or account.must_change_password
        or account.role not in {"faculty", "system_admin"}
    ):
        raise PermissionError("Course assignment access denied.")
    if account.role == "faculty":
        try:
            course = _owned_course(session, actor_id, course_id)
        except ValueError as exc:
            raise PermissionError("Course assignment access denied.") from exc
    else:
        course = session.execute(
            text(
                "SELECT name, code, term FROM public.courses "
                "WHERE id = :course_id FOR UPDATE"
            ),
            {"course_id": course_id},
        ).first()
        if course is None:
            raise PermissionError("Course assignment access denied.")
    return AssignmentCourseContext(
        name=str(course.name), code=str(course.code), term=str(course.term)
    )


def get_assignment_course_context(
    actor_id: int, course_id: int
) -> AssignmentCourseContext:
    """Return fresh course labels only after checking live account and course access."""
    _validate_user_id(actor_id)
    course_id = parse_course_id(course_id)
    with _transaction() as session:
        return _require_course_access(session, actor_id, course_id)


def export_course_preferences_csv(faculty_id: int, course_id: int) -> str:
    """Export currently enrolled submitters for an owning faculty member or admin.

    One choice_N column per preference slot the course uses (the faculty
    setting in courses.preference_slots), so the assignment script reads
    however many choices students made.
    """
    _validate_user_id(faculty_id)
    course_id = parse_course_id(course_id)
    with _transaction() as session:
        _require_course_access(session, faculty_id, course_id)
        slots = int(
            session.execute(
                text("SELECT preference_slots FROM public.courses WHERE id = :course_id"),
                {"course_id": course_id},
            ).scalar_one()
        )
        rows = session.execute(
            text(
                "SELECT u.email AS student, sp.rank, p.title "
                "FROM public.course_enrollments e "
                "JOIN public.users u ON u.id = e.student_id "
                "JOIN public.student_preference sp "
                "ON sp.student = e.student_id AND sp.course = e.course_id "
                "LEFT JOIN public.projects p ON p.id = sp.project "
                "WHERE e.course_id = :course_id "
                "ORDER BY u.email, sp.rank"
            ),
            {"course_id": course_id},
        ).all()
    choices_by_student: dict[str, list[str]] = {}
    for row in rows:
        choices = choices_by_student.setdefault(str(row.student), [""] * slots)
        if 1 <= int(row.rank) <= slots:
            choices[int(row.rank) - 1] = str(row.title or "")
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["student", *[f"choice_{n}" for n in range(1, slots + 1)]])
    for student, choices in choices_by_student.items():
        writer.writerow([student, *choices])
    return output.getvalue()


def export_course_capacities_csv(faculty_id: int, course_id: int) -> str:
    """Seats each project has left for THIS course, for the assignment script.

    Columns: project, capacity. Capacity here is the project's capacity minus
    students already assigned to it from other courses (never below 0). A
    project with no limit gets the course's enrollment, which can never be
    exceeded. Same access rule as the preferences export.
    """
    _validate_user_id(faculty_id)
    course_id = parse_course_id(course_id)
    with _transaction() as session:
        _require_course_access(session, faculty_id, course_id)
        enrolled = int(
            session.execute(
                text(
                    "SELECT count(*) FROM public.course_enrollments "
                    "WHERE course_id = :course_id"
                ),
                {"course_id": course_id},
            ).scalar_one()
        )
        rows = session.execute(
            text(
                "SELECT p.title, p.capacity, "
                "(SELECT count(*) FROM public.project_assignment pa "
                " WHERE pa.project = p.id AND pa.course <> :course_id) AS taken "
                "FROM public.projects p "
                "JOIN public.project_course_visibility v ON v.project_id = p.id "
                "WHERE v.course_id = :course_id AND p.status = 'accepted' "
                "ORDER BY lower(p.title), p.id"
            ),
            {"course_id": course_id},
        ).all()
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["project", "capacity"])
    for row in rows:
        if row.capacity is None:
            seats = enrolled
        else:
            seats = max(int(row.capacity) - int(row.taken), 0)
        writer.writerow([str(row.title), seats])
    return output.getvalue()

ASSIGNMENT_MAX_BYTES = 1_048_576


class AssignmentTextLine(TypedDict):
    line: int
    text: str
    email: str
    title: str
    reason: str


class SkippedAssignmentLine(TypedDict):
    line: int
    text: str
    reason: str


class ValidAssignment(TypedDict):
    student: int
    project: int


class AssignmentPreview(TypedDict):
    valid: list[ValidAssignment]
    skipped: list[SkippedAssignmentLine]


class AssignmentImportResult(TypedDict):
    saved: int
    skipped: list[SkippedAssignmentLine]
    confirmation_required: bool
    existing_count: int
    snapshot: str
    message: str


def decode_assignment_file(filename: str, data: bytes) -> str:
    """Validate one bounded UTF-8 text file without database access."""
    if not isinstance(filename, str) or Path(filename).suffix.lower() != ".txt":
        raise ValueError("Choose one UTF-8 .txt file.")
    if not isinstance(data, bytes):
        raise ValueError("The file must contain UTF-8 bytes.")
    if len(data) > ASSIGNMENT_MAX_BYTES:
        raise ValueError("The file exceeds 1 MB. Nothing was changed.")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError(
            "The file must use UTF-8 encoding. Nothing was changed."
        ) from exc


def parse_assignment_text(content: str) -> list[AssignmentTextLine]:
    """Pure parser; retain source text and split on the LAST literal delimiter."""
    if not isinstance(content, str):
        raise ValueError("Assignments must be UTF-8 text.")
    try:
        size = len(content.encode("utf-8"))
    except UnicodeEncodeError as exc:
        raise ValueError("Assignments must be UTF-8 text.") from exc
    if size > ASSIGNMENT_MAX_BYTES:
        raise ValueError("The file exceeds 1 MB. Nothing was changed.")
    parsed: list[AssignmentTextLine] = []
    for number, original in enumerate(
        content.removeprefix("\ufeff").splitlines(), 1
    ):
        if not original.strip():
            continue
        parts = original.rsplit(" joins ", 1)
        email = parts[0].strip().lower() if len(parts) == 2 else ""
        title = parts[1].strip() if len(parts) == 2 else ""
        reason = ""
        if len(parts) != 2 or "\x00" in original:
            reason = "Line format not recognized"
        parsed.append(
            AssignmentTextLine(
                line=number,
                text=original,
                email=email,
                title=title,
                reason=reason,
            )
        )
    return parsed


def _visible_assignment_projects(session: Session, course_id: int):
    return session.execute(
        text(
            "SELECT p.id, p.title FROM public.projects p "
            "JOIN public.project_course_visibility v ON v.project_id = p.id "
            "WHERE v.course_id = :course_id AND p.status = 'accepted' FOR SHARE OF p, v"
        ),
        {"course_id": course_id},
    ).all()


# ------------------------------------------------ project capacity (item 4) --
# projects.capacity is the most students a project takes, counted across ALL
# courses: a project shared with two courses is one team on one workspace board
# (workspace access checks pa.project without a course). NULL means no limit.


def lock_course_projects(session: Session, course_id: int) -> None:
    """Lock this course's assignable projects before counting seats, so two
    faculty can't fill a project's last seat at the same time. Id order keeps
    concurrent lockers from deadlocking."""
    session.execute(
        text(
            "SELECT p.id FROM public.projects p "
            "JOIN public.project_course_visibility v ON v.project_id = p.id "
            "WHERE v.course_id = :course_id AND p.status = 'accepted' "
            "ORDER BY p.id FOR UPDATE OF p"
        ),
        {"course_id": course_id},
    ).all()


def _seats_used_elsewhere(
    session: Session, course_id: int, project_ids: list[int]
) -> dict[int, tuple[int | None, int]]:
    """{project_id: (capacity, seats taken by students in OTHER courses)}."""
    if not project_ids:
        return {}
    rows = session.execute(
        text(
            "SELECT p.id, p.capacity, "
            "(SELECT count(*) FROM public.project_assignment pa "
            " WHERE pa.project = p.id AND pa.course <> :course_id) AS taken "
            "FROM public.projects p WHERE p.id = ANY(:project_ids)"
        ),
        {"course_id": course_id, "project_ids": sorted(set(project_ids))},
    ).all()
    return {
        int(r.id): (int(r.capacity) if r.capacity is not None else None, int(r.taken))
        for r in rows
    }


def _apply_capacity(
    session: Session,
    course_id: int,
    accepted: list[tuple[AssignmentTextLine, ValidAssignment]],
    skipped: list[SkippedAssignmentLine],
) -> list[ValidAssignment]:
    """Keep rows in file order until each project is full; skip the rest.

    An import replaces this course's assignments, so a project's seats are
    the other courses' assignments plus this file's rows for it.
    """
    seats = _seats_used_elsewhere(
        session, course_id, [row["project"] for _, row in accepted]
    )
    used = {project: taken for project, (_, taken) in seats.items()}
    valid: list[ValidAssignment] = []
    for entry, row in accepted:
        capacity = seats.get(row["project"], (None, 0))[0]
        if capacity is not None and used.get(row["project"], 0) >= capacity:
            skipped.append(
                SkippedAssignmentLine(
                    line=entry["line"],
                    text=entry["text"],
                    reason=f"Project is full (capacity {capacity}, all courses)",
                )
            )
            continue
        used[row["project"]] = used.get(row["project"], 0) + 1
        valid.append(row)
    skipped.sort(key=lambda row: row["line"])
    return valid


def _validate_assignment_text(
    session: Session, course_id: int, content: str
) -> AssignmentPreview:
    entries = parse_assignment_text(content)
    emails = sorted(
        {
            entry["email"]
            for entry in entries
            if entry["email"] and "\x00" not in entry["email"]
        }
    )
    accounts: dict[str, list[tuple[int, str]]] = {}
    if emails:
        users = session.execute(
            text(
                "SELECT id, lower(btrim(email)) AS email, role FROM public.users "
                "WHERE lower(btrim(email)) = ANY(:emails) FOR SHARE"
            ),
            {"emails": emails},
        ).all()
        for user in users:
            accounts.setdefault(str(user.email), []).append(
                (int(user.id), str(user.role))
            )
    enrolled = {
        int(row.student_id)
        for row in session.execute(
            text(
                "SELECT student_id FROM public.course_enrollments "
                "WHERE course_id = :course_id FOR SHARE"
            ),
            {"course_id": course_id},
        ).all()
    }
    projects: dict[str, set[int]] = {}
    for project in _visible_assignment_projects(session, course_id):
        projects.setdefault(str(project.title), set()).add(int(project.id))
    seen: set[int] = set()
    accepted: list[tuple[AssignmentTextLine, ValidAssignment]] = []
    skipped: list[SkippedAssignmentLine] = []
    for entry in entries:
        matches = accounts.get(entry["email"], [])
        student_id = matches[0][0] if len(matches) == 1 else 0
        repeated = student_id in seen if student_id else False
        if student_id:
            seen.add(student_id)
        reason = (
            "Student appears more than once in the file"
            if repeated
            else entry["reason"]
        )
        if not reason:
            if not student_id:
                reason = "Unknown student"
            elif student_id not in enrolled:
                reason = "Student not enrolled in this course"
            else:
                project_ids = projects.get(entry["title"], set())
                if not project_ids:
                    reason = "Project not visible to this course"
                elif len(project_ids) > 1:
                    reason = "Project title is ambiguous"
                else:
                    accepted.append(
                        (
                            entry,
                            ValidAssignment(
                                student=student_id, project=next(iter(project_ids))
                            ),
                        )
                    )
        if reason:
            skipped.append(
                SkippedAssignmentLine(
                    line=entry["line"], text=entry["text"], reason=reason
                )
            )
    valid = _apply_capacity(session, course_id, accepted, skipped)
    return AssignmentPreview(valid=valid, skipped=skipped)


def preview_course_assignments(
    actor_id: int, course_id: int, content: str
) -> AssignmentPreview:
    """Authorized, read-only validation: SELECTs and locks only, never assignments writes."""
    course_id = parse_course_id(course_id)
    with _transaction() as session:
        _require_course_access(session, actor_id, course_id)
        return _validate_assignment_text(session, course_id, content)


def _assignment_snapshot(session: Session, course_id: int) -> tuple[int, str]:
    rows = session.execute(
        text(
            "SELECT student, project, assigned_by, assigned_at FROM public.project_assignment "
            "WHERE course = :course_id ORDER BY student, project FOR UPDATE"
        ),
        {"course_id": course_id},
    ).all()
    serialized = [
        [
            row.student,
            row.project,
            row.assigned_by,
            row.assigned_at.isoformat()
            if row.assigned_at is not None
            else None,
        ]
        for row in rows
    ]
    digest = hashlib.sha256(
        json.dumps(serialized, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return len(rows), digest


def save_course_assignments(
    actor_id: int,
    course_id: int,
    content: str,
    *,
    replace: bool = False,
    expected_snapshot: str = "",
    context_is_current: Callable[[], bool] | None = None,
) -> AssignmentImportResult:
    """Revalidate original text and atomically save; stale confirmations never overwrite."""
    course_id = parse_course_id(course_id)
    with _transaction() as session:
        _require_course_access(session, actor_id, course_id)
        lock_course_projects(session, course_id)
        preview = _validate_assignment_text(session, course_id, content)
        count, snapshot = _assignment_snapshot(session, course_id)
        if context_is_current is not None and not context_is_current():
            raise PermissionError(
                "Assignment import context changed. Nothing was changed."
            )
        result = AssignmentImportResult(
            saved=0,
            skipped=preview["skipped"],
            confirmation_required=False,
            existing_count=count,
            snapshot=snapshot,
            message="No valid rows to import",
        )
        if not preview["valid"]:
            return result
        # Even a now-empty course must be reconfirmed if its approved snapshot changed.
        stale = replace and (
            not expected_snapshot or expected_snapshot != snapshot
        )
        if stale or (count and not replace):
            result["confirmation_required"] = True
            result["message"] = (
                "Assignments changed. Review the updated confirmation."
                if stale
                else ""
            )
            return result
        _require_course_access(session, actor_id, course_id)
        if context_is_current is not None and not context_is_current():
            raise PermissionError(
                "Assignment import context changed. Nothing was changed."
            )
        previous = _current_assignments(session, course_id)
        if replace:
            session.execute(
                text(
                    "DELETE FROM public.project_assignment WHERE course = :course_id"
                ),
                {"course_id": course_id},
            )
        session.execute(
            text(
                "INSERT INTO public.project_assignment (student, project, course, assigned_by) "
                "VALUES (:student, :project, :course_id, :actor_id)"
            ),
            [
                {
                    "student": row["student"],
                    "project": row["project"],
                    "course_id": course_id,
                    "actor_id": actor_id,
                }
                for row in preview["valid"]
            ],
        )
        if context_is_current is not None and not context_is_current():
            raise PermissionError(
                "Assignment import context changed. Nothing was changed."
            )
        _notify_assigned(
            session,
            [
                (int(row["student"]), int(row["project"]))
                for row in preview["valid"]
                if previous.get(int(row["student"])) != int(row["project"])
            ],
        )
        result["saved"] = len(preview["valid"])
        result["message"] = (
            f"Saved {result['saved']} assignments. Skipped {len(result['skipped'])} rows."
        )
        return result


def _current_assignments(session: Session, course_id: int) -> dict[int, int]:
    """student id -> project id for everyone assigned in this course."""
    rows = session.execute(
        text(
            "SELECT student, project FROM public.project_assignment "
            "WHERE course = :course_id"
        ),
        {"course_id": course_id},
    ).all()
    return {int(row.student): int(row.project) for row in rows}


def _notify_assigned(session: Session, pairs: list[tuple[int, int]]) -> None:
    """Tell each student which project they were (re)assigned to.

    Only call it for students whose project actually changed, so re-saving the
    same assignments doesn't send duplicates.
    """
    if not pairs:
        return
    titles = {
        int(row.id): row.title
        for row in session.execute(
            text("SELECT id, title FROM public.projects WHERE id = ANY(:ids)"),
            {"ids": sorted({project for _, project in pairs})},
        )
    }
    by_project: dict[int, list[int]] = {}
    for student, project in pairs:
        by_project.setdefault(project, []).append(student)
    for project, students in by_project.items():
        notify(
            session,
            students,
            "project_assigned",
            f"You were assigned to the project {quote_title(titles.get(project, 'a project'))}",
            "/student/my-project",
        )


# T12 (#101): Manual assignment edits for faculty


def update_manual_assignment(
    actor_id: int,
    course_id: int,
    student_id: int,
    project_id: int | None,
) -> str:
    """Assign, move, or unassign one student in a course."""

    course_id = parse_course_id(course_id)
    _validate_user_id(student_id)

    with _transaction() as session:
        _require_course_access(session, actor_id, course_id)

        student = session.execute(
            text(
                "SELECT u.id, u.email FROM public.users u "
                "JOIN public.course_enrollments e "
                "ON e.student_id = u.id "
                "WHERE u.id = :student_id "
                "AND e.course_id = :course_id "
                "AND u.role = 'student' FOR SHARE OF u, e"
            ),
            {
                "student_id": student_id,
                "course_id": course_id,
            },
        ).first()

        if student is None:
            raise ValueError("Student not enrolled in this course")

        if project_id is None:
            session.execute(
                text(
                    "DELETE FROM public.project_assignment "
                    "WHERE student = :student_id "
                    "AND course = :course_id"
                ),
                {
                    "student_id": student_id,
                    "course_id": course_id,
                },
            )

            return "Student unassigned successfully."

        project = session.execute(
            text(
                "SELECT id, title, capacity FROM public.projects "
                "WHERE id = :project_id FOR UPDATE"
            ),
            {"project_id": project_id},
        ).first()

        if project is None:
            raise ValueError("Project not found")

        # Apply the same project eligibility rules as assignment import.
        visible_projects = _visible_assignment_projects(session, course_id)

        if project_id not in {int(row.id) for row in visible_projects}:
            raise ValueError("Project not visible to this course")

        # Item 4: capacity counts students from every course. This student's
        # own row in this course doesn't count, so re-saving the same project
        # works even when it's full.
        capacity = getattr(project, "capacity", None)
        if capacity is not None:
            taken = session.execute(
                text(
                    "SELECT count(*) FROM public.project_assignment "
                    "WHERE project = :project_id "
                    "AND NOT (student = :student_id AND course = :course_id)"
                ),
                {
                    "project_id": project_id,
                    "student_id": student_id,
                    "course_id": course_id,
                },
            ).scalar_one()
            if int(taken) >= int(capacity):
                raise ValueError(
                    f"{project.title} is full ({int(taken)}/{int(capacity)} "
                    "students across all courses)."
                )

        previous_project = _current_assignments(session, course_id).get(
            int(student_id)
        )

        session.execute(
            text(
                "INSERT INTO public.project_assignment "
                "(student, project, course, assigned_by) "
                "VALUES (:student_id, :project_id, "
                ":course_id, :actor_id) "
                "ON CONFLICT (student, course) DO UPDATE SET "
                "project = EXCLUDED.project, "
                "assigned_by = EXCLUDED.assigned_by, "
                "assigned_at = now()"
            ),
            {
                "student_id": student_id,
                "project_id": project_id,
                "course_id": course_id,
                "actor_id": actor_id,
            },
        )

        if previous_project != int(project_id):
            _notify_assigned(session, [(int(student_id), int(project_id))])

        return "Student assignment updated successfully."


def _seat_label(project) -> str:
    """"Dock Scheduler (3/4)" when the project has a capacity."""
    capacity = getattr(project, "capacity", None)
    if capacity is None:
        return str(project.title)
    taken = int(getattr(project, "taken", 0) or 0)
    return f"{project.title} ({taken}/{int(capacity)})"


class ManualProjectOption(TypedDict):
    id: str
    title: str


def list_manual_assignment_projects(
    actor_id: int,
    course_id: int,
) -> list[ManualProjectOption]:
    """Return accepted projects visible to this course."""

    course_id = parse_course_id(course_id)

    with _transaction() as session:
        _require_course_access(session, actor_id, course_id)

        projects = session.execute(
            text(
                "SELECT DISTINCT p.id, p.title, p.capacity, "
                "(SELECT count(*) FROM public.project_assignment pa "
                " WHERE pa.project = p.id) AS taken "
                "FROM public.projects p "
                "JOIN public.project_course_visibility v "
                "ON v.project_id = p.id "
                "WHERE v.course_id = :course_id "
                "AND p.status = 'accepted' "
                "ORDER BY p.title, p.id"
            ),
            {"course_id": course_id},
        ).all()

        return [
            ManualProjectOption(
                id=str(project.id),
                title=_seat_label(project),
            )
            for project in projects
        ]
