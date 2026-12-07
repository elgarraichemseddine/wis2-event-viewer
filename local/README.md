# Local, per-GISC files (mounted read-only into the containers at /app/local)

- `jira_assignees.json`: copy of `config/jira_assignees.example.json` with the
  Jira usernames of **your** Jira (optional; without it the example is used).
- `branding/`: your logo(s). Set `ORG_LOGO=<file name>` in `.env`.

Nothing in this folder except this README is committed to git.
