"""The full-update command as bash and zsh start it: the role's template rendered for a distro, with
stand-ins for every updater and only one directory of them in PATH."""

import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import jinja2
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import pick  # noqa: E402

FEDORA, DEBIAN = ("Fedora", "44"), ("Debian", "13")
INSTALLERS = pick.load_data(ROOT, *FEDORA)["ai_tools_installers"]
TOOL_UPDATES = ["claude update", "agy update", "codex update", "opencode upgrade", "herdr update"]
PLAYBOOK = "ansible-playbook site.yml --tags upstream"
REAL = ["readlink", "sort", "tail", "uname", "grep", "bash"]  # what the script itself needs


class Machine:
    """A home, a clone of ALPI and one directory of commands that only log what they are given."""

    def __init__(self, tmp_path, distro=FEDORA):
        self.home, self.bin, self.alpi, self.log = (tmp_path / n for n in ("home", "bin", "my alpi", "log"))
        for d in (self.home / ".local/bin", self.bin, self.alpi / "group_vars/all"):
            d.mkdir(parents=True)
        self.log.touch()
        for name in REAL:
            (self.bin / name).symlink_to(shutil.which(name))
        family = pick.FAMILIES[distro[0]]
        self.command("sudo", '[ "$1" = -k ] && exit ${SUDO_ASKS:-0}\nexec "$@" from-sudo', log=False)
        for name in ("apt", "dpkg-query") if family == "Debian" else ("dnf", "rpm"):
            self.command(name, "exit 1" if name in ("dpkg-query", "rpm") else "", log=name in ("apt", "dnf"))
        (self.alpi / "site.yml").touch()
        self.command("update.sh", directory=self.alpi)

        env = jinja2.Environment(trim_blocks=True, keep_trailing_newline=True, undefined=jinja2.StrictUndefined)
        env.filters["quote"] = shlex.quote
        template = (ROOT / "roles/full_update/templates/full-update.j2").read_text()
        self.script = self.bin / "full-update"
        self.script.write_text(env.from_string(template).render(
            ai_tools_installers=INSTALLERS, playbook_dir=str(self.alpi), ansible_facts={"os_family": family}))
        self.script.chmod(0o755)

    def command(self, name, body="", log=True, directory=None):
        path = (directory or self.bin) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        logged = f'echo "{name} $*" >> "{self.log}"\n' if log else ""
        path.write_text(f"#!/bin/bash\n{logged}{body}\n")
        path.chmod(0o755)
        return path

    def npm(self, prefix):
        self.command("npm", f'[ "$1 $2" = "prefix -g" ] && {{ echo "{prefix}"; exit; }}\n'
                            f'echo "npm $*" >> "{self.log}"', log=False)

    def installer(self, name, body=""):
        """The tool where its own installer puts it, linked in ~/.local/bin."""
        own = next(i["own"] for i in INSTALLERS if i["bin"] == name)
        path = self.command(name, body, directory=self.home / own.replace("*", "1.0") if "*" in own
                            else (self.home / own).parent)
        link = self.home / ".local/bin" / name
        if not link.exists():
            link.symlink_to(path)

    def run(self, *args, shell="bash", **env):
        if not shutil.which(shell):
            pytest.skip(f"no {shell}")
        r = subprocess.run([shutil.which(shell), "-c", shlex.join(["full-update", *args])], text=True,
                           env={"PATH": str(self.bin), "HOME": str(self.home), **env}, capture_output=True,
                           stdin=subprocess.DEVNULL, timeout=60)
        self.rc, self.out = r.returncode, r.stdout + r.stderr
        return self.log.read_text().splitlines()

    def summary(self, label):
        lines = [line for line in self.out.split("==> Summary\n")[1].splitlines() if line.startswith(label)]
        return lines[0].split(":", 1)[1].strip() if lines else None


@pytest.mark.parametrize("shell", ["bash", "zsh"])
def test_the_system_then_the_managers_then_each_tools_own_command_then_alpi(tmp_path, shell):
    m = Machine(tmp_path)
    m.npm(tmp_path)
    for name in ("flatpak", "pipx", "uv", "ansible-playbook"):
        m.command(name)
    for item in INSTALLERS:
        m.installer(item["bin"])
    ran = m.run(shell=shell)
    assert ran == ["dnf upgrade --refresh -y from-sudo", "flatpak update -y", "npm update -g", "pipx upgrade-all",
                   "uv tool upgrade --all", *TOOL_UPDATES, PLAYBOOK, "update.sh check", "dnf needs-restarting -r"]
    assert m.rc == 0, m.out
    assert m.summary("Updated") == ("System (dnf), flatpak, npm, pipx, uv, claude, agy, codex, opencode, herdr, "
                                    "ALPI's programs")
    assert m.summary("Not updated") is None and m.summary("Failed") is None


def test_apt_and_its_reboot_signals(tmp_path):
    m = Machine(tmp_path, DEBIAN)
    m.command("ansible-playbook")
    assert m.run() == ["apt update from-sudo", "apt full-upgrade -y from-sudo", PLAYBOOK, "update.sh check"]
    assert m.rc == 0 and "eboot needed" in m.out


def test_what_is_not_installed_is_not_mentioned(tmp_path):
    m = Machine(tmp_path)
    m.command("ansible-playbook")
    m.run()
    assert m.summary("Updated") == "System (dnf), ALPI's programs"
    assert "claude" not in m.out and "flatpak" not in m.out


