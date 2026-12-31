"""Unit tests for pick.py (the package picker), with the repository's real data and a fake
/etc/os-release. Nothing reads the host's system."""

import importlib.util
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("alpi_pick", ROOT / "pick.py")
pick = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pick)
filters = pick._load_filters(ROOT)

OS_RELEASE = {
    "fedora": 'ID=fedora\nVERSION_ID=44\nPRETTY_NAME="Fedora Linux 44"\n',
    "el10": 'ID="almalinux"\nVERSION_ID="10.0"\nPRETTY_NAME="AlmaLinux 10.0"\n',
    "debian": 'ID=debian\nVERSION_ID="13"\nPRETTY_NAME="Debian GNU/Linux 13"\n',
    "ubuntu": 'ID=ubuntu\nVERSION_ID="26.04"\nPRETTY_NAME="Ubuntu 26.04 LTS"\n',
    "arch": 'ID=arch\nPRETTY_NAME="Arch Linux"\n',
}


def real_choices(distro, major, des=()):
    data = pick.load_data(ROOT, distro, major)
    return data, pick.choices(data, set(des), filters)


def ids(items):
    return [c.id for c in items]


# --- What is listed -------------------------------------------------------------------------


def test_fedora_lists_everything_but_hardware_and_feature_packages():
    data, (features, packages) = real_choices("Fedora", "45")
    assert ids(features) == ["steam", "clamav", "virtualbox", "claude_code", "antigravity_cli",
                             "antigravity_ide", "codex_cli", "opencode_cli", "herdr", "mcp_context7", "mcp_chrome_devtools",
                             "mcp_zotero", "mcp_blender", "full_update", "dns"]
    assert [c.id for c in features if not c.default] == ["codex_cli", "opencode_cli", "herdr", "mcp_context7",
                                                             "mcp_chrome_devtools", "mcp_zotero", "mcp_blender", "dns"]
    owned = {i for v in data["feature_packages"].values() for i in v}
    assert not owned & set(ids(packages))
    assert {"vim", "chkrootkit", "multimedia", "telegram"} <= set(ids(packages))


def test_features_without_packages_are_listed_with_their_description():
    # The AI tools install no catalog packages: listed everywhere, labelled from
    # picker_descriptions like the rest
    for distro, major in (("Fedora", "44"), ("AlmaLinux", "10")):
        data, (features, _) = real_choices(distro, major)
        labels = {c.id: c.label for c in features}
        for name in ("claude_code", "antigravity_cli", "antigravity_ide", "codex_cli", "opencode_cli", "herdr", "clamav"):
            assert labels[name] == data["picker_descriptions"][name]


def test_el10_hides_unavailable_ids_and_empty_features():
    _, (features, packages) = real_choices("AlmaLinux", "10")
    assert "steam" not in ids(features)
    assert not {"chkrootkit", "unhide", "argyllcms", "multimedia"} & set(ids(packages))
    rows = {c.id: (c.label, c.detail) for c in packages}
    # Not packaged for EL, installed from Flathub or upstream instead: listed, the source in the detail
    assert rows["google-roboto-fonts"] == ("Roboto font", "upstream roboto")
    assert rows["telegram"] == ("Telegram messaging", "flatpak org.telegram.desktop")
    assert rows["vim"] == ("Vim editor", "vim-enhanced")


@pytest.mark.parametrize("distro, major", [("Fedora", "44"), ("AlmaLinux", "10"), ("Debian", "13"), ("Ubuntu", "26")])
def test_forge_clis_come_from_upstream_everywhere(distro, major):
    _, (_, packages) = real_choices(distro, major)
    rows = {c.id: (c.detail, c.default) for c in packages}
    assert rows["tea"] == ("upstream tea", True)
    assert rows["forgejo-cli"] == ("upstream forgejo-cli", True)


@pytest.mark.parametrize("distro, major", [("Fedora", "44"), ("Fedora", "45"), ("AlmaLinux", "10"),
                                           ("Debian", "13"), ("Ubuntu", "24"), ("Ubuntu", "26")])
def test_terminal_icons_by_default_zellij_and_colab_optional(distro, major):
    _, (_, packages) = real_choices(distro, major)
    rows = {c.id: (c.detail, c.default) for c in packages}
    assert rows["nerd-fonts-symbols"] == ("upstream nerd-fonts-symbols", True)
    assert rows["zellij"] == ("upstream zellij", False)
    assert rows["osv-scanner"] == ("upstream osv-scanner", False)
    assert rows["google-colab-cli"] == ("pipx google-colab-cli", False)


