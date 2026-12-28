"""Unit tests for update.sh, against throwaway git repositories (an 'origin' and a clone of it)
in tmp_path. Nothing touches the real clone."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True,
                          text=True).stdout.strip()


def commit(repo, message):
    (repo / "log.txt").open("a").write(message + "\n")
    git(repo, "add", "log.txt")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repos(tmp_path):
    """(origin, clone): origin has the project's markers, update.sh and one commit on main."""
    origin = tmp_path / "origin"
    origin.mkdir()
    git(origin, "init", "-q", "-b", "main")
    (origin / "site.yml").write_text("---\n")
    (origin / "group_vars" / "all").mkdir(parents=True)
    (origin / "group_vars" / "all" / ".keep").write_text("")
    (origin / ".gitignore").write_text("host_vars/\n")
    shutil.copy(ROOT / "update.sh", origin / "update.sh")
    git(origin, "add", ".")
    commit(origin, "first")
    clone = tmp_path / "clone"
    git(tmp_path, "clone", "-q", str(origin), str(clone))
    return origin, clone


def update(clone, *args):
    return subprocess.run(["./update.sh", *args], cwd=clone, capture_output=True, text=True,
                          env={**os.environ, "LC_ALL": "C"})


def test_goes_to_the_newest_release_by_version(repos):
    origin, clone = repos
    tagged = {}
    for tag in ("v1.2.0", "v1.10.0", "v1.9.0"):
        tagged[tag] = commit(origin, tag)
        git(origin, "tag", tag)
    commit(origin, "after the last release")
    r = update(clone)
    assert r.returncode == 0, r.stderr
    assert git(clone, "rev-parse", "HEAD") == tagged["v1.10.0"]
    assert "On release v1.10.0" in r.stdout


def test_main_follows_the_latest_commit_and_comes_back_from_a_release(repos):
    origin, clone = repos
    commit(origin, "release")
    git(origin, "tag", "v1.0.0")
    head = commit(origin, "newer")
    assert update(clone).returncode == 0
    r = update(clone, "main")
    assert r.returncode == 0, r.stderr
    assert git(clone, "rev-parse", "HEAD") == head
    assert git(clone, "branch", "--show-current") == "main"


def test_settings_survive_the_switch(repos):
    origin, clone = repos
    commit(origin, "release")
    git(origin, "tag", "v1.0.0")
    settings = clone / "host_vars" / "127.0.0.1" / "custom.yml"
    settings.parent.mkdir(parents=True)
    settings.write_text("packages_add: [gimp]\n")
    assert update(clone).returncode == 0
    assert update(clone, "main").returncode == 0
    assert settings.read_text() == "packages_add: [gimp]\n"


def test_without_a_release_it_says_to_use_main(repos):
    _, clone = repos
    r = update(clone)
    assert r.returncode == 1
    assert "No release yet" in r.stdout


def test_rejects_an_unknown_argument(repos):
    _, clone = repos
    r = update(clone, "prod")
    assert r.returncode == 1
    assert "Usage" in r.stdout


def test_check_on_a_release_says_when_a_newer_one_is_out_and_changes_nothing(repos):
    origin, clone = repos
    git(origin, "tag", "v1.9.0")
    assert update(clone).returncode == 0
    commit(origin, "not released")
    r = update(clone, "check")
    assert r.returncode == 0 and "ALPI is up to date: release v1.9.0" in r.stdout
    commit(origin, "released")
    git(origin, "-c", "user.name=t", "-c", "user.email=t@example.com", "tag", "-a", "-m", "x", "v1.10.0")
    before = git(clone, "show-ref", "--head")
    r = update(clone, "check")
    assert r.returncode == 0 and "WARNING" in r.stdout and "something newer: release v1.10.0" in r.stdout
    assert git(clone, "show-ref", "--head") == before
    assert update(clone).returncode == 0
    assert "ALPI is up to date: release v1.10.0" in update(clone, "check").stdout


def test_check_on_main_follows_main(repos):
    origin, clone = repos
    git(origin, "tag", "v1.0.0")
    assert "ALPI is up to date" in update(clone, "check").stdout
    commit(origin, "newer")
    r = update(clone, "check")
    assert "new commits on main" in r.stdout and "./update.sh main" in r.stdout
    commit(clone, "mine")
    assert update(clone, "check").returncode == 0


def test_check_offline_is_a_warning(repos, tmp_path):
    _, clone = repos
    git(clone, "remote", "set-url", "origin", str(tmp_path / "missing"))
    r = update(clone, "check")
    assert r.returncode == 0 and "Could not check" in r.stdout and "git says:" in r.stdout


def test_lists_the_new_commits_then_says_up_to_date(repos):
    origin, clone = repos
    commit(origin, r"fix: a \n backslash")
    git(origin, "tag", "v1.0.0")
    r = update(clone)
    assert "New commits in this update: 1" in r.stdout
    assert r"fix: a \n backslash" in r.stdout
    assert "Already up to date" in update(clone).stdout


def test_a_long_list_of_commits_is_cut(repos):
    origin, clone = repos
    for i in range(23):
        commit(origin, f"change {i}")
    r = update(clone, "main")
    assert "New commits in this update: 23" in r.stdout
    assert "change 22" in r.stdout and "change 2\n" not in r.stdout
    assert "... and 3 more" in r.stdout


def test_going_back_from_main_to_a_release_is_said(repos):
    origin, clone = repos
    git(origin, "tag", "v1.0.0")
    commit(origin, "newer")
    assert update(clone, "main").returncode == 0
    r = update(clone)
    assert r.returncode == 0, r.stderr
    assert "went back to an older version: 1 commit(s)" in r.stdout