def test_a_failure_does_not_stop_the_rest_and_is_reported(tmp_path):
    m = Machine(tmp_path)
    m.command("ansible-playbook")
    m.command("flatpak", "exit 3")
    m.installer("claude", "exit 1")
    m.installer("agy")
    assert m.run()[1:5] == ["flatpak update -y", "claude update", "agy update", PLAYBOOK]
    assert m.rc == 1 and m.summary("Failed") == "flatpak, claude"
    assert m.summary("Updated") == "System (dnf), agy, ALPI's programs"


def test_npm_uses_sudo_when_its_packages_are_the_systems(tmp_path):
    m = Machine(tmp_path)
    m.npm(tmp_path / "not-the-users")
    assert "npm update -g from-sudo" in m.run()


def test_a_tool_from_a_manager_is_left_to_it(tmp_path):
    m = Machine(tmp_path)
    m.npm(tmp_path / "npm")
    m.command("uv")
    m.command("pipx")
    where = {"codex": tmp_path / "npm/lib/node_modules/codex", "claude": m.home / ".local/share/uv/tools/x/bin",
             "opencode": m.home / ".local/share/pipx/venvs/x/bin"}
    for name, directory in where.items():
        (m.home / ".local/bin" / name).symlink_to(m.command(name, directory=directory))
    m.command("rpm", '[ "$2" = "$(readlink -f "%s")" ]' % m.command("herdr"), log=False)
    ran = m.run()
    assert not [r for r in ran if r in TOOL_UPDATES]
    assert m.summary("By its manager") == "claude (uv), codex (npm), opencode (pipx), herdr (dnf)"


def test_a_copy_of_unknown_origin_is_only_listed(tmp_path):
    m = Machine(tmp_path)
    # in another tool's node_modules, not npm's own directory
    m.npm(tmp_path / "npm")
    (m.home / ".local/bin/codex").symlink_to(m.command("codex", directory=m.home / ".bun/node_modules/codex"))
    assert "codex update" not in m.run()
    assert m.summary("Not updated").startswith(f"codex ({m.home}/.local/bin/codex: ")


def test_alpis_programs_need_the_clone_and_ansible(tmp_path):
    m = Machine(tmp_path)
    assert "update.sh check" in m.run()
    assert "ansible-playbook not found" in m.summary("Not updated") and m.rc == 0
    m.command("ansible-playbook")
    m.alpi.rename(tmp_path / "moved")
    m.log.write_text("")
    assert m.run() == ["dnf upgrade --refresh -y from-sudo", "dnf needs-restarting -r"]
    assert f"no ALPI in {m.alpi}" in m.summary("Not updated") and m.rc == 0


@pytest.mark.parametrize("said, shown", [
    ("\\033[1;34m==>\\033[0m ALPI is up to date: main (abc1234), not a release.\\n      More.",
     "up to date: main (abc1234), not a release."),
    ("WARNING: ALPI has something newer: release v9. This clone is at: release v8 (abc1234).\\n      To get it: x",
     "something newer: release v9. This clone is at: release v8 (abc1234)."),
    ("WARNING: Could not check for a newer ALPI.", "could not check for a newer version"),
])
def test_the_summary_says_where_alpis_clone_is(tmp_path, said, shown):
    m = Machine(tmp_path)
    m.command("ansible-playbook")
    m.command("update.sh", f"printf '{said}\\n'", directory=m.alpi)
    m.run()
    assert m.summary("ALPI") == shown and m.rc == 0
    assert "More." in m.out or "More." not in said


def test_the_vaults_password_is_asked_only_with_a_vault(tmp_path):
    m = Machine(tmp_path)
    m.command("ansible-playbook", f'echo "$ANSIBLE_BECOME_ASK_PASS" >> "{m.log}"')
    (m.alpi / "group_vars/all/secrets.yml").write_text("$ANSIBLE_VAULT;1.1;AES256\n")
    ran = m.run()
    # no terminal: Ansible is told not to ask for sudo's password
    assert ran[1:3] == [f"{PLAYBOOK} --ask-vault-pass", "False"]


def test_alpis_programs_show_only_what_changes(tmp_path):
    m = Machine(tmp_path)
    m.command("ansible-playbook", f'echo "$ANSIBLE_DISPLAY_OK_HOSTS $ANSIBLE_DISPLAY_SKIPPED_HOSTS $ANSIBLE_DISPLAY_INCLUDED_HOSTS" >> "{m.log}"')
    assert m.run()[1:3] == [PLAYBOOK, "False False False"]


def test_an_argument_or_sudo_updates_nothing(tmp_path):
    m = Machine(tmp_path)
    assert m.run("--help") == [] and m.rc == 0 and "Usage" in m.out
    assert m.run("--nope") == [] and m.rc == 2


def test_every_installer_says_how_its_tool_is_updated():
    for item in INSTALLERS:
        assert item["update_cmd"].split()[0] == item["bin"], item
        assert item["own"] and not item["own"].startswith(("/", "~")), item
        assert "path" not in item or item["path"] == item["own"], item
    features = set(pick.load_data(ROOT, *FEDORA)["features_default"])
    assert {i["feature"] for i in INSTALLERS} <= features


@pytest.mark.skipif(not shutil.which("shellcheck"), reason="no shellcheck")
@pytest.mark.parametrize("distro", [FEDORA, DEBIAN])
def test_shellcheck(tmp_path, distro):
    r = subprocess.run(["shellcheck", "-S", "warning", str(Machine(tmp_path, distro).script)], text=True, capture_output=True,
                       env=os.environ)
    assert r.returncode == 0, r.stdout