@pytest.mark.parametrize("distro, major", [("Fedora", "44"), ("Fedora", "45"), ("AlmaLinux", "10"),
                                           ("Debian", "13"), ("Ubuntu", "24"), ("Ubuntu", "26")])
def test_blender_optional_from_flathub_everywhere(distro, major):
    _, (_, packages) = real_choices(distro, major)
    blender = next(c for c in packages if c.id == "blender")
    assert (blender.detail, blender.default) == ("flatpak org.blender.Blender", False)


@pytest.mark.parametrize("distro, major", [("Fedora", "44"), ("Fedora", "45"), ("AlmaLinux", "10"),
                                           ("Debian", "13"), ("Ubuntu", "24"), ("Ubuntu", "26")])
def test_temurin_optional_everywhere(distro, major):
    _, (_, packages) = real_choices(distro, major)
    jdk = next(c for c in packages if c.id == "temurin-jdk")
    assert (jdk.detail, jdk.default) == ("temurin-25-jdk", False)


def test_mcp_servers_chrome_devtools_hidden_on_ubuntu_2404():
    # Its Node.js 18 is too old for chrome-devtools-mcp
    for distro, major, chrome in (("Fedora", "45", True), ("AlmaLinux", "10", True), ("Debian", "13", True),
                                  ("Ubuntu", "26", True), ("Ubuntu", "24", False)):
        _, (features, _) = real_choices(distro, major)
        names = [n for n in ids(features) if n.startswith("mcp_")]
        assert names == ["mcp_context7"] + ["mcp_chrome_devtools"] * chrome + ["mcp_zotero", "mcp_blender"]


@pytest.mark.parametrize("distro, major, kicad", [
    ("Fedora", "44", "kicad, kicad-doc"), ("Fedora", "45", "kicad, kicad-doc"), ("AlmaLinux", "10", "flatpak org.kicad.KiCad"),
    ("Debian", "13", "flatpak org.kicad.KiCad"), ("Ubuntu", "24", "flatpak org.kicad.KiCad"),
    ("Ubuntu", "26", "flatpak org.kicad.KiCad")])
def test_pcb_design_apps_optional(distro, major, kicad):
    _, (_, packages) = real_choices(distro, major)
    rows = {c.id: (c.detail, c.default) for c in packages}
    assert rows["kicad"] == (kicad, False)
    # Only Fedora splits the 3D models off
    assert rows.get("kicad-packages3d") == (("kicad-packages3d", False) if distro == "Fedora" else None)
    assert rows["protoflow"] == ("upstream protoflow", False)


@pytest.mark.parametrize("xdg, shown, hidden", [
    ("KDE", "ktorrent", "gnome-tweaks"),
    ("ubuntu:GNOME", "gnome-tweaks", "ktorrent"),
    ("", None, "ktorrent"),
])
def test_only_the_running_desktop_is_listed(xdg, shown, hidden):
    _, (_, packages) = real_choices("Fedora", "44", pick.desktops(xdg))
    if shown:
        assert next(c for c in packages if c.id == shown).default
    assert hidden not in ids(packages)


def test_defaults_match_the_playbook_lists():
    data, (_, packages) = real_choices("Fedora", "44", {"kde"})
    expected = set(data["packages_base"] + data["packages_os"] + data["packages_kde"])
    assert {c.id for c in packages if c.default} == expected


def test_an_id_without_a_description_lists_its_packages():
    data = {"alpi_catalog": {"gimp": {"all": "gimp"}}, "alpi_catalog_keys": ["all"]}
    _, packages = pick.choices(data, set(), filters)
    assert (packages[0].label, packages[0].detail) == ("gimp", "")


# --- zsh aliases ----------------------------------------------------------------------------


@pytest.mark.parametrize("distro, major", [("Fedora", "44"), ("AlmaLinux", "10")])
def test_zsh_aliases_are_listed_with_their_commands_rendered(distro, major):
    data = pick.load_data(ROOT, distro, major)
    zsh = {c.id: c for c in pick.zsh_choices(data)}
    assert all(c.default for c in zsh.values())
    assert zsh["lls"].label == "Long listing, folders first (root too)"
    assert zsh["agycli"].label == "Antigravity CLI in ~/wks (needs antigravity_cli)"
    # the cedilla flag only with the workaround on, which the picker cannot know: off
    assert zsh["antigravity-ide"].detail == '"~/wks/tools/antigravity/antigravity"'
    assert zsh["nvidia-run"].detail == data["nvidia_prime_env"]
    # noir's LUKS disk, a choice like any other alias
    uuid = data["thevoid_uuid"]
    assert zsh["open-thevoid"].detail == (f"udisksctl unlock -b /dev/disk/by-uuid/{uuid} && "
                                          f"udisksctl mount -b /dev/mapper/luks-{uuid}")
    assert zsh["close-thevoid"].label == "Unmount and lock thevoid (noir's LUKS disk)"
    assert not any("{" in c.detail or "<" in c.detail for c in zsh.values())


