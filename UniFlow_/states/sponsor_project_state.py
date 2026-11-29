"""T-67: State for the sponsor's project details page (status + resubmit)."""

import logging

import reflex as rx

from UniFlow_.project_link_services import (
    ProjectLinkRow,
    with_row_added,
    with_row_field,
    with_row_removed,
)
from UniFlow_.sponsor_review_services import (
    get_sponsor_project,
    resubmit_project,
)
from UniFlow_.states.role_guard import check_dashboard_access


class SponsorProjectState(rx.State):
    project: dict = {}
    edit_title: str = ""
    edit_description: str = ""
    links: list[ProjectLinkRow] = []
    edit_links: list[ProjectLinkRow] = []
    page_error: str = ""
    form_error: str = ""
    form_message: str = ""
    saving: bool = False
    loaded: bool = False

    def _clear(self):
        self.project = {}
        self.edit_title = ""
        self.edit_description = ""
        self.links = []
        self.edit_links = []
        self.page_error = ""
        self.form_error = ""
        self.form_message = ""
        self.saving = False
        self.loaded = False

    def _project_id(self) -> int:
        """Project id from the URL; raises ValueError if it isn't a number."""
        return int(self.router.page.params.get("id", ""))

    def _show(self, details: dict):
        self.project = {k: v for k, v in details.items() if k != "links"}
        self.edit_title = details["title"]
        self.edit_description = details["description"]
        self.links = list(details.get("links", []))
        self.edit_links = [
            ProjectLinkRow(label=link["label"], url=link["url"])
            for link in self.links
        ]

    @rx.event
    def set_edit_title(self, value: str):
        if not self.saving:
            self.edit_title = value

    @rx.event
    def set_edit_description(self, value: str):
        if not self.saving:
            self.edit_description = value

    @rx.event
    def add_link_row(self):
        if not self.saving:
            self.edit_links = with_row_added(self.edit_links)

    @rx.event
    def remove_link_row(self, index: int):
        if not self.saving:
            self.edit_links = with_row_removed(self.edit_links, int(index))

    @rx.event
    def set_link_label(self, index: int, value: str):
        if not self.saving:
            self.edit_links = with_row_field(self.edit_links, int(index), "label", value)

    @rx.event
    def set_link_url(self, index: int, value: str):
        if not self.saving:
            self.edit_links = with_row_field(self.edit_links, int(index), "url", value)

    @rx.event
    async def load_project(self):
        """Runs on page load, after SponsorState.load_sponsor."""
        self._clear()

        account, redirect_to = await check_dashboard_access(self, "sponsor")
        if account is None:
            return rx.redirect(redirect_to)

        try:
            details = get_sponsor_project(int(account.id), self._project_id())
        except (ValueError, TypeError):
            self.page_error = "Project not found."
            self.loaded = True
            return
        except Exception:
            logging.exception("Failed to load sponsor project")
            self.page_error = "This project could not be loaded. Please try again."
            self.loaded = True
            return

        if details is None:
            # Missing or someone else's project: same message either way.
            self.page_error = "Project not found."
        else:
            self._show(details)
        self.loaded = True

    @rx.event
    async def resubmit(self):
        if self.saving:
            return

        self.form_error = ""
        self.form_message = ""

        # Always check access on the server, never trust the page.
        account, redirect_to = await check_dashboard_access(self, "sponsor")
        if account is None:
            return rx.redirect(redirect_to)

        try:
            project_id = self._project_id()
        except (ValueError, TypeError):
            self.form_error = "Project not found."
            return

        self.saving = True
        try:
            resubmit_project(
                int(account.id),
                project_id,
                self.edit_title,
                self.edit_description,
                self.edit_links,
            )
            details = get_sponsor_project(int(account.id), project_id)
        except (PermissionError, ValueError) as e:
            self.form_error = str(e)
            return
        except Exception:
            logging.exception("Failed to resubmit project")
            self.form_error = "Your changes could not be saved. Nothing was changed."
            return
        finally:
            self.saving = False

        if details is not None:
            self._show(details)
        self.form_message = "Resubmitted. Faculty will review your project again."
