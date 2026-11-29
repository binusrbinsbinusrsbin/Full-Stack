"""Item 5: shared pieces for project links.

- links_editor: repeatable Label + URL rows with Add / Remove (sponsor submit
  and resubmit forms).
- links_list: read-only list of links (faculty, student and sponsor views).
"""

import reflex as rx

from UniFlow_.project_link_services import LABEL_MAX_CHARS, MAX_LINKS, URL_MAX_CHARS


_INPUT = (
    "w-full rounded-lg border border-[#BFCFC9] bg-white px-3 py-2 text-sm "
    "text-[#172B3D] placeholder:text-[#667078] focus:border-[#246D67] "
    "focus:outline-2 focus:outline-[#246D67] disabled:cursor-not-allowed "
    "disabled:bg-[#F7F6EF]"
)


def links_editor(
    *,
    rows,
    disabled,
    on_label,
    on_url,
    on_add,
    on_remove,
    id_prefix: str,
    error=None,
) -> rx.Component:
    """Label + URL rows. `on_label`/`on_url`/`on_remove` are event handlers
    taking the row index first; `on_add` takes no arguments. Pass `error`
    (a state var) to show a links-specific message under the rows."""

    def _row(row, index) -> rx.Component:
        label_id = f"{id_prefix}_label_" + index.to(str)
        url_id = f"{id_prefix}_url_" + index.to(str)
        return rx.el.li(
            rx.el.div(
                rx.el.label(
                    "Label",
                    html_for=label_id,
                    class_name="block text-xs font-semibold text-[#172B3D]",
                ),
                rx.el.input(
                    id=label_id,
                    value=row["label"],
                    on_change=lambda value: on_label(index, value),
                    max_length=LABEL_MAX_CHARS,
                    placeholder="e.g. GitHub repo",
                    disabled=disabled,
                    class_name=f"mt-1 {_INPUT}",
                ),
                class_name="sm:w-1/3",
            ),
            rx.el.div(
                rx.el.label(
                    "URL",
                    html_for=url_id,
                    class_name="block text-xs font-semibold text-[#172B3D]",
                ),
                rx.el.input(
                    id=url_id,
                    type="url",
                    value=row["url"],
                    on_change=lambda value: on_url(index, value),
                    max_length=URL_MAX_CHARS,
                    placeholder="https://",
                    disabled=disabled,
                    class_name=f"mt-1 {_INPUT}",
                ),
                class_name="min-w-0 flex-1",
            ),
            rx.el.button(
                rx.icon("x", class_name="h-4 w-4"),
                rx.el.span("Remove", class_name="sm:sr-only"),
                type="button",
                on_click=lambda: on_remove(index),
                disabled=disabled,
                aria_label="Remove link " + (index + 1).to(str),
                class_name="flex w-fit items-center gap-1 rounded-lg border border-[#BFCFC9] px-3 py-2 text-sm text-[#4A5560] hover:bg-[#F7F6EF] disabled:cursor-not-allowed disabled:opacity-60",
            ),
            class_name="flex flex-col gap-2 sm:flex-row sm:items-end",
        )

    return rx.el.div(
        rx.el.h3(
            "Links (optional)",
            id=f"{id_prefix}_heading",
            class_name="text-sm font-semibold text-[#172B3D]",
        ),
        rx.el.p(
            f"Up to {MAX_LINKS} links, such as a repository, demo, or "
            "documentation. Each needs a label and a web address starting "
            "with http:// or https://.",
            class_name="mt-1 text-xs leading-5 text-[#667078]",
        ),
        rx.el.ul(
            rx.foreach(rows, _row),
            class_name="mt-3 flex list-none flex-col gap-3 p-0",
        ),
        rx.cond(
            rows.length() < MAX_LINKS,
            rx.el.button(
                rx.icon("plus", class_name="h-4 w-4"),
                "Add link",
                type="button",
                on_click=on_add,
                disabled=disabled,
                class_name="mt-3 flex w-fit items-center gap-2 rounded-lg border border-[#246D67] px-3 py-2 text-sm font-semibold text-[#246D67] hover:bg-[#F0F6F3] disabled:cursor-not-allowed disabled:opacity-60",
            ),
            rx.el.p(
                f"You've added the maximum of {MAX_LINKS} links.",
                class_name="mt-3 text-xs text-[#667078]",
            ),
        ),
        rx.el.div(
            rx.cond(
                error != "",
                rx.el.p(error, class_name="mt-2 text-sm text-red-700"),
            ),
            role="status",
            custom_attrs={"aria-live": "polite"},
        )
        if error is not None
        else rx.fragment(),
        role="group",
        custom_attrs={"aria-labelledby": f"{id_prefix}_heading"},
    )


def _link_item(link) -> rx.Component:
    return rx.el.li(
        rx.icon("link", class_name="mt-0.5 h-4 w-4 shrink-0 text-[#246D67]"),
        rx.el.div(
            rx.link(
                link["label"],
                href=link["url"],
                is_external=True,
                class_name="break-words text-sm font-semibold text-[#246D67] underline-offset-2 hover:underline",
            ),
            rx.el.p(
                link["url"],
                class_name="mt-0.5 break-all text-xs text-[#667078]",
            ),
            class_name="min-w-0",
        ),
        class_name="flex items-start gap-2 py-2",
    )


def links_list(links, empty_text: str = "No links.") -> rx.Component:
    """Read-only list. Shows the URL under each label so people can see
    where a link goes before opening it."""
    return rx.cond(
        links.length() > 0,
        rx.el.ul(
            rx.foreach(links, _link_item),
            class_name="list-none p-0",
        ),
        rx.el.p(empty_text, class_name="text-sm text-[#667078]"),
    )