def test_a_name_the_picker_cannot_know_shows_as_a_placeholder():
    assert pick.show_command("{{ nope }}/x {{ 'a' | upper }}", {}) == "<nope>/x A"


@pytest.mark.parametrize("distro, major", [("Fedora", "44"), ("AlmaLinux", "10"), ("Debian", "13"), ("Ubuntu", "26")])
def test_zsh_alias_names_clash_with_nothing_and_require_known_ids(distro, major):
    # The picker toggles packages, features and aliases by name in one list
    data = pick.load_data(ROOT, distro, major)
    known = set(data["alpi_catalog"]) | set(data["features_default"])
    definitions = {**data["zsh_aliases"], **data.get("zsh_aliases_family", {}), **data.get("zsh_aliases_os", {})}
    assert not set(definitions) & known
    assert {d["requires"] for d in definitions.values() if "requires" in d} <= known
    assert all(d.get("description") and d.get("cmd") for d in definitions.values())


# --- Aliases follow what they need ---------------------------------------------------------

TOOLS = [pick.Choice("zsh", "Z shell", True), pick.Choice("claude_code", "Claude Code", True)]
ALIASES = [pick.Choice("lls", "", True, requires=("zsh",)),
           pick.Choice("claudecli", "", True, requires=("zsh", "claude_code")),
           pick.Choice("nvidia-run", "", True, requires=("zsh", "nvidia-driver"))]
DEPS = [("Tools", TOOLS), ("Aliases", ALIASES)]


def shown_ids(grouped, checked):
    return {g: [c.id for c in m] for g, m in pick.visible(grouped, checked)}


def test_an_alias_is_hidden_while_its_program_is_unchecked():
    assert shown_ids(DEPS, {"zsh", "claude_code"})["Aliases"] == ["lls", "claudecli", "nvidia-run"]
    # nvidia-driver is not listed (detection decides): it hides nothing
    assert shown_ids(DEPS, {"zsh"})["Aliases"] == ["lls", "nvidia-run"]


def test_every_alias_and_their_group_go_without_zsh():
    assert shown_ids(DEPS, {"claude_code"}) == {"Tools": ["zsh", "claude_code"]}


def test_the_repository_aliases_need_zsh_and_their_requirement():
    zsh = {c.id: c for c in pick.zsh_choices(pick.load_data(ROOT, "Fedora", "44"))}
    assert zsh["lls"].requires == ("zsh",)
    assert zsh["agycli"].requires == ("zsh", "antigravity_cli")


def test_text_pick_hides_the_alias_lists_again_and_keeps_its_check():
    answers = iter(["-claude_code", "claudecli", "+claude_code", ""])
    out = []
    result = pick.text_pick("T", DEPS, {"zsh", "claude_code", "lls", "claudecli", "nvidia-run"},
                            read=lambda _: next(answers), write=out.append)
    # hidden: cannot be toggled; the list is shown again (the numbers changed) when it goes and comes back
    assert "Unknown: claudecli. Nothing changed." in out
    assert sum(line.startswith("  4 [x] claudecli") for line in out) == 2
    assert sum(line == "\n  Aliases" for line in out) == 3
    assert result == {"zsh", "claude_code", "lls", "claudecli", "nvidia-run"}


def test_whiptail_menu_counts_and_opens_only_what_is_shown(monkeypatch):
    # Tools: claude_code off; the aliases menu entry then counts 2, its checklist lists 2
    calls = scripted_whiptail(monkeypatch, ["Tools", "zsh\n", "Aliases", "lls\n", None])
    checked = {"zsh", "claude_code", "lls", "claudecli", "nvidia-run"}
    assert pick.whiptail_pick("T", DEPS, checked) is None
    assert "3/3 selected" in calls[0] and "2/2 selected" in calls[2]
    assert "claudecli" not in calls[3] and "nvidia-run" in calls[3]


def test_whiptail_saves_a_hidden_alias_as_it_was(monkeypatch):
    scripted_whiptail(monkeypatch, ["Tools", "zsh\n", "Review and save", ""])
    checked = {"zsh", "claude_code", "lls", "claudecli", "nvidia-run"}
    assert pick.whiptail_pick("T", DEPS, checked) == checked - {"claude_code"}


# --- Rows -----------------------------------------------------------------------------------


def test_rows_align_the_labels_and_put_the_detail_after():
    items = [pick.Choice("a", "Short", True, "pkg-a"), pick.Choice("bb", "A longer label", True)]
    assert pick.rows(items, 40) == ["Short           pkg-a", "A longer label"]


