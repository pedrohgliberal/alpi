"""Rules every task of the roles follows, read from their YAML."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def tasks_in(items):
    for task in items or []:
        yield task
        for part in ("block", "rescue", "always"):
            yield from tasks_in(task.get(part))


def test_every_download_waits_and_retries():
    """One attempt with get_url's default 10 s stops the playbook at a short stall (issue #31)."""
    seen, bad = 0, []
    for path in sorted(ROOT.glob("roles/*/*/*.yml")):
        content = yaml.safe_load(path.read_text())
        for task in tasks_in(content if isinstance(content, list) else []):
            module = task.get("ansible.builtin.get_url") or task.get("get_url")
            if module:
                seen += 1
                if module.get("timeout", 10) < 60 or task.get("retries", 0) < 3 or "until" not in task:
                    bad.append(f"{path.relative_to(ROOT)}: {task.get('name')}")
    assert seen >= 7 and not bad, bad
