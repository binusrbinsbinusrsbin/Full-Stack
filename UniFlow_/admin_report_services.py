"""Administrative dashboard: read-only reports for the system admin.

Answers the five questions in the UniFlow spec, from data the app already has:

  behind      projects with a milestone past its due date that still has
              unfinished tickets
  overdue     students assigned an unfinished ticket whose milestone is past due
              ("required work" = workspace tickets; there is no deliverable
              submission yet)
  faculty     faculty ranked by how many teams (projects with students assigned
              through their courses) they supervise
  top_three   per course: assigned students who got one of their top three
              ranked projects
  unstaffed   accepted, shared projects with no students, or with open seats
              under their capacity

Everything is read-only and admin-only: the actor's role is re-checked in the
database on every call, never taken from the browser. "Today" is the database's
CURRENT_DATE. No schema changes are needed.
"""

import csv
import io
from datetime import date
from typing import TypedDict

from sqlalchemy import text

from UniFlow_.user_services import _get_engine, _validate_user_id


REPORT_KINDS = ("behind", "overdue", "faculty", "top_three", "unstaffed")


class BehindProject(TypedDict):
    project_id: str
    title: str
    courses: str
    overdue_milestones: str
    open_tickets: str
    oldest_due: str
    href: str


class OverdueTicket(TypedDict):
    student: str
    email: str
    project: str
    ticket: str
    status: str
    milestone: str
    due_date: str
    days_overdue: str


class FacultyLoad(TypedDict):
    faculty: str
    email: str
    courses: str
    teams: str
    students: str


class CourseTopThree(TypedDict):
    course: str
    faculty: str
    assigned: str
    top_three: str
    first_choice: str
    no_rankings: str
    rate: str


class StaffingGap(TypedDict):
    project_id: str
    title: str
    courses: str
    seats: str
    status: str


class ReportSummary(TypedDict):
    behind_projects: int
    overdue_students: int
    overdue_tickets: int
    top_three: int
    assigned: int
    top_three_rate: str
    unstaffed_projects: int
    open_seat_projects: int


class AdminReports(TypedDict):
    summary: ReportSummary
    behind: list[BehindProject]
    overdue: list[OverdueTicket]
    faculty: list[FacultyLoad]
    top_three: list[CourseTopThree]
    unstaffed: list[StaffingGap]


SQL_ADMIN = """
    SELECT 1 FROM public.users
    WHERE id = :actor_id AND role = 'system_admin'
      AND status = 'active' AND must_change_password = FALSE
"""

# A milestone counts as overdue when its due date has passed and at least one
# of its tickets is not Done. Same ticket-milestone join as workspace_services.
SQL_BEHIND = """
    WITH overdue AS (
        SELECT m.project, m.id, m.due_date,
               count(*) FILTER (WHERE t.status <> 'Done') AS open_tickets
        FROM public.milestone AS m
        JOIN public.ticket AS t ON t.milestone = m.id AND t.project = m.project
        WHERE m.due_date < CURRENT_DATE
        GROUP BY m.project, m.id, m.due_date
        HAVING count(*) FILTER (WHERE t.status <> 'Done') > 0
    )
    SELECT p.id, p.title,
           (SELECT string_agg(DISTINCT c.code || ' · ' || c.term, ', ')
            FROM public.project_assignment AS pa
            JOIN public.courses AS c ON c.id = pa.course
            WHERE pa.project = p.id) AS courses,
           count(*) AS overdue_milestones,
           sum(o.open_tickets) AS open_tickets,
           min(o.due_date) AS oldest_due
    FROM overdue AS o
    JOIN public.projects AS p ON p.id = o.project
    GROUP BY p.id, p.title
    ORDER BY min(o.due_date), lower(p.title), p.id
"""

# Only tickets assigned to a student who is still on that project's team.
SQL_OVERDUE = """
    SELECT u.id AS student_id, u.full_name, u.email,
           p.title AS project, t.title AS ticket, t.status,
           m.title AS milestone, m.due_date,
           CURRENT_DATE - m.due_date AS days_overdue
    FROM public.ticket AS t
    JOIN public.milestone AS m ON m.id = t.milestone AND m.project = t.project
    JOIN public.users AS u ON u.id = t.assignee AND u.role = 'student'
    JOIN public.projects AS p ON p.id = t.project
    WHERE t.status <> 'Done'
      AND m.due_date < CURRENT_DATE
      AND EXISTS (
          SELECT 1 FROM public.project_assignment AS pa
          WHERE pa.student = u.id AND pa.project = t.project
      )
    ORDER BY days_overdue DESC, lower(u.full_name), u.id, t.id
"""