def test_rows_cut_the_detail_first_and_pad_to_the_width():
    items = [pick.Choice("id", "Label", True, "x" * 50)]
    assert pick.rows(items, 30) == ["Label  " + "x" * 19 + "…"]
    assert pick.rows([pick.Choice("id", "Label", True)], 20, pad=True) == ["Label".ljust(20)]


def test_rows_keep_24_columns_for_the_detail_and_half_the_row_at_least():
    long = pick.Choice("id", "L" * 80, True, "detail")
    assert len(pick.rows([long], 103)[0].split("  ")[0]) == 100 - 26
    assert len(pick.rows([long], 43)[0].split("  ")[0]) == 20


# --- Groups ---------------------------------------------------------------------------------


@pytest.mark.parametrize("distro, major, des", [
    ("Fedora", "44", {"gnome"}), ("Fedora", "44", {"kde"}),
    ("AlmaLinux", "10", {"gnome"}), ("AlmaLinux", "10", {"kde"}),
])
def test_every_listed_id_has_a_group_and_a_description(distro, major, des):
    data, (features, packages) = real_choices(distro, major, des)
    grouped = pick.groups(data, features + packages)
    assert "Other" not in dict(grouped)
    assert all(members for _, members in grouped)
    for c in features + packages:
        assert c.id in data["picker_descriptions"], c.id


def test_picker_names_only_known_ids():
    data = pick.load_data(ROOT, "Fedora", "44")
    known = set(data["alpi_catalog"]) | set(data["features_default"])
    named = [i for g in data["picker_groups"] for i in g["ids"]]
    assert len(named) == len(set(named))
    assert set(named) <= known
    assert set(data["picker_descriptions"]) <= known


def test_groups_keep_the_order_and_put_unknown_ids_last():
    data = {"picker_groups": [{"title": "Editors", "ids": ["vim", "nope"]},
                              {"title": "Empty", "ids": ["nope"]}]}
    grouped = pick.groups(data, PACKAGES)
    assert [(t, [c.id for c in m]) for t, m in grouped] == [("Editors", ["vim"]), ("Other", ["git", "gimp"])]


def test_changes_lists_additions_then_removals():
    assert pick.changes(PACKAGES, {"git", "gimp"}) == ["+ gimp: GIMP", "- vim: Vim"]


# --- Selection as differences from the defaults ---------------------------------------------

FEATURES = [pick.Choice("steam", "", True), pick.Choice("extra", "", False)]
PACKAGES = [pick.Choice("vim", "Vim", True), pick.Choice("git", "Git", True), pick.Choice("gimp", "GIMP", False)]
CATALOG = {"vim": {}, "git": {}, "gimp": {}, "ktorrent": {}}


ZSH = [pick.Choice("lls", "", True), pick.Choice("agycli", "", True)]


def test_selection_stores_only_differences():
    sel, dropped = pick.selection(FEATURES, PACKAGES, {"extra"}, {"git", "gimp"}, {}, CATALOG,
                                  zsh=ZSH, zsh_on={"agycli"})
    assert sel == {"packages_selection_add": ["gimp"], "packages_selection_skip": ["vim"],
                   "features_selection": {"steam": False, "extra": True},
                   "zsh_aliases_selection": {"lls": False}}
    assert dropped == []


def test_unchanged_defaults_give_an_empty_selection():
    sel, _ = pick.selection(FEATURES, PACKAGES, {"steam"}, {"vim", "git"}, {}, CATALOG, zsh=ZSH,
                            zsh_on={"lls", "agycli"})
    assert sel == {"packages_selection_add": [], "packages_selection_skip": [], "features_selection": {},
                   "zsh_aliases_selection": {}}


def test_saved_entries_for_ids_not_listed_are_kept_and_unknown_ones_dropped():
    saved = {"packages_selection_skip": ["ktorrent", "vim", "gone"], "features_selection": {"other": False},
             "zsh_aliases_selection": {"lls": False, "elsewhere": False}}
    sel, dropped = pick.selection(FEATURES, PACKAGES, {"steam"}, {"vim", "git"}, saved, CATALOG,
                                  zsh=ZSH, zsh_on={"lls", "agycli"})
    # vim is listed and checked now: no longer skipped; ktorrent (another desktop) is kept
    assert sel["packages_selection_skip"] == ["ktorrent"]
    assert sel["features_selection"] == {"other": False}
    # lls is checked again; an alias of another distro's zsh_aliases_os is kept
    assert sel["zsh_aliases_selection"] == {"elsewhere": False}
    assert dropped == ["gone"]


