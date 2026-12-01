"""Notification bell for the dashboard top bar (see dashboard_layout._top_bar)."""

import reflex as rx

from UniFlow_.notification_services import NotificationItem
from UniFlow_.states.notification_state import NotificationState

_FOCUS = "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#246D67]"


def _item(item: NotificationItem) -> rx.Component:
    return rx.el.li(
        rx.el.button(
            rx.el.span(
                class_name=rx.cond(
                    item["is_read"],
                    "mt-1.5 h-2 w-2 shrink-0 rounded-full bg-transparent",
                    "mt-1.5 h-2 w-2 shrink-0 rounded-full bg-[#246D67]",
                ),
                custom_attrs={"aria-hidden": "true"},
            ),
            rx.el.span(
                rx.el.span(
                    item["message"],
                    class_name=rx.cond(
                        item["is_read"],
                        "block text-sm text-[#4A5560]",
                        "block text-sm font-semibold text-[#172B3D]",
                    ),
                ),
                rx.el.span(
                    item["created_label"],
                    class_name="mt-0.5 block text-xs text-[#667078]",
                ),
                rx.cond(
                    item["is_read"],
                    rx.fragment(),
                    rx.el.span("Unread", class_name="sr-only"),
                ),
                class_name="min-w-0",
            ),
            type="button",
            on_click=NotificationState.open_item(item["id"], item["link"]),
            class_name=f"flex w-full items-start gap-3 rounded-lg px-3 py-2.5 text-left hover:bg-[#F0F6F3] {_FOCUS}",
        ),
    )


def _panel() -> rx.Component:
    return rx.el.div(
        rx.el.div(
            rx.el.p("Notifications", class_name="text-sm font-semibold text-[#172B3D]"),
            rx.el.div(
                rx.cond(
                    NotificationState.unread > 0,
                    rx.el.button(
                        "Mark all as read",
                        type="button",
                        on_click=NotificationState.read_all,
                        class_name=f"rounded text-xs font-semibold text-[#246D67] hover:underline {_FOCUS}",
                    ),
                    rx.fragment(),
                ),
                rx.el.button(
                    rx.icon("x", class_name="h-4 w-4"),
                    type="button",
                    on_click=NotificationState.close,
                    custom_attrs={"aria-label": "Close notifications"},
                    class_name=f"rounded p-1 text-[#667078] hover:bg-[#F0F2EC] {_FOCUS}",
                ),
                class_name="flex items-center gap-3",
            ),
            class_name="flex items-center justify-between border-b border-[#E2E4DC] px-4 py-3",
        ),
        rx.cond(
            NotificationState.error != "",
            rx.el.p(
                NotificationState.error,
                role="alert",
                class_name="px-4 py-6 text-center text-sm text-[#9B2C2C]",
            ),
            rx.cond(
                NotificationState.loading,
                rx.el.p(
                    "Loading…",
                    role="status",
                    class_name="px-4 py-6 text-center text-sm text-[#667078]",
                ),
                rx.cond(
                    NotificationState.items.length() > 0,
                    rx.el.ul(
                        rx.foreach(NotificationState.items, _item),
                        class_name="max-h-96 overflow-y-auto p-2",
                    ),
                    rx.el.p(
                        "You're all caught up. Updates about your projects will show up here.",
                        class_name="px-4 py-6 text-center text-sm text-[#667078]",
                    ),
                ),
            ),
        ),
        id="notification-panel",
        role="region",
        custom_attrs={"aria-label": "Notifications"},
        class_name="absolute right-0 top-full z-50 mt-2 w-[22rem] max-w-[calc(100vw-2.5rem)] rounded-xl border border-[#E2E4DC] bg-white shadow-lg",
    )


def notification_bell() -> rx.Component:
    return rx.el.div(
        rx.el.button(
            rx.icon("bell", class_name="h-5 w-5"),
            rx.cond(
                NotificationState.unread > 0,
                rx.el.span(
                    NotificationState.unread_label,
                    class_name="absolute -right-1 -top-1 flex h-5 min-w-5 items-center justify-center rounded-full bg-[#B42318] px-1 text-[11px] font-bold leading-none text-white",
                    custom_attrs={"aria-hidden": "true"},
                ),
                rx.fragment(),
            ),
            type="button",
            on_click=NotificationState.toggle,
            aria_label=NotificationState.bell_label,
            aria_expanded=NotificationState.panel_open,
            aria_controls="notification-panel",
            class_name=f"relative rounded-lg border border-[#BFCFC9] bg-white p-2 text-[#246D67] hover:bg-[#F0F6F3] {_FOCUS}",
        ),
        rx.cond(NotificationState.panel_open, _panel(), rx.fragment()),
        on_mount=NotificationState.start,
        on_unmount=NotificationState.stop,
        class_name="relative",
    )
