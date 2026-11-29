"""Item 5: links a sponsor attaches to a project (repo, demo, docs, ...).

Links are saved with the project on submit and resubmit, in the same
transaction, so a project is never left with half of its links.

Rules (checked here and again by the project_links check constraints):
- at most MAX_LINKS links per project;
- each link has a label (1-80 characters) and an http:// or https:// URL
  with a host, at most 2048 characters, with no spaces or control characters;
- the same URL can't be added twice;
- rows left completely blank in the form are ignored.
"""

from typing import TypedDict
from urllib.parse import urlsplit

from sqlalchemy import text


MAX_LINKS = 5
LABEL_MAX_CHARS = 80
URL_MAX_CHARS = 2048


class ProjectLinkRow(TypedDict):
    label: str
    url: str


def _has_control_chars(value: str) -> bool:
    return any(ord(c) < 32 or ord(c) == 127 for c in value)


def _clean_url(url: str, row: int) -> str:
    if len(url) > URL_MAX_CHARS:
        raise ValueError(
            f"Link {row}: the URL must be {URL_MAX_CHARS} characters or fewer."
        )
    if any(c.isspace() for c in url) or _has_control_chars(url):
        raise ValueError(f"Link {row}: the URL can't contain spaces.")
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        host = None
        parts = None
    if parts is None or parts.scheme.lower() not in ("http", "https") or not host:
        raise ValueError(
            f"Link {row}: enter a full web address starting with "
            "http:// or https://."
        )
    return url


def clean_links(links: list | None) -> list[ProjectLinkRow]:
    """Validate the form rows and return the links to save, in order.

    Raises ValueError with a message that names the row, e.g. "Link 2: ...".
    Row numbers count every row in the form, blank ones included, so they
    match what the sponsor sees.
    """
    if links is None:
        return []
    if not isinstance(links, (list, tuple)):
        raise ValueError("Links must be a list.")

    cleaned: list[ProjectLinkRow] = []
    seen: set[str] = set()

    for row, link in enumerate(links, start=1):
        if not isinstance(link, dict):
            raise ValueError(f"Link {row} is not valid.")
        label = link.get("label") or ""
        url = link.get("url") or ""
        if not isinstance(label, str) or not isinstance(url, str):
            raise ValueError(f"Link {row} is not valid.")

        label = label.strip()
        url = url.strip()

        if not label and not url:
            continue
        if not label:
            raise ValueError(f"Link {row}: add a label, e.g. \"GitHub repo\".")
        if not url:
            raise ValueError(f"Link {row}: add a URL.")
        if len(label) > LABEL_MAX_CHARS:
            raise ValueError(
                f"Link {row}: the label must be {LABEL_MAX_CHARS} "
                "characters or fewer."
            )
        if _has_control_chars(label):
            raise ValueError(f"Link {row}: the label contains invalid characters.")

        url = _clean_url(url, row)
        if url in seen:
            raise ValueError(f"Link {row}: this URL is already listed.")
        seen.add(url)

        cleaned.append(ProjectLinkRow(label=label, url=url))

    if len(cleaned) > MAX_LINKS:
        raise ValueError(f"Add at most {MAX_LINKS} links.")

    return cleaned


def replace_project_links(
    session, project_id: int, links: list[ProjectLinkRow]
) -> None:
    """Replace all of a project's links. Call inside the caller's transaction,
    with links already passed through clean_links."""
    session.execute(
        text("DELETE FROM public.project_links WHERE project_id = :project_id"),
        {"project_id": project_id},
    )
    if links:
        session.execute(
            text(
                "INSERT INTO public.project_links "
                "(project_id, label, url, position) "
                "VALUES (:project_id, :label, :url, :position)"
            ),
            [
                {
                    "project_id": project_id,
                    "label": link["label"],
                    "url": link["url"],
                    "position": position,
                }
                for position, link in enumerate(links)
            ],
        )


def list_project_links(conn, project_id: int) -> list[ProjectLinkRow]:
    """Read a project's links in display order. The caller checks access."""
    rows = conn.execute(
        text(
            "SELECT label, url FROM public.project_links "
            "WHERE project_id = :project_id "
            "ORDER BY position, id"
        ),
        {"project_id": project_id},
    ).all()
    return [ProjectLinkRow(label=str(r.label), url=str(r.url)) for r in rows]


# --- form helpers (used by the sponsor states) ------------------------------


def with_row_added(rows: list[ProjectLinkRow]) -> list[ProjectLinkRow]:
    if len(rows) >= MAX_LINKS:
        return list(rows)
    return [*rows, ProjectLinkRow(label="", url="")]


def with_row_removed(rows: list[ProjectLinkRow], index: int) -> list[ProjectLinkRow]:
    return [row for i, row in enumerate(rows) if i != index]


def with_row_field(
    rows: list[ProjectLinkRow], index: int, field: str, value: str
) -> list[ProjectLinkRow]:
    if field not in ("label", "url") or not 0 <= index < len(rows):
        return list(rows)
    updated = [ProjectLinkRow(label=r["label"], url=r["url"]) for r in rows]
    updated[index][field] = value
    return updated
