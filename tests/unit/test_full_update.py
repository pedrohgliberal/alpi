"""The full-update alias as a shell runs it: stand-ins for every updater, one directory as PATH."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import pick  # noqa: E402

UPDATES = ["flatpak update -y", "npm update -g", "pipx upgrade-all", "uv tool upgrade --all", "claude update",
           "agy update", "codex update", "opencode upgrade", "herdr update"]


def run(tmp_path, commands, own_prefix=True, shell="bash", distro=("Fedora", "44"), failing=()):
    """The commands full-update runs, in order, with only these commands in PATH."""
    if not shutil.which(shell):
        pytest.skip(f"no {shell}")
    bindir, log = tmp_path / "bin", tmp_path / "log"
    bindir.mkdir()
    prefix = tmp_path if own_prefix else tmp_path / "not-the-users"
    for name in commands:
        body = f'[ "$1 $2" = "prefix -g" ] && {{ echo "{prefix}"; exit; }}\n' if name == "npm" else ""
        last = f'"{bindir}/$1" "${{@:2}}" from-sudo' if name == "sudo" else f'echo "{name} $*" >> "{log}"'
        end = "\nexit 1" if name in failing else ""
        (bindir / name).write_text(f"#!/bin/bash\n{body}{last}{end}\n")
        (bindir / name).chmod(0o755)
    data = pick.load_data(ROOT, *distro)
    alias = {**data.get("zsh_aliases_family", {}), **data.get("zsh_aliases_os", {})}["full-update"]["cmd"]
    # not this clone's update.sh, which would ask GitHub
    cmd = pick.show_command(alias, {**data, "zsh_full_update_alpi": "alpi-check; "})
    subprocess.run([shutil.which(shell), "-c", cmd], env={"PATH": str(bindir)}, capture_output=True, timeout=30)
    return log.read_text().splitlines()


ALL = [u.split()[0] for u in UPDATES] + ["sudo", "dnf", "alpi-check"]


@pytest.mark.parametrize("shell", ["bash", "zsh"])
def test_every_updater_runs_then_the_system_then_alpis_check(tmp_path, shell):
    assert run(tmp_path, ALL, shell=shell) == [
        *UPDATES, "dnf upgrade --refresh -y from-sudo", "alpi-check ", "dnf needs-restarting"]


def test_npm_uses_sudo_when_its_packages_are_the_systems(tmp_path):
    assert run(tmp_path, ["npm", "sudo", "dnf"], own_prefix=False)[0] == "npm update -g from-sudo"


def test_missing_and_failing_updaters_do_not_stop_the_rest(tmp_path):
    assert run(tmp_path, ["claude", "agy", "sudo", "dnf", "alpi-check"], failing=["claude"]) == [
        "claude update", "agy update", "dnf upgrade --refresh -y from-sudo", "alpi-check ", "dnf needs-restarting"]


def test_apts_full_update_runs_alpis_check_too(tmp_path):
    ran = run(tmp_path, ["sudo", "apt", "alpi-check"], distro=("Debian", "13"))
    assert ran == ["apt update from-sudo", "apt full-upgrade -y from-sudo", "alpi-check "]