def test_initial_applies_a_saved_selection_through_aliases():
    saved = {"packages_selection_skip": ["vim-old"], "packages_selection_add": ["gimp"],
             "features_selection": {"steam": False}, "zsh_aliases_selection": {"lls": False}}
    feats_on, pkgs_on, zsh_on = pick.initial(FEATURES, PACKAGES, saved, {"vim-old": "vim"}, ZSH)
    assert feats_on == set()
    assert pkgs_on == {"git", "gimp"}
    assert zsh_on == {"agycli"}


def test_round_trip_through_the_file(tmp_path):
    sel, _ = pick.selection(FEATURES, PACKAGES, set(), {"vim"}, {}, CATALOG, zsh=ZSH, zsh_on={"lls"})
    pick.write_selection(tmp_path / "h" / "selection.yml", sel)
    text = (tmp_path / "h" / "selection.yml").read_text()
    assert text.startswith("---\n# Written by pick.py")
    assert pick.initial(FEATURES, PACKAGES, yaml.safe_load(text), zsh=ZSH) == (set(), {"vim"}, {"lls"})


# --- Text interface -------------------------------------------------------------------------


@pytest.mark.parametrize("line, expected", [
    ("vim", {"git"}),               # toggle off
    ("gimp 1", {"git", "gimp"}),    # toggle on, number toggles vim off
    ("+vim -git +gimp", {"vim", "gimp"}),
    ("-gimp +git", {"vim", "git"}), # already in that state
])
def test_parse_toggles(line, expected):
    assert pick.parse_toggles(line, PACKAGES, {"vim", "git"}) == (expected, [])


def test_parse_toggles_applies_nothing_when_a_token_is_unknown():
    assert pick.parse_toggles("-vim nope 9", PACKAGES, {"vim"}) == ({"vim"}, ["nope", "9"])


def test_text_pick_asks_again_after_unknown_ids():
    answers = iter(["-vim nope", "-vim", ""])
    out = []
    result = pick.text_pick("T", [("G", PACKAGES)], {"vim", "git"}, read=lambda _: next(answers),
                            write=out.append)
    assert result == {"git"}
    assert "Unknown: nope. Nothing changed." in out
    assert "    - vim: Vim" in out  # the review, on accepting


def test_text_pick_numbers_run_across_groups():
    answers = iter(["3", ""])
    out = []
    grouped = [("A", PACKAGES[:2]), ("B", PACKAGES[2:])]
    result = pick.text_pick("T", grouped, {"vim", "git"}, read=lambda _: next(answers), write=out.append)
    assert result == {"vim", "git", "gimp"}
    assert "\n  B" in out


# --- whiptail interface (whiptail itself replaced by scripted answers) ----------------------


def scripted_whiptail(monkeypatch, answers):
    """Replaces whiptail: each call pops the next answer (None = Cancel/Back/No); records the
    calls' arguments."""
    feed, calls = iter(answers), []
    def fake(*args):
        calls.append(args)
        return next(feed)
    monkeypatch.setattr(pick, "_whiptail", fake)
    return calls


GROUPED = [("Editors", PACKAGES[:1]), ("Tools", PACKAGES[1:])]


def test_whiptail_opens_a_group_reviews_and_saves(monkeypatch):
    # Tools: git off, gimp on; review: Back; review again: Save
    calls = scripted_whiptail(monkeypatch, ["Tools", "gimp\n", "Review and save", None,
                                            "Review and save", ""])
    assert pick.whiptail_pick("T", GROUPED, {"vim", "git"}) == {"vim", "gimp"}
    menu = calls[0]
    assert "Editors" in menu and "1/1 selected" in menu and "1/2 selected" in menu
    assert "--default-item" not in menu
    # the list as tall as its entries (two groups and the review), not the terminal
    assert menu[menu.index(pick.WIDTH) + 1] == "3"
    assert calls[2][calls[2].index("--default-item") + 1] == "Tools"
    assert "2 changes from the defaults" in calls[2]
    assert "+ gimp: GIMP\n- git: Git" in calls[3][-3]


def test_whiptail_rows_fill_the_box(monkeypatch):
    calls = scripted_whiptail(monkeypatch, ["Tools", None, None])
    monkeypatch.setattr(pick, "_sizes", lambda: (30, 100, 22))
    pick.whiptail_pick("T", GROUPED, {"vim", "git"})
    checklist = calls[1]
    rows = checklist[checklist.index(pick.LIST) + 1:]
    assert rows[0] == "git" and rows[2] == "ON" and rows[3] == "gimp"
    assert rows[1].startswith("Git ") and len(rows[1]) == 100 - 13 - len("gimp") - 1


