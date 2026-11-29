"""Item 4: capacity panel on the faculty project page (/faculty/project/[id])."""

import asyncio
import logging

import reflex as rx

from UniFlow_.project_capacity_services import (
    CapacityAssignee,
    get_project_capacity,
    parse_capacity,
    set_project_capacity,
)
from UniFlow_.states.role_guard import check_dashboard_access


class ProjectCapacityState(rx.State):
    has_limit: bool = False
    capacity: int = 0
    taken: int = 0
    can_edit: bool = False
    assignees: list[CapacityAssignee] = []
    capacity_input: str = ""
    loaded: bool = False
    busy: bool = False
    error: str = ""
    message: str = ""
    _project_id: str = ""

    def _reset(self):
        self.has_limit = False
        self.capacity = 0
        self.taken = 0
        self.can_edit = False
        self.assignees = []
        self.capacity_input = ""
        self.loaded = False
        self.busy = False
        self.error = ""

    @rx.event
    def set_capacity_input(self, value: str):
        if not self.busy:
            self.capacity_input = value
            self.message = ""

    @rx.event(background=True)
    async def load_capacity(self):
        async with self:
            project_id = str(self.router.page.params.get("id", ""))
            if project_id != self._project_id:
                self.message = ""
            self._reset()
            self.busy = True
            self._project_id = project_id
        account, _ = await check_dashboard_access(self, "faculty", background=True)
        if account is None:
            async with self:
                self._reset()
            return
        info = None
        error = ""
        try:
            info = await asyncio.to_thread(
                get_project_capacity, int(account.id), int(project_id)
            )
        except (PermissionError, ValueError, TypeError):
            error = "Capacity is unavailable for this project."
        except Exception as e:
            logging.exception(f"Error: {e}")
            error = "Capacity could not be loaded. Please try again."
        async with self:
            if project_id != self._project_id:
                return
            self.busy = False
            self.error = error
            if info is not None:
                self.has_limit = info["capacity"] is not None
                self.capacity = info["capacity"] or 0
                self.taken = info["taken"]
                self.can_edit = info["can_edit"]
                self.assignees = info["assignees"]
                self.capacity_input = (
                    str(info["capacity"]) if info["capacity"] is not None else ""
                )
                self.loaded = True

    @rx.event(background=True)
    async def save_capacity(self, form_data: dict | None = None):
        """Form submit; the value comes from capacity_input, not form_data."""
        async with self:
            if self.busy or not self.loaded or not self.can_edit:
                return
            self.busy = True
            self.error = ""
            self.message = ""
            project_id = self._project_id
            raw = self.capacity_input
        account, redirect_to = await check_dashboard_access(
            self, "faculty", background=True
        )
        if account is None:
            async with self:
                self._reset()
            yield rx.redirect(redirect_to or "/")
            return
        error = ""
        capacity = None
        try:
            capacity = parse_capacity(raw)
            await asyncio.to_thread(
                set_project_capacity, int(account.id), int(project_id), capacity
            )
        except (PermissionError, ValueError) as e:
            error = str(e)
        except Exception as e:
            logging.exception(f"Error: {e}")
            error = "Capacity could not be saved. Please try again."
        async with self:
            if project_id != self._project_id:
                return
            self.busy = False
            self.error = error
            if not error:
                self.message = (
                    "Capacity removed: no limit."
                    if capacity is None
                    else f"Capacity set to {capacity} students across all courses."
                )
        if not error:
            yield ProjectCapacityState.load_capacity
