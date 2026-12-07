import json
import logging
import os
from pathlib import Path

import requests


logger = logging.getLogger("WIS2_Jira")


def is_configured():
    return all(
        os.environ.get(key)
        for key in (
            "JIRA_URL",
            "JIRA_PROJECT_KEY",
            "JIRA_API_TOKEN",
        )
    )


def _build_headers():
    return {
        "Authorization": f"Bearer {os.environ['JIRA_API_TOKEN']}",
        "Content-Type": "application/json",
    }


def build_summary(Event):
    display = (Event.display_title or "").strip()
    title = (Event.title or "").strip()

    if display and title and display != title:
        return f"{display} | {title}"

    return display or title or "Untitled Event"


def _default_assignees_path():
    base = Path(__file__).resolve().parent.parent
    return base / "config" / "jira_assignees.json"


def load_gisc_assignees(path=None):
    """Load the Jira assignee directory (GISC name -> {username, email}).

    The file is deployment-specific: Jira usernames only exist in each GISC's
    own Jira instance. Path comes from ``JIRA_ASSIGNEES_FILE`` (default
    ``config/jira_assignees.json``, then ``config/jira_assignees.example.json``
    which lists the GISC support e-mails without usernames).
    A missing or invalid file yields an empty directory (the Jira button still
    works, just without the assignee shortcut list).
    """
    if path is None and not os.environ.get("JIRA_ASSIGNEES_FILE"):
        path = _default_assignees_path()
        if not path.exists():
            # No deployment file yet: fall back to the shared example, which
            # carries the public GISC support e-mails but no Jira usernames.
            path = path.with_name("jira_assignees.example.json")
    path = Path(path or os.environ["JIRA_ASSIGNEES_FILE"])
    if not path.exists():
        logger.info("Jira assignee file not found (%s); assignee list is empty.", path)
        return {}
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as e:
        logger.warning("Could not read Jira assignee file %s: %s", path, e)
        return {}
    if not isinstance(data, dict):
        logger.warning("Jira assignee file %s must contain a JSON object.", path)
        return {}
    return {
        str(name): {
            "username": str((info or {}).get("username") or ""),
            "email": str((info or {}).get("email") or ""),
        }
        for name, info in data.items()
        if isinstance(info, dict)
    }


GISC_TO_ASSIGNEE = load_gisc_assignees()


def priority_for_severity(severity):
    sev = (severity or "").upper()
    if sev == "CRITICAL":
        return "High"
    if sev == "ERROR":
        return "Medium"
    return "Low"


def create_jira_ticket(summary, description, assignee_username=None, priority=None):
    """POST a new issue to Jira. Returns (key, error)."""

    if not is_configured():
        return None, (
            "Jira is not configured "
            "(set JIRA_URL, JIRA_PROJECT_KEY, JIRA_API_TOKEN in .env)"
        )

    url = f"{os.environ['JIRA_URL'].rstrip('/')}/rest/api/2/issue"

    payload = {
        "fields": {
            "project": {
                "key": os.environ["JIRA_PROJECT_KEY"],
            },
            "issuetype": {
                "name": os.environ.get("JIRA_ISSUE_TYPE", "Incident"),
            },
            "summary": summary,
            "description": description,
        }
    }

    # Optional per-deployment custom field (e.g. the GISC's country).
    country_field = (os.environ.get("JIRA_COUNTRY_FIELD_ID") or "").strip()
    country_value = (os.environ.get("JIRA_COUNTRY_FIELD_VALUE") or "").strip()
    if country_field and country_value:
        payload["fields"][country_field] = country_value

    if assignee_username:
        payload["fields"]["assignee"] = {"name": assignee_username}
    if priority:
        payload["fields"]["priority"] = {"name": priority}

    try:
        response = requests.post(
            url,
            headers=_build_headers(),
            json=payload,
            timeout=15,
            verify=True,
        )
    except requests.RequestException as e:
        logger.warning("Jira request failed: %s", e)
        return None, str(e)

    if response.status_code == 201:
        try:
            key = response.json().get("key")
        except ValueError:
            key = None

        return key, None

    logger.warning(
        "Jira returned %s: %s",
        response.status_code,
        response.text,
    )

    return None, response.text