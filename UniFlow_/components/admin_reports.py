"""Administrative dashboard (/admin/reports): five reports, each exportable."""

import reflex as rx

from UniFlow_.components.dashboard_layout import page_header
from UniFlow_.states.admin_report_state import AdminReportState


_CARD = "rounded-2xl border border-[#E2E4DC] bg-white"
_TH = "whitespace-nowrap border-b border-[#E9EBE6] px-4 py-3 text-left text-xs font-semibold uppercase tracking-wide text-[#667078]"
_TD = "border-b border-[#F0F2EC] px-4 py-3 align-top text-sm text-[#172B3D]"


def _tile(label: str, value, note, anchor: str) -> rx.Component:
    return rx.el.a(
        rx.el.p(label, class_name="text-xs font-medium text-[#667078]"),
        rx.el.p(value, class_name="mt-2 text-2xl font-semibold text-[#172B3D]"),
        rx.el.p(note, class_name="mt-1 text-xs text-[#667078]"),
        href=f"#{anchor}",
        class_name=f"{_CARD} block p-5 transition-colors hover:border-[#BFCFC9] hover:bg-[#FBFCF9]",
    )


def _summary() -> rx.Component:
    s = AdminReportState
    return rx.el.div(
        _tile(
            "Projects behind schedule",
            s.behind_projects,
            "Overdue milestone with open tickets",
            "behind",
        ),
        _tile(
            "Students with overdue work",
            s.overdue_students,
            rx.cond(
                s.overdue_tickets == 1, "1 overdue ticket", f"{s.overdue_tickets} overdue tickets"
            ),
            "overdue",
        ),
        _tile(
            "Got a top-three choice",
            s.top_three_rate,
            f"{s.top_three_count} of {s.assigned_count} assigned students",
            "top_three",
        ),
        _tile(
            "Unstaffed projects",
            s.unstaffed_projects,
            rx.cond(
                s.open_seat_projects == 1,
                "1 more with open seats",
                f"{s.open_seat_projects} more with open seats",
            ),
            "unstaffed",
        ),
        class_name="mb-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-4",
    )


def _export_button(kind: str) -> rx.Component:
    busy = AdminReportState.exporting == kind
    return rx.el.button(
        rx.icon("download", class_name="h-4 w-4"),
        rx.cond(busy, "Exporting…", "Export CSV"),
        type="button",
        disabled=AdminReportState.exporting != "",
        on_click=AdminReportState.export_csv(kind),
        class_name="flex shrink-0 items-center gap-2 rounded-lg border border-[#BFCFC9] bg-white px-3.5 py-2 text-sm font-semibold text-[#246D67] hover:bg-[#F0F6F3] disabled:cursor-not-allowed disabled:opacity-60 focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-[#28766F]",
    )


def _table(rows, columns: list[tuple[str, str]], empty: str, link_key: str = "") -> rx.Component:
    """A simple table. columns = [(header, row key)]. The first column links to
    the row's workspace when link_key is given."""

    def cell(row, key: str, first: bool) -> rx.Component:
        if first and link_key:
            return rx.el.td(
                rx.el.a(
                    row[key],
                    href=row[link_key],
                    class_name="font-semibold text-[#246D67] hover:underline",
                ),
                class_name=_TD,
            )
        return rx.el.td(row[key], class_name=_TD)

    return rx.cond(
        rows.length() == 0,
        rx.el.p(empty, class_name="px-6 py-10 text-center text-sm text-[#667078]"),
        rx.el.div(
            rx.el.table(
                rx.el.thead(
                    rx.el.tr(*[rx.el.th(header, scope="col", class_name=_TH) for header, _ in columns])
                ),
                rx.el.tbody(
                    rx.foreach(
                        rows,
                        lambda row: rx.el.tr(
                            *[cell(row, key, i == 0) for i, (_, key) in enumerate(columns)]
                        ),
                    )
                ),
                class_name="w-full border-collapse",
            ),
            class_name="overflow-x-auto",
        ),
    )