def test_next_step_depends_on_whether_the_machine_is_set_up(repos):
    origin, clone = repos
    git(origin, "tag", "v1.0.0")
    r = update(clone)
    assert "./bootstrap.sh" in r.stdout and "ansible-playbook" not in r.stdout
    settings = clone / "host_vars" / "127.0.0.1" / "bootstrap.yml"
    settings.parent.mkdir(parents=True)
    settings.write_text("---\n")
    r = update(clone)
    assert "ansible-playbook site.yml -K" in r.stdout and "./bootstrap.sh" not in r.stdout


def test_a_failed_download_is_explained(repos, tmp_path):
    _, clone = repos
    git(clone, "remote", "set-url", "origin", str(tmp_path / "missing"))
    r = update(clone)
    assert r.returncode == 1
    assert "Could not download" in r.stdout and "Nothing changed" in r.stdout
    assert "does not appear to be a git repository" in r.stdout
    assert "--force" not in r.stdout


@pytest.fixture
def moved_tag(repos):
    """v1.0.0 points to another commit in origin than in the clone; origin's main is ahead."""
    origin, clone = repos
    git(origin, "tag", "v1.0.0")
    git(clone, "fetch", "-q", "--tags")
    commit(origin, "newer")
    git(origin, "tag", "-f", "v1.0.0")
    return origin, clone


def test_a_moved_tag_is_a_warning_and_main_is_updated(moved_tag):
    """git fetch --quiet fails without a word here (issue #8)."""
    origin, clone = moved_tag
    r = update(clone, "main")
    assert r.returncode == 0, r.stdout
    assert "WARNING" in r.stdout and "ERROR" not in r.stdout
    assert "were kept:\n      v1.0.0\n" in r.stdout
    assert git(clone, "rev-parse", "HEAD") == git(origin, "rev-parse", "main")


def test_a_moved_tag_does_not_hold_back_a_newer_release(moved_tag):
    origin, clone = moved_tag
    newest = commit(origin, "next")
    git(origin, "tag", "v1.1.0")
    r = update(clone)
    assert r.returncode == 0, r.stdout
    assert "were kept:" in r.stdout and "On release v1.1.0" in r.stdout
    assert git(clone, "rev-parse", "HEAD") == newest


def test_a_moved_tag_does_not_hold_back_a_release_of_a_known_commit(moved_tag):
    """The release is tagged after the clone already had its commit: nothing else to download."""
    origin, clone = moved_tag
    git(clone, "fetch", "-q", "--no-tags", "origin")
    git(origin, "tag", "v1.1.0")
    r = update(clone)
    assert r.returncode == 0 and "On release v1.1.0" in r.stdout


def test_a_moved_newest_release_is_kept_until_the_command_shown_is_run(moved_tag):
    origin, clone = moved_tag
    kept = git(clone, "rev-parse", "v1.0.0")
    r = update(clone)
    assert r.returncode == 0, r.stdout
    assert "git fetch --tags --force origin" in r.stdout
    assert git(clone, "rev-parse", "HEAD") == kept
    git(clone, "fetch", "--tags", "--force", "origin")
    r = update(clone)
    assert r.returncode == 0 and "WARNING" not in r.stdout
    assert git(clone, "rev-parse", "HEAD") == git(origin, "rev-parse", "v1.0.0")


def test_a_moved_tag_does_not_hide_another_failure(moved_tag):
    """origin/main cannot be written (its lock is taken): an error, besides the tag."""
    _, clone = moved_tag
    (clone / ".git" / "refs" / "remotes" / "origin" / "main.lock").write_text("")
    r = update(clone, "main")
    assert r.returncode == 1
    assert "Could not download" in r.stdout
    assert "origin/main" in r.stdout.split("git says:")[1]


def test_a_silent_git_failure_gives_the_exit_status(repos, tmp_path):
    _, clone = repos
    shim = tmp_path / "bin" / "git"
    shim.parent.mkdir()
    shim.write_text(f'#!/bin/bash\n[ "$1" = fetch ] && exit 7\nexec {shutil.which("git")} "$@"\n')
    shim.chmod(0o755)
    r = subprocess.run(["./update.sh"], cwd=clone, capture_output=True, text=True,
                       env={**os.environ, "LC_ALL": "C", "PATH": f"{shim.parent}:{os.environ['PATH']}"})
    assert r.returncode == 1
    assert "git gave no reason (exit status 7)" in r.stdout


def test_a_main_with_its_own_commits_is_explained(repos):
    origin, clone = repos
    mine = commit(clone, "mine")
    commit(origin, "theirs")
    r = update(clone, "main")
    assert r.returncode == 1
    assert "Could not switch to the latest commit of main" in r.stdout
    assert "Not possible to fast-forward" in r.stdout
    assert git(clone, "rev-parse", "HEAD") == mine


def test_a_clashing_local_change_is_explained_and_kept(repos):
    origin, clone = repos
    commit(origin, "release")
    git(origin, "tag", "v1.0.0")
    before = git(clone, "rev-parse", "HEAD")
    (clone / "log.txt").write_text("mine\n")
    r = update(clone)
    assert r.returncode == 1
    assert "Could not switch to release v1.0.0" in r.stdout and "git stash" in r.stdout
    assert "log.txt" in r.stdout.split("git says:")[1]
    assert git(clone, "rev-parse", "HEAD") == before
    assert (clone / "log.txt").read_text() == "mine\n"
