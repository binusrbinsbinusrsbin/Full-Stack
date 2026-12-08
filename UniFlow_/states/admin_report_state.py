import reflex as rx

import asyncio
import logging

from UniFlow_.admin_report_services import (
    REPORT_KINDS,
    BehindProject,
    CourseTopThree,
    FacultyLoad,
    OverdueTicket,
    StaffingGap,
    export_report_csv,
    get_admin_reports,
)
from UniFlow_.states.role_guard import check_dashboard_access


_DENIED = "You don't have access to this page."


class AdminReportState(rx.State):
    """Reports page for the system admin (/admin/reports)."""

    behind: list[BehindProject] = []
    overdue: list[OverdueTicket] = []
    faculty: list[FacultyLoad] = []
    top_three: list[CourseTopThree] = []
    unstaffed: list[StaffingGap] = []

    behind_projects: int = 0
    overdue_students: int = 0
    overdue_tickets: int = 0
    top_three_count: int = 0
    assigned_count: int = 0
    top_three_rate: str = "–"
    unstaffed_projects: int = 0
    open_seat_projects: int = 0

    loading: bool = True
    error: str = ""
    exporting: str = ""

    def _clear(self):
        self.behind = []
        self.overdue = []
        self.faculty = []
        self.top_three = []
        self.unstaffed = []
        self.behind_projects = 0
        self.overdue_students = 0
        self.overdue_tickets = 0
        self.top_three_count = 0
        self.assigned_count = 0
        self.top_three_rate = "–"
        self.unstaffed_projects = 0
        self.open_seat_projects = 0

    @rx.event(background=True)
    async def load_reports(self):
        async with self:
            self._clear()
            self.error = ""
            self.loading = True

        account, _ = await check_dashboard_access(self, "system_admin", background=True)
        if account is None:
            async with self:
                self.loading = False
            return

        reports = None
        error = ""
        try:
            reports = await asyncio.to_thread(get_admin_reports, int(account.id))
        except PermissionError:
            error = _DENIED
        except Exception:
            logging.exception("Could not load admin reports")
            error = "Reports could not be loaded. Please try again."

        # The session may have changed while the reports were loading.
        current, _ = await check_dashboard_access(self, "system_admin", background=True)
        async with self:
            self.loading = False
            if current is None or current.id != account.id or reports is None:
                self.error = error
                return
            summary = reports["summary"]
            self.behind = reports["behind"]
            self.overdue = reports["overdue"]
            self.faculty = reports["faculty"]
            self.top_three = reports["top_three"]
            self.unstaffed = reports["unstaffed"]
            self.behind_projects = summary["behind_projects"]
            self.overdue_students = summary["overdue_students"]
            self.overdue_tickets = summary["overdue_tickets"]
            self.top_three_count = summary["top_three"]
            self.assigned_count = summary["assigned"]
            self.top_three_rate = summary["top_three_rate"]
            self.unstaffed_projects = summary["unstaffed_projects"]
            self.open_seat_projects = summary["open_seat_projects"]
            self.error = ""

    @rx.event(background=True)
    async def export_csv(self, kind: str):
        if kind not in REPORT_KINDS:
            return
        async with self:
            if self.exporting:
                return
            self.exporting = kind

        account, _ = await check_dashboard_access(self, "system_admin", background=True)
        filename = ""
        csv_text = ""
        error = ""
        if account is None:
            error = _DENIED
        else:
            try:
                filename, csv_text = await asyncio.to_thread(
                    export_report_csv, int(account.id), kind
                )
            except PermissionError:
                error = _DENIED
            except Exception:
                logging.exception(f"Could not export the {kind} report")
                error = "The report could not be exported. Please try again."

        async with self:
            self.exporting = ""
        if error:
            yield rx.toast.error(error)
        else:
            yield rx.download(data=csv_text, filename=filename)