# A team is a project with students assigned through one of the faculty
# member's courses (the same rule that lets faculty into a workspace).
SQL_FACULTY = """
    SELECT u.id, u.full_name, u.email,
           count(DISTINCT c.id) AS courses,
           count(DISTINCT pa.project) AS teams,
           count(DISTINCT pa.student) AS students
    FROM public.users AS u
    LEFT JOIN public.courses AS c ON c.faculty_id = u.id
    LEFT JOIN public.project_assignment AS pa ON pa.course = c.id
    WHERE u.role = 'faculty' AND u.status = 'active'
    GROUP BY u.id, u.full_name, u.email
    ORDER BY teams DESC, students DESC, lower(u.full_name), u.id
"""

# One row per course with assigned students. got_rank is the rank the student
# gave the project they were assigned (NULL if they didn't rank it).
SQL_TOP_THREE = """
    WITH a AS (
        SELECT pa.course,
               (SELECT sp.rank FROM public.student_preference AS sp
                WHERE sp.student = pa.student AND sp.course = pa.course
                  AND sp.project = pa.project) AS got_rank,
               EXISTS (SELECT 1 FROM public.student_preference AS sp
                       WHERE sp.student = pa.student
                         AND sp.course = pa.course) AS ranked
        FROM public.project_assignment AS pa
    )
    SELECT c.id, c.code, c.term, f.full_name AS faculty,
           count(*) AS assigned,
           count(*) FILTER (WHERE a.got_rank <= 3) AS top_three,
           count(*) FILTER (WHERE a.got_rank = 1) AS first_choice,
           count(*) FILTER (WHERE NOT a.ranked) AS no_rankings
    FROM a
    JOIN public.courses AS c ON c.id = a.course
    JOIN public.users AS f ON f.id = c.faculty_id
    GROUP BY c.id, c.code, c.term, f.full_name
    ORDER BY c.term, c.code, c.id
"""

# Accepted projects shared with at least one course that have no students, or
# fewer students than their capacity. Seats are counted across all courses,
# like the capacity setting itself.
SQL_UNSTAFFED = """
    SELECT * FROM (
        SELECT p.id, p.title, p.capacity,
               (SELECT string_agg(c.code || ' · ' || c.term, ', '
                                  ORDER BY c.term, c.code)
                FROM public.project_course_visibility AS v
                JOIN public.courses AS c ON c.id = v.course_id
                WHERE v.project_id = p.id) AS courses,
               (SELECT count(*) FROM public.project_assignment AS pa
                WHERE pa.project = p.id) AS taken
        FROM public.projects AS p
        WHERE p.status = 'accepted'
          AND EXISTS (SELECT 1 FROM public.project_course_visibility AS v
                      WHERE v.project_id = p.id)
    ) AS staffing
    WHERE taken = 0 OR (capacity IS NOT NULL AND taken < capacity)
    ORDER BY (taken = 0) DESC, lower(title), id
"""


def _require_admin(connection, actor_id: int) -> None:
    _validate_user_id(actor_id)
    allowed = connection.execute(
        text(SQL_ADMIN), {"actor_id": actor_id}
    ).scalar_one_or_none()
    if allowed is None:
        raise PermissionError("Only the system admin can view reports.")


def _rows(connection, sql: str) -> list:
    return list(connection.execute(text(sql)).mappings().all())


def _day(value) -> str:
    return value.isoformat() if isinstance(value, date) else str(value or "")


def _percent(part: int, whole: int) -> str:
    return f"{round(100 * part / whole)}%" if whole else "–"


def _behind(rows) -> list[BehindProject]:
    return [
        BehindProject(
            project_id=str(r["id"]),
            title=str(r["title"]),
            courses=str(r["courses"] or ""),
            overdue_milestones=str(int(r["overdue_milestones"])),
            open_tickets=str(int(r["open_tickets"])),
            oldest_due=_day(r["oldest_due"]),
            href=f"/project/{r['id']}/workspace",
        )
        for r in rows
    ]


def _overdue(rows) -> list[OverdueTicket]:
    return [
        OverdueTicket(
            student=str(r["full_name"]),
            email=str(r["email"]),
            project=str(r["project"]),
            ticket=str(r["ticket"]),
            status=str(r["status"]),
            milestone=str(r["milestone"]),
            due_date=_day(r["due_date"]),
            days_overdue=str(int(r["days_overdue"])),
        )
        for r in rows
    ]


def _faculty(rows) -> list[FacultyLoad]:
    return [
        FacultyLoad(
            faculty=str(r["full_name"]),
            email=str(r["email"]),
            courses=str(int(r["courses"])),
            teams=str(int(r["teams"])),
            students=str(int(r["students"])),
        )
        for r in rows
    ]


