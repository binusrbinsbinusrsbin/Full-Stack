import reflex as rx

import asyncio
import logging
import time

from UniFlow_.notification_services import (
    NotificationItem,
    count_unread,
    list_notifications,
    mark_all_read,
    mark_read,
)
from UniFlow_.states.login_state import LoginState


# The bell only needs to be roughly live, so it polls far less often than the
# chat (3 s). It also stops after a while so an idle open tab doesn't keep the
# database awake; opening another page restarts it, and opening the bell
# refreshes the count.
POLL_SECONDS = 30.0
POLL_FOR_SECONDS = 15 * 60
MAX_FAILED_POLLS = 3

_LOAD_FAILED = "Notifications could not be loaded. Please try again."


class NotificationState(rx.State):
    """The notification bell in the top bar of every dashboard page.

    The bell mounts with the page layout, so every page load starts a fresh
    polling loop (the _session counter makes older loops exit). Only the
    unread count is polled; the list is fetched when the panel is opened.
    Every service call is scoped to the signed-in user's id.
    """

    unread: int = 0
    items: list[NotificationItem] = []
    panel_open: bool = False
    loading: bool = False
    error: str = ""
    _actor_id: int = 0
    _password_revision: int = 0
    _session: int = 0

    # --- computed ---------------------------------------------------------

    @rx.var
    def unread_label(self) -> str:
        return "9+" if self.unread > 9 else str(self.unread)

    @rx.var
    def bell_label(self) -> str:
        if self.unread == 0:
            return "Notifications, none unread"
        return f"Notifications, {self.unread} unread"

    # --- helpers ----------------------------------------------------------

    def _reset(self):
        self.unread = 0
        self.items = []
        self.panel_open = False
        self.loading = False
        self.error = ""
        self._actor_id = 0
        self._password_revision = 0
        self._session += 1

    def _clear_access(self):
        """Called by LoginState on sign-in and sign-out."""
        self._reset()

    async def _session_ok(self) -> bool:
        login = await self.get_state(LoginState)
        valid = (
            login.signed_in
            and not login.must_change_password
            and login._session_user_id > 0
            and login._session_user_id == self._actor_id
            and login.password_revision == self._password_revision
        )
        if not valid:
            self._reset()
        return valid

    # --- lifecycle --------------------------------------------------------

    @rx.event
    async def start(self):
        """on_mount of the bell."""
        self._reset()
        login = await self.get_state(LoginState)
        if not (
            login.signed_in
            and not login.must_change_password
            and login._session_user_id > 0
        ):
            return
        self._actor_id = login._session_user_id
        self._password_revision = login.password_revision
        return NotificationState.poll(self._session)

    @rx.event
    def stop(self):
        """on_unmount: end the polling loop."""
        self._session += 1
        self.panel_open = False

    @rx.event(background=True)
    async def poll(self, session: int):
        started = time.time()
        failures = 0
        while True:
            async with self:
                if session != self._session or not await self._session_ok():
                    return
                actor_id = self._actor_id
            try:
                unread = await asyncio.to_thread(count_unread, actor_id)
                failures = 0
            except Exception:
                logging.exception("Notification poll failed")
                failures += 1
                if failures >= MAX_FAILED_POLLS:
                    return
                unread = None
            if unread is not None:
                async with self:
                    if session != self._session:
                        return
                    self.unread = unread
            if time.time() - started > POLL_FOR_SECONDS:
                return
            await asyncio.sleep(POLL_SECONDS)

    # --- panel ------------------------------------------------------------

    @rx.event
    async def toggle(self):
        if self.panel_open:
            self.panel_open = False
            return
        if not await self._session_ok():
            return
        self.panel_open = True
        self.loading = True
        self.error = ""
        return NotificationState.load(self._session)

    @rx.event
    def close(self):
        self.panel_open = False

    @rx.event(background=True)
    async def load(self, session: int):
        async with self:
            if session != self._session or not await self._session_ok():
                return
            actor_id = self._actor_id
        try:
            items = await asyncio.to_thread(list_notifications, actor_id)
            unread = await asyncio.to_thread(count_unread, actor_id)
        except Exception:
            logging.exception("Notification list failed")
            async with self:
                if session == self._session:
                    self.loading = False
                    self.error = _LOAD_FAILED
            return
        async with self:
            if session != self._session:
                return
            self.items = items
            self.unread = unread
            self.loading = False

    @rx.event
    async def open_item(self, notification_id: str):
        """Mark the notification read, then go to its page.

        The link comes from the server-side list loaded for this user, never
        from the browser, so a crafted event can't redirect anywhere else.
        """
        if not await self._session_ok():
            return
        item = next(
            (entry for entry in self.items if entry["id"] == notification_id), None
        )
        if item is None:
            return
        try:
            await asyncio.to_thread(mark_read, self._actor_id, int(notification_id))
        except Exception:
            logging.exception("Could not mark notification read")
        if not item["is_read"]:
            self.unread = max(0, self.unread - 1)
        self.items = [
            {**entry, "is_read": True} if entry["id"] == notification_id else entry
            for entry in self.items
        ]
        self.panel_open = False
        link = item["link"]
        # Only follow in-app paths (the database enforces this too).
        if link.startswith("/") and not link.startswith("//"):
            return rx.redirect(link)

    @rx.event
    async def read_all(self):
        if not await self._session_ok():
            return
        try:
            await asyncio.to_thread(mark_all_read, self._actor_id)
        except Exception:
            logging.exception("Could not mark notifications read")
            self.error = "Couldn't mark notifications as read. Please try again."
            return
        self.items = [{**item, "is_read": True} for item in self.items]
        self.unread = 0
