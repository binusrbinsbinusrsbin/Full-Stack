"""Item 4: capacity panel on the faculty project page."""

import reflex as rx

from UniFlow_.project_capacity_services import MAX_CAPACITY, MIN_CAPACITY, CapacityAssignee
from UniFlow_.states.project_capacity_state import ProjectCapacityState

_BUTTON = "inline-flex w-fit items-center justify-center gap-2 rounded-lg bg-[#246D67] px-4 py-2 text-sm font-semibold text-white hover:bg-[#1C5752] focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-[#246D67] disabled:cursor-not-allowed disabled:opacity-60"


def _assignee(person: CapacityAssignee) -> rx.Component:
    return rx.el.li(
        rx.el.span(person["full_name"], class_name="font-medium text-[#172B3D]"),
        rx.el.span(" · " + person["course_label"], class_name="text-[#667078]"),
        class_name="py-1 text-sm",
    )


def project_capacity_panel() -> rx.Component:
    s = ProjectCapacityState
    return rx.el.section(
        rx.el.h2("Capacity", class_name="text-lg font-semibold text-[#172B3D]"),
        rx.el.p(
            "The most students this project takes, counted across all courses "
            "it's shared with (one team, one workspace).",
            class_name="mt-1 text-sm text-[#667078]",
        ),
        rx.cond(
            s.loaded,
            rx.el.div(
                rx.el.p(
                    rx.cond(
                        s.has_limit,
                        f"{s.taken} / {s.capacity} filled",
                        f"{s.taken} assigned · no limit",
                    ),
                    class_name="text-sm font-semibold text-[#172B3D]",
                ),
                rx.cond(
                    s.assignees.length() > 0,
                    rx.el.ul(rx.foreach(s.assignees, _assignee), class_name="mt-1"),
                ),
                rx.cond(
                    s.can_edit,
                    rx.el.form(
                        rx.el.label(
                            rx.el.span(
                                "Capacity",
                                class_name="block text-xs font-semibold text-[#172B3D]",
                            ),
                            rx.el.input(
                                type="number",
                                min=MIN_CAPACITY,
                                max=MAX_CAPACITY,
                                step=1,
                                value=s.capacity_input,
                                on_change=s.set_capacity_input,
                                placeholder="No limit",
                                disabled=s.busy,
                                class_name="mt-1 w-28 rounded-lg border border-[#BFCFC9] bg-white px-3 py-2 text-sm text-[#172B3D] focus-visible:outline-2 focus-visible:outline-[#246D67]",
                            ),
                            class_name="block",
                        ),
                        rx.el.button(
                            rx.cond(s.busy, "Saving…", "Save capacity"),
                            type="submit",
                            disabled=s.busy,
                            class_name=_BUTTON,
                        ),
                        on_submit=s.save_capacity,
                        reset_on_submit=False,
                        class_name="mt-3 flex flex-wrap items-end gap-3",
                    ),
                    rx.el.p(
                        "Only faculty whose course this project is shared with can change it.",
                        class_name="mt-2 text-xs text-[#667078]",
                    ),
                ),
                rx.el.p(
                    "Leave blank for no limit. It can't be lower than the students already assigned.",
                    class_name="mt-1 text-xs text-[#667078]",
                ),
                class_name="mt-3",
            ),
            rx.cond(
                s.error == "",
                rx.el.p("Loading capacity…", role="status", class_name="mt-3 text-sm text-[#667078]"),
            ),
        ),
        rx.cond(
            s.error != "",
            rx.el.p(s.error, role="alert", class_name="mt-2 text-sm text-red-700"),
        ),
        rx.cond(
            s.message != "",
            rx.el.p(s.message, role="status", class_name="mt-2 text-sm text-[#246D67]"),
        ),
        on_mount=ProjectCapacityState.load_capacity,
        class_name="w-full",
    )