def _top_three(rows) -> list[CourseTopThree]:
    return [
        CourseTopThree(
            course=f"{r['code']} · {r['term']}",
            faculty=str(r["faculty"]),
            assigned=str(int(r["assigned"])),
            top_three=str(int(r["top_three"])),
            first_choice=str(int(r["first_choice"])),
            no_rankings=str(int(r["no_rankings"])),
            rate=_percent(int(r["top_three"]), int(r["assigned"])),
        )
        for r in rows
    ]


def _unstaffed(rows) -> list[StaffingGap]:
    gaps = []
    for r in rows:
        taken = int(r["taken"])
        capacity = r["capacity"]
        gaps.append(
            StaffingGap(
                project_id=str(r["id"]),
                title=str(r["title"]),
                courses=str(r["courses"] or ""),
                seats=f"{taken} / {capacity}" if capacity is not None else f"{taken} / no limit",
                status="Unstaffed" if taken == 0 else "Open seats",
            )
        )
    return gaps


def get_admin_reports(actor_id: int) -> AdminReports:
    """All five reports for the dashboard page. Raises PermissionError for
    anyone but an active system admin."""
    with _get_engine().connect() as connection:
        _require_admin(connection, actor_id)
        behind = _behind(_rows(connection, SQL_BEHIND))
        overdue_rows = _rows(connection, SQL_OVERDUE)
        faculty = _faculty(_rows(connection, SQL_FACULTY))
        top_rows = _rows(connection, SQL_TOP_THREE)
        unstaffed = _unstaffed(_rows(connection, SQL_UNSTAFFED))
    assigned = sum(int(r["assigned"]) for r in top_rows)
    top = sum(int(r["top_three"]) for r in top_rows)
    return AdminReports(
        summary=ReportSummary(
            behind_projects=len(behind),
            overdue_students=len({r["student_id"] for r in overdue_rows}),
            overdue_tickets=len(overdue_rows),
            top_three=top,
            assigned=assigned,
            top_three_rate=_percent(top, assigned),
            unstaffed_projects=sum(1 for g in unstaffed if g["status"] == "Unstaffed"),
            open_seat_projects=sum(1 for g in unstaffed if g["status"] == "Open seats"),
        ),
        behind=behind,
        overdue=_overdue(overdue_rows),
        faculty=faculty,
        top_three=_top_three(top_rows),
        unstaffed=unstaffed,
    )


# Column headers and row values for each CSV export.
_CSV = {
    "behind": (
        SQL_BEHIND,
        _behind,
        ["project", "courses", "overdue_milestones", "open_tickets", "oldest_due"],
        lambda r: [r["title"], r["courses"], r["overdue_milestones"], r["open_tickets"], r["oldest_due"]],
    ),
    "overdue": (
        SQL_OVERDUE,
        _overdue,
        ["student", "email", "project", "ticket", "status", "milestone", "due_date", "days_overdue"],
        lambda r: [r["student"], r["email"], r["project"], r["ticket"], r["status"], r["milestone"], r["due_date"], r["days_overdue"]],
    ),
    "faculty": (
        SQL_FACULTY,
        _faculty,
        ["faculty", "email", "courses", "teams", "students"],
        lambda r: [r["faculty"], r["email"], r["courses"], r["teams"], r["students"]],
    ),
    "top_three": (
        SQL_TOP_THREE,
        _top_three,
        ["course", "faculty", "assigned", "top_three", "first_choice", "no_rankings", "top_three_rate"],
        lambda r: [r["course"], r["faculty"], r["assigned"], r["top_three"], r["first_choice"], r["no_rankings"], r["rate"]],
    ),
    "unstaffed": (
        SQL_UNSTAFFED,
        _unstaffed,
        ["project", "courses", "seats", "status"],
        lambda r: [r["title"], r["courses"], r["seats"], r["status"]],
    ),
}


def _safe_cell(value: str) -> str:
    """Stop spreadsheet apps from running a cell as a formula (OWASP CSV
    injection list: = + - @ tab and carriage return)."""
    return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


def export_report_csv(actor_id: int, kind: str) -> tuple[str, str]:
    """(filename, csv text) for one report, read fresh. Admin only."""
    if kind not in _CSV:
        raise ValueError("Unknown report.")
    sql, convert, header, values = _CSV[kind]
    with _get_engine().connect() as connection:
        _require_admin(connection, actor_id)
        today = connection.execute(text("SELECT CURRENT_DATE")).scalar_one()
        rows = convert(_rows(connection, sql))
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(header)
    for row in rows:
        writer.writerow([_safe_cell(str(cell)) for cell in values(row)])
    return f"uniflow_{kind}_{_day(today)}.csv", output.getvalue()
