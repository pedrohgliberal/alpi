"""Rules every task of the roles follows, read from their YAML."""

import re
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


def test_task_names_render_when_the_task_is_skipped():
    """A name is rendered even for a skipped task, where a variable of the block (_name) may not exist or be
    empty: without a default, Ansible prints a template error (issue #28). Blocks' names are not shown."""
    bad = []
    for path in sorted([*ROOT.glob("roles/*/*/*.yml"), *ROOT.glob("tasks/*.yml")]):
        content = yaml.safe_load(path.read_text())
        for task in tasks_in(content if isinstance(content, list) else []):
            if "block" in task:
                continue
            for expression in re.findall(r"{{(.*?)}}", str(task.get("name", ""))):
                if re.match(r"\s*_", expression) and "default(" not in expression:
                    bad.append(f"{path.relative_to(ROOT)}: {task['name']}")
    assert not bad, bad


def test_an_unreachable_forge_is_a_warning():
    """full-update hides 'ok' results, a debug's message with them; a warning still shows."""
    notes = [(path.name, task["ansible.builtin.debug"]["msg"])
             for path in sorted((ROOT / "roles/upstream/tasks").glob("*.yml"))
             for task in tasks_in(yaml.safe_load(path.read_text()))
             if "Could not query" in str(task.get("ansible.builtin.debug", ""))]
    assert len(notes) == 4 and all("| alpi_warning }}" in msg for _, msg in notes), notes