def test_whiptail_back_in_a_group_keeps_its_choice(monkeypatch):
    scripted_whiptail(monkeypatch, ["Editors", None, "Review and save", ""])
    assert pick.whiptail_pick("T", GROUPED, {"vim", "git"}) == {"vim", "git"}


def test_whiptail_cancel_in_the_menu_cancels(monkeypatch):
    scripted_whiptail(monkeypatch, ["Tools", "\n", None])
    assert pick.whiptail_pick("T", GROUPED, {"vim", "git"}) is None


# --- End to end -----------------------------------------------------------------------------


def run_main(tmp_path, monkeypatch, distro, answers, xdg=""):
    (tmp_path / "os-release").write_text(OS_RELEASE[distro])
    feed = iter(answers)
    monkeypatch.setattr("builtins.input", lambda _="": next(feed))
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", xdg)
    out = tmp_path / "selection.yml"
    rc = pick.main(["--ui", "text", "--os-release", str(tmp_path / "os-release"), "--output", str(out)])
    return rc, (yaml.safe_load(out.read_text()) if out.exists() else None)


def test_main_writes_the_selection_and_keeps_it_on_the_next_run(tmp_path, monkeypatch):
    rc, sel = run_main(tmp_path, monkeypatch, "fedora", ["-steam -tmux +chkrootkit -lls", ""])
    assert rc == 0
    assert sel == {"packages_selection_add": [], "packages_selection_skip": ["tmux"],
                   "features_selection": {"steam": False}, "zsh_aliases_selection": {"lls": False},
                   "dns_connections_selection": {}}
    # Second run, on EL with KDE: Steam is not listed there, its saved veto stays
    rc, sel = run_main(tmp_path, monkeypatch, "el10", ["-ktorrent", ""], xdg="KDE")
    assert sel == {"packages_selection_add": [], "packages_selection_skip": ["tmux", "ktorrent"],
                   "features_selection": {"steam": False}, "zsh_aliases_selection": {"lls": False},
                   "dns_connections_selection": {}}


def test_load_data_layers_the_family_before_the_distro(tmp_path):
    gv = tmp_path / "group_vars"
    files = {
        "all/catalog.yml": "{}", "all/packages.yml": "{}", "all/features.yml": "{}",
        "all/picker.yml": "{}", "all/zsh.yml": "{}", "all/ai_tools.yml": "{}", "all/desktop.yml": "{}",
        "all/dns.yml": "{}",
        "family_RedHat/main.yml": "family_key: rpm\nlayer: family\n",
        "family_Debian/main.yml": "debian_key: deb\n",
        "os_Fedora/main.yml": "layer: distro\n",
        "os_Fedora_44/main.yml": "major_key: 44\n",
    }
    for name, text in files.items():
        (gv / name).parent.mkdir(parents=True, exist_ok=True)
        (gv / name).write_text(text)
    data = pick.load_data(tmp_path, "Fedora", "44")
    assert data == {"family_key": "rpm", "layer": "distro", "major_key": 44}


@pytest.mark.parametrize("distro,major", [("Fedora", "44"), ("AlmaLinux", "10")])
def test_rpm_distros_try_the_rpm_key_before_all(distro, major):
    assert pick.load_data(ROOT, distro, major)["alpi_catalog_keys"][-2:] == ["rpm", "all"]


def test_fedora_keys_per_release():
    # Releases can differ (catalog keys fedora44, fedora45)
    assert pick.load_data(ROOT, "Fedora", "44")["alpi_catalog_keys"] == ["fedora44", "fedora", "rpm", "all"]
    assert pick.load_data(ROOT, "Fedora", "45")["alpi_catalog_keys"] == ["fedora45", "fedora", "rpm", "all"]


def test_every_supported_release_has_catalog_keys():
    # The support matrix must not accept a release the catalog cannot resolve (Fedora 41-43 had
    # no keys after the per-release split of v1.5.0)
    support = pick.load_yaml(ROOT / "group_vars" / "all" / "support.yml")["alpi_supported"]
    releases = [(distro, str(major)) for distro, entry in support.items() if "min" in entry
                for major in range(entry["min"], entry["max"] + 1)]
    releases += [(distro, str(v).split(".")[0]) for distro, entry in support.items() if "version" in entry
                 for v in (entry["version"] if isinstance(entry["version"], list) else [entry["version"]])]
    assert ("Fedora", "44") in releases and ("Ubuntu", "24") in releases
    missing = [f"{d} {m}" for d, m in releases if "alpi_catalog_keys" not in pick.load_data(ROOT, d, m)]
    assert missing == []