def _section(anchor: str, title: str, description: str, body: rx.Component) -> rx.Component:
    return rx.el.section(
        rx.el.div(
            rx.el.div(
                rx.el.h2(title, class_name="text-lg font-semibold text-[#172B3D]"),
                rx.el.p(description, class_name="mt-1 text-xs text-[#667078]"),
                class_name="min-w-0",
            ),
            _export_button(anchor),
            class_name="flex flex-col gap-3 border-b border-[#E9EBE6] px-6 py-5 sm:flex-row sm:items-start sm:justify-between",
        ),
        body,
        id=anchor,
        class_name=f"{_CARD} mb-6 scroll-mt-6 overflow-hidden",
    )


def admin_reports_content() -> rx.Component:
    s = AdminReportState
    sections = rx.el.div(
        _summary(),
        _section(
            "behind",
            "Projects behind schedule",
            "Milestones past their due date that still have tickets not in Done.",
            _table(
                s.behind,
                [
                    ("Project", "title"),
                    ("Courses", "courses"),
                    ("Overdue milestones", "overdue_milestones"),
                    ("Open tickets", "open_tickets"),
                    ("Oldest due date", "oldest_due"),
                ],
                "No projects are behind schedule.",
                link_key="href",
            ),
        ),
        _section(
            "overdue",
            "Students with overdue work",
            "Tickets assigned to a student, not in Done, whose milestone is past due.",
            _table(
                s.overdue,
                [
                    ("Student", "student"),
                    ("Email", "email"),
                    ("Project", "project"),
                    ("Ticket", "ticket"),
                    ("Status", "status"),
                    ("Milestone", "milestone"),
                    ("Due", "due_date"),
                    ("Days overdue", "days_overdue"),
                ],
                "No student has overdue work.",
            ),
        ),
        _section(
            "faculty",
            "Teams supervised by faculty",
            "A team is a project with students assigned through one of the faculty member's courses.",
            _table(
                s.faculty,
                [
                    ("Faculty", "faculty"),
                    ("Email", "email"),
                    ("Courses", "courses"),
                    ("Teams", "teams"),
                    ("Students", "students"),
                ],
                "No active faculty yet.",
            ),
        ),
        _section(
            "top_three",
            "Students who got a top-three choice",
            "Per course, assigned students whose project was ranked 1st, 2nd or 3rd.",
            _table(
                s.top_three,
                [
                    ("Course", "course"),
                    ("Faculty", "faculty"),
                    ("Assigned", "assigned"),
                    ("Top three", "top_three"),
                    ("First choice", "first_choice"),
                    ("Didn't rank", "no_rankings"),
                    ("Rate", "rate"),
                ],
                "No students have been assigned yet.",
            ),
        ),
        _section(
            "unstaffed",
            "Unstaffed projects",
            "Accepted, shared projects with no students, or with seats left under their capacity.",
            _table(
                s.unstaffed,
                [
                    ("Project", "title"),
                    ("Courses", "courses"),
                    ("Seats filled", "seats"),
                    ("Status", "status"),
                ],
                "Every shared project is fully staffed.",
            ),
        ),
    )
    return rx.el.div(
        rx.el.div(
            page_header(
                "System administration",
                "Reports",
                "Schedule, workload and staffing across every course. Each report can be exported as a CSV file.",
            ),
            rx.el.button(
                rx.el.span("↻", custom_attrs={"aria-hidden": "true"}),
                "Refresh",
                type="button",
                disabled=s.loading,
                on_click=s.load_reports,
                class_name="flex shrink-0 items-center gap-2 self-start rounded-lg border border-[#BFCFC9] bg-white px-3.5 py-2 text-sm font-semibold text-[#246D67] hover:bg-[#F0F6F3] disabled:opacity-60",
            ),
            class_name="flex flex-col justify-between gap-4 sm:flex-row",
        ),
        rx.cond(
            s.loading,
            rx.el.p(
                "Loading reports…",
                role="status",
                class_name="py-12 text-center text-sm text-[#667078]",
            ),
            rx.cond(
                s.error != "",
                rx.el.div(
                    rx.el.p(s.error, role="alert", class_name="text-sm text-red-700"),
                    rx.el.button(
                        "Try again",
                        type="button",
                        on_click=s.load_reports,
                        class_name="mt-4 rounded-lg bg-[#246D67] px-4 py-2 text-sm font-semibold text-white hover:bg-[#1C5752]",
                    ),
                    class_name=f"{_CARD} p-6",
                ),
                sections,
            ),
        ),
    )
