"""Item 4: project capacity (the most students a project takes).

Capacity counts students from EVERY course. A project shared with two courses
is one team on one workspace board (workspace access checks the project, not
the course), so its seats are shared too. NULL means no limit.

Who can change it: faculty whose course the project is shared with, and
system admins. It can't be set below the number of students already assigned.
Enforcement at assignment time lives in course_assignment_services.
"""

from typing import TypedDict

from sqlalchemy import text

from UniFlow_.review_services import _validate_project_id
from UniFlow_.user_services import _transaction, _validate_user_id

MIN_CAPACITY = 1
MAX_CAPACITY = 50


class CapacityAssignee(TypedDict):
    full_name: str
    course_label: str


class ProjectCapacity(TypedDict):
    capacity: int | None
    taken: int
    can_edit: bool
    assignees: list[CapacityAssignee]


def _actor_role(session, actor_id: int) -> str | None:
    row = session.execute(
        text(
            "SELECT role FROM public.users WHERE id = :id "
            "AND status = 'active' AND must_change_password = FALSE"
        ),
        {"id": actor_id},
    ).first()
    return str(row.role) if row is not None else None


def _can_edit(session, actor_id: int, role: str | None, project_id: int) -> bool:
    if role == "system_admin":
        return True
    if role != "faculty":
        return False
    shared = session.execute(
        text(
            "SELECT 1 FROM public.project_course_visibility v "
            "JOIN public.courses c ON c.id = v.course_id "
            "WHERE v.project_id = :project_id AND c.faculty_id = :actor_id "
            "LIMIT 1"
        ),
        {"project_id": project_id, "actor_id": actor_id},
    ).first()
    return shared is not None


def get_project_capacity(actor_id: int, project_id: int) -> ProjectCapacity:
    """Capacity, seats taken, who holds them, and whether the actor may edit."""
    _validate_user_id(actor_id)
    _validate_project_id(project_id)
    with _transaction() as session:
        role = _actor_role(session, actor_id)
        if role not in {"faculty", "system_admin"}:
            raise PermissionError("Only faculty and admins can view capacity.")
        project = session.execute(
            text("SELECT capacity FROM public.projects WHERE id = :project_id"),
            {"project_id": project_id},
        ).first()
        if project is None:
            raise ValueError("Project not found.")
        rows = session.execute(
            text(
                "SELECT u.full_name, c.code, c.term "
                "FROM public.project_assignment pa "
                "JOIN public.users u ON u.id = pa.student "
                "JOIN public.courses c ON c.id = pa.course "
                "WHERE pa.project = :project_id "
                "ORDER BY c.term, c.code, lower(u.full_name), u.id"
            ),
            {"project_id": project_id},
        ).all()
        return ProjectCapacity(
            capacity=int(project.capacity) if project.capacity is not None else None,
            taken=len(rows),
            can_edit=_can_edit(session, actor_id, role, project_id),
            assignees=[
                CapacityAssignee(
                    full_name=str(r.full_name), course_label=f"{r.code} {r.term}"
                )
                for r in rows
            ],
        )


def parse_capacity(value: object) -> int | None:
    """Form input -> capacity. Blank means no limit."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError("Capacity must be a whole number.")
    if isinstance(value, int):
        return value
    value = str(value).strip()
    if not value:
        return None
    if not value.isdigit() or len(value) > 3:
        raise ValueError("Capacity must be a whole number.")
    return int(value)


def set_project_capacity(actor_id: int, project_id: int, capacity: int | None) -> None:
    """Set a project's capacity (None = no limit)."""
    _validate_user_id(actor_id)
    _validate_project_id(project_id)
    if capacity is not None and (
        isinstance(capacity, bool)
        or not isinstance(capacity, int)
        or not MIN_CAPACITY <= capacity <= MAX_CAPACITY
    ):
        raise ValueError(
            f"Capacity must be between {MIN_CAPACITY} and {MAX_CAPACITY}, "
            "or blank for no limit."
        )
    with _transaction() as session:
        role = _actor_role(session, actor_id)
        if role not in {"faculty", "system_admin"}:
            raise PermissionError("Only faculty and admins can set capacity.")
        # Lock first: assignment checks lock the same row before counting.
        project = session.execute(
            text("SELECT id FROM public.projects WHERE id = :project_id FOR UPDATE"),
            {"project_id": project_id},
        ).first()
        if project is None:
            raise ValueError("Project not found.")
        if not _can_edit(session, actor_id, role, project_id):
            raise PermissionError(
                "You can set capacity only for projects shared with your courses."
            )
        taken = int(
            session.execute(
                text(
                    "SELECT count(*) FROM public.project_assignment "
                    "WHERE project = :project_id"
                ),
                {"project_id": project_id},
            ).scalar_one()
        )
        if capacity is not None and capacity < taken:
            raise ValueError(
                f"{taken} students are already assigned across all courses. "
                f"Unassign some before lowering capacity to {capacity}."
            )
        session.execute(
            text("UPDATE public.projects SET capacity = :capacity WHERE id = :project_id"),
            {"capacity": capacity, "project_id": project_id},
        )