# What roles/upstream/tasks/<type>.yml reads from each source
UPSTREAM_FIELDS = {
    "github_fonts": {"release_api", "asset", "files", "dest"},
    "release_binary": {"release_api", "asset", "dest"},
    "release_package": {"release_api", "asset", "package"},
    "vendor_package": {"url", "package"},
    "release_app": {"release_api", "asset", "dest", "program", "deps", "desktop"},
}


def test_every_upstream_source_has_its_type_fields():
    sources = pick.load_yaml(ROOT / "group_vars" / "all" / "upstream.yml")["upstream_sources"]
    for sid, src in sources.items():
        assert (ROOT / "roles" / "upstream" / "tasks" / f"{src['type']}.yml").is_file(), sid
        assert UPSTREAM_FIELDS[src["type"]] <= set(src), sid
        if src["type"] == "vendor_package":
            # Both package formats; a key only with its fingerprint
            assert set(src["url"]) == {"rpm", "deb"}, sid
            assert all(u.startswith("https://") for u in src["url"].values()), sid
            assert ("key" in src) == ("key_fingerprint" in src), sid
        if src["type"] == "release_app":
            assert set(src["deps"]) == {"rpm", "deb"} and all(src["deps"].values()), sid
            assert {"app_id", "name", "comment", "icon", "categories"} == set(src["desktop"]), sid


def test_every_distro_has_a_family():
    assert set(pick.DISTROS.values()) <= set(pick.FAMILIES)


def test_main_rejects_an_unsupported_distro(tmp_path, monkeypatch):
    rc, sel = run_main(tmp_path, monkeypatch, "arch", [])
    assert rc == 1 and sel is None


def test_main_on_ubuntu_lists_ubuntu_names(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("COLUMNS", "400")
    rc, sel = run_main(tmp_path, monkeypatch, "ubuntu", ["-chromium", ""])
    assert rc == 0 and sel["packages_selection_skip"] == ["chromium"]
    shown = "".join(capsys.readouterr())
    assert "flatpak org.chromium.Chromium" in shown and "ubuntu-restricted-addons" in shown


def test_main_on_debian_lists_debian_names(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("COLUMNS", "2000")
    rc, sel = run_main(tmp_path, monkeypatch, "debian", ["-steam -tmux -full_update", ""])
    assert rc == 0
    assert sel == {"packages_selection_add": [], "packages_selection_skip": ["tmux"],
                   "features_selection": {"steam": False, "full_update": False}, "zsh_aliases_selection": {},
                   "dns_connections_selection": {}}
    shown = "".join(capsys.readouterr())
    assert "steam-installer" in shown


def test_a_choice_saved_for_the_full_update_alias_moves_to_the_feature(tmp_path, monkeypatch):
    # an alias until issue #9: ./pick.py wrote it under zsh_aliases_selection
    data = pick.load_data(ROOT, "Fedora", "44")
    retired = data["zsh_aliases_retired"]
    assert set(retired.values()) <= set(data["features_default"])
    assert not set(retired) & {c.id for c in pick.zsh_choices(data)}
    old = {"zsh_aliases_selection": {"full-update": False, "lls": False}, "features_selection": {"steam": False}}
    assert pick.move_retired(old, retired, filters) == {
        "zsh_aliases_selection": {"lls": False}, "features_selection": {"full_update": False, "steam": False}}
    newer = {**old, "features_selection": {"full_update": True}}
    assert pick.move_retired(newer, retired, filters)["features_selection"] == {"full_update": True}
    assert pick.move_retired({}, retired, filters) == {}


def test_debian_tries_the_deb_key_before_all():
    assert pick.load_data(ROOT, "Debian", "13")["alpi_catalog_keys"] == ["debian13", "debian", "deb", "all"]
    assert pick.load_data(ROOT, "Ubuntu", "26")["alpi_catalog_keys"] == ["ubuntu2604", "ubuntu", "deb", "all"]


# --- Fixed DNS: the connection in use -------------------------------------------------------

HOME = {"uuid": "11111111-2222-4333-8444-555555555555", "name": "Home: 5G", "type": "802-11-wireless",
        "device": "wlp2s0"}
VPN = {"uuid": "66666666-2222-4333-8444-555555555555", "name": "Work VPN", "type": "vpn", "device": "wlp2s0"}
WG = {"uuid": "77777777-2222-4333-8444-555555555555", "name": "wg0", "type": "wireguard", "device": "wg0"}
WIRED = {"uuid": "88888888-2222-4333-8444-555555555555", "name": "Wired", "type": "802-3-ethernet",
         "device": "enp3s0"}
SKIP = ["vpn", "wireguard", "tun", "bridge", "loopback"]


def test_nm_fields_unescapes_colons_and_backslashes():
    assert pick.nm_fields(r"1111:Home\: 5G\\x:802-11-wireless:wlp2s0") == [
        "1111", "Home: 5G\\x", "802-11-wireless", "wlp2s0"]
    assert pick.nm_fields("a::c") == ["a", "", "c"]


def test_default_route_devices_reads_ipv4_then_ipv6(tmp_path):
    (tmp_path / "route").write_text(
        "Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\tMTU\tWindow\tIRTT\n"
        "wg0\t0000000A\t00000000\t0001\t0\t0\t0\t000000FF\t0\t0\t0\n"
        "wlp2s0\t00000000\t0102A8C0\t0003\t0\t0\t600\t00000000\t0\t0\t0\n")
    (tmp_path / "ipv6_route").write_text(
        "00000000000000000000000000000000 00 00000000000000000000000000000000 00 "
        "fe800000000000000000000000000001 00000400 00000001 00000000 00000003 enp3s0\n"
        "00000000000000000000000000000000 00 00000000000000000000000000000000 00 "
        "00000000000000000000000000000000 ffffffff 00000001 00000000 00200200 lo\n")
    assert pick.default_route_devices(tmp_path) == ["wlp2s0", "enp3s0"]
    assert pick.default_route_devices(tmp_path / "missing") == []


def test_active_connections_parses_nmcli_and_survives_without_it():
    class R:
        returncode, stdout = 0, "11111111-2222-4333-8444-555555555555:Home\\: 5G:802-11-wireless:wlp2s0\n"
    assert pick.active_connections(lambda *a, **k: R) == [HOME]
    def missing(*a, **k):
        raise FileNotFoundError("nmcli")
    assert pick.active_connections(missing) == []
    class Failed:
        returncode, stdout = 8, ""
    assert pick.active_connections(lambda *a, **k: Failed) == []


def test_current_connection_follows_the_default_route_and_skips_tunnels():
    # The VPN shares the Wi-Fi's device: never picked, the Wi-Fi under it is
    assert pick.current_connection([VPN, WIRED, HOME], ["wlp2s0"], SKIP) == HOME
    # Default route through a tunnel: the first usable active connection
    assert pick.current_connection([WG, WIRED, HOME], ["wg0"], SKIP) == WIRED
    assert pick.current_connection([WG, VPN], ["wg0"], SKIP) is None
    assert pick.current_connection([], [], SKIP) is None


def test_dns_connections_asks_before_adding_and_keeps_the_saved_ones():
    asked, said = [], []
    saved = {WIRED["uuid"]: "Wired"}
    out = pick.dns_connections(HOME, saved, lambda q: asked.append(q) or True, said.append)
    assert out == {WIRED["uuid"]: "Wired", HOME["uuid"]: "Home: 5G"}
    assert "'Home: 5G'" in asked[0] and saved == {WIRED["uuid"]: "Wired"}
    assert pick.dns_connections(HOME, saved, lambda q: False, said.append) == saved
    # Already listed: not asked again, its name refreshed
    out = pick.dns_connections(dict(HOME, name="Home 5G"), out, lambda q: pytest.fail("asked"), said.append)
    assert out[HOME["uuid"]] == "Home 5G" and "already listed" in said[-1]
    # Nothing active: the list as it was, and a note
    assert pick.dns_connections(None, saved, lambda q: pytest.fail("asked"), said.append) == saved
    assert "No active NetworkManager connection" in said[-1]


def test_main_saves_the_dns_connection_and_keeps_it_when_the_feature_goes_off(tmp_path, monkeypatch):
    monkeypatch.setattr(pick, "active_connections", lambda: [VPN, HOME])
    monkeypatch.setattr(pick, "default_route_devices", lambda: ["wlp2s0"])
    rc, sel = run_main(tmp_path, monkeypatch, "fedora", ["+dns", "", "y"])
    assert rc == 0
    assert sel["features_selection"] == {"dns": True}
    assert sel["dns_connections_selection"] == {HOME["uuid"]: "Home: 5G"}
    # Off again: the list stays, so the playbook can give those connections their own DNS back
    rc, sel = run_main(tmp_path, monkeypatch, "fedora", ["-dns", ""])
    assert sel["features_selection"] == {}
    assert sel["dns_connections_selection"] == {HOME["uuid"]: "Home: 5G"}
    # On again, from another connection, refused: only the saved one
    monkeypatch.setattr(pick, "active_connections", lambda: [WIRED])
    rc, sel = run_main(tmp_path, monkeypatch, "fedora", ["+dns", "", "n"])
    assert sel["dns_connections_selection"] == {HOME["uuid"]: "Home: 5G"}
