"""Unit tests for filter_plugins/alpi.py (pure functions, no Ansible needed)."""

import base64
import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "alpi_filters", Path(__file__).resolve().parents[2] / "filter_plugins" / "alpi.py"
)
alpi = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(alpi)

CATALOG = {
    "git": {"all": "git"},
    "vim": {"fedora": "vim", "el": "vim-enhanced"},
    "7zip": {"fedora": ["p7zip", "p7zip-plugins"], "el": ["7zip", "7zip-standalone"]},
    "steam": {"fedora": "steam", "el": None},
    "telegram": {"fedora": "telegram-desktop", "el": {"flatpak": "org.telegram.desktop"}},
    "bitwarden": {"all": {"flatpak": "com.bitwarden.desktop"}},
    "fedora_only": {"fedora": "foo"},
    "el10_override": {"el10": "new-name", "el": "old-name"},
    "brave": {"all": "brave-browser", "repo": "brave"},
    "asusctl": {"fedora": ["asusctl", "supergfxctl"], "el": None, "repo": ["asus-linux"]},
    "signal": {"fedora": {"flatpak": "org.signal.Signal"}, "el": "signal-desktop", "repo": "signal"},
    "ffmpeg": {"all": "ffmpeg", "swap": True},
    "mesa-freeworld": {"fedora": ["mesa-va-drivers-freeworld"], "el": None, "swap": True},
    "codecs-flatpak": {"all": {"flatpak": "org.example.Codecs"}, "swap": True},
    "virtualbox": {"fedora": ["VirtualBox", "akmod-VirtualBox"],
                   "el": {"native": ["VirtualBox-7.2", "gcc"], "repo": "virtualbox"}},
    "vendor_both": {"fedora": {"native": "tool", "repo": ["a", "b"]}, "el": "tool", "repo": "entry"},
    # swap per distro: a replacement on one distro only (apt replaces through package metadata)
    "swap_fedora_only": {"fedora": {"native": "ffmpeg", "swap": True}, "el": "ffmpeg"},
    "swap_not_on_el": {"all": "libfoo", "el": {"native": "libfoo", "swap": False}, "swap": True},
    # RPM names under 'rpm', names every distro shares under 'all'
    "sensors": {"rpm": "lm_sensors", "all": "lm-sensors"},
}
ALIASES = {"p7zip": "7zip"}
FEDORA = ["fedora", "rpm", "all"]
EL10 = ["el10", "el", "rpm", "all"]
DEBIAN13 = ["debian13", "debian", "deb", "all"]


def resolve(ids, keys):
    return alpi.alpi_resolve(ids, CATALOG, keys, ALIASES)


class TestResolve:
    def test_native_names_per_distro(self):
        assert resolve(["git", "vim"], FEDORA)["native"] == ["git", "vim"]
        assert resolve(["git", "vim"], EL10)["native"] == ["git", "vim-enhanced"]

    def test_rpm_key_before_all(self):
        assert resolve(["sensors"], FEDORA)["native"] == ["lm_sensors"]
        assert resolve(["sensors"], EL10)["native"] == ["lm_sensors"]
        assert resolve(["sensors"], DEBIAN13)["native"] == ["lm-sensors"]

    def test_list_values_expand(self):
        assert resolve(["7zip"], EL10)["native"] == ["7zip", "7zip-standalone"]

    def test_flatpak_values(self):
        out = resolve(["telegram", "bitwarden"], EL10)
        assert out["flatpak"] == ["org.telegram.desktop", "com.bitwarden.desktop"]
        assert out["native"] == []

    def test_same_id_native_on_one_distro_flatpak_on_another(self):
        assert resolve(["telegram"], FEDORA)["native"] == ["telegram-desktop"]

    def test_null_means_unavailable(self):
        out = resolve(["steam"], EL10)
        assert out["unavailable"] == ["steam"]
        assert out["native"] == []

    def test_unknown_id(self):
        assert resolve(["nope"], FEDORA)["unknown"] == ["nope"]

    def test_missing_key_is_a_catalog_bug(self):
        out = resolve(["fedora_only"], EL10)
        assert out["missing"] == ["fedora_only"]
        assert out["native"] == []

    def test_most_specific_key_wins(self):
        assert resolve(["el10_override"], EL10)["native"] == ["new-name"]
        assert resolve(["el10_override"], ["el", "all"])["native"] == ["old-name"]

    def test_aliases(self):
        assert resolve(["p7zip"], FEDORA)["native"] == ["p7zip", "p7zip-plugins"]

    @pytest.mark.parametrize(
        "item, kind, name",
        [("pkg:sqlitebrowser", "native", "sqlitebrowser"), ("flatpak:org.gimp.GIMP", "flatpak", "org.gimp.GIMP")],
    )
    def test_raw_prefixes_bypass_the_catalog(self, item, kind, name):
        assert resolve([item], FEDORA)[kind] == [name]

    def test_unknown_prefix_is_an_unknown_id(self):
        assert resolve(["rpm:foo"], FEDORA)["unknown"] == ["rpm:foo"]

    def test_duplicates_removed_order_kept(self):
        assert resolve(["vim", "git", "vim", "pkg:git"], FEDORA)["native"] == ["vim", "git"]

    def test_empty_input(self):
        assert resolve(None, FEDORA) == {
            "native": [], "flatpak": [], "pipx": [], "upstream": [], "unknown": [], "missing": [],
            "unavailable": [], "repos": [], "swap": []
        }

    def test_repo_of_a_resolved_package(self):
        assert resolve(["brave", "git"], EL10)["repos"] == ["brave"]

    def test_repo_lists(self):
        assert resolve(["asusctl"], FEDORA)["repos"] == ["asus-linux"]

    def test_no_repo_when_unavailable(self):
        assert resolve(["asusctl"], EL10)["repos"] == []

    def test_no_repo_for_a_flatpak_value(self):
        assert resolve(["signal"], FEDORA)["repos"] == []
        assert resolve(["signal"], EL10)["repos"] == ["signal"]

    def test_repos_deduplicated(self):
        assert resolve(["brave", "brave"], FEDORA)["repos"] == ["brave"]

    def test_per_distro_repo_only_where_named(self):
        assert resolve(["virtualbox"], FEDORA)["repos"] == []
        out = resolve(["virtualbox"], EL10)
        assert out["native"] == ["VirtualBox-7.2", "gcc"] and out["repos"] == ["virtualbox"]

    def test_per_distro_repo_replaces_the_entry_repo(self):
        assert resolve(["vendor_both"], FEDORA) == dict(resolve([], FEDORA), native=["tool"], repos=["a", "b"])
        assert resolve(["vendor_both"], EL10)["repos"] == ["entry"]

    def test_swap_names_are_also_native(self):
        out = resolve(["git", "ffmpeg", "mesa-freeworld"], FEDORA)
        assert out["swap"] == ["ffmpeg", "mesa-va-drivers-freeworld"]
        assert out["native"] == ["git", "ffmpeg", "mesa-va-drivers-freeworld"]

    def test_no_swap_when_unavailable(self):
        out = resolve(["mesa-freeworld"], EL10)
        assert out["swap"] == [] and out["unavailable"] == ["mesa-freeworld"]

    def test_no_swap_for_flatpaks_or_raw_names(self):
        assert resolve(["codecs-flatpak", "pkg:ffmpeg"], FEDORA)["swap"] == []

    def test_swap_in_a_per_distro_value(self):
        assert resolve(["swap_fedora_only"], FEDORA)["swap"] == ["ffmpeg"]
        out = resolve(["swap_fedora_only"], EL10)
        assert out["swap"] == [] and out["native"] == ["ffmpeg"]

    def test_per_distro_swap_overrides_the_entry_swap(self):
        assert resolve(["swap_not_on_el"], FEDORA)["swap"] == ["libfoo"]
        out = resolve(["swap_not_on_el"], EL10)
        assert out["swap"] == [] and out["native"] == ["libfoo"] and out["repos"] == []


class TestRepos:
    DEFS = {"epel": {"type": "package"}, "crb": {"type": "dnf_config"}, "brave": {"type": "yum"}}

    def test_always_first_in_order_then_needed(self):
        out = alpi.alpi_repos(self.DEFS, ["crb", "epel"], ["brave", "epel"])
        assert [r["id"] for r in out["enabled"]] == ["crb", "epel", "brave"]
        assert out["enabled"][0] == {"type": "dnf_config", "id": "crb"}
        assert out["unknown"] == []

    def test_unknown_repo_ids(self):
        assert alpi.alpi_repos(self.DEFS, [], ["nope"])["unknown"] == ["nope"]

    def test_definitions_not_modified(self):
        alpi.alpi_repos(self.DEFS, ["epel"], [])
        assert "id" not in self.DEFS["epel"]


class TestCanonical:
    def test_maps_aliases_and_keeps_the_rest(self):
        assert alpi.alpi_canonical(["p7zip", "git", "pkg:x"], ALIASES) == ["7zip", "git", "pkg:x"]

    def test_no_aliases(self):
        assert alpi.alpi_canonical(["git"]) == ["git"]


class TestFeatures:
    HW = ["nvidia", "asus"]

    @pytest.mark.parametrize(
        "value, detected, expected",
        [("auto", True, True), ("auto", False, False), (True, False, False), (False, True, False)],
    )
    def test_hardware_follows_detection_and_can_only_be_vetoed(self, value, detected, expected):
        out = alpi.alpi_features({"nvidia": value}, self.HW, {"nvidia": detected})
        assert out["nvidia"] is expected

    def test_plain_features_are_booleans(self):
        out = alpi.alpi_features({"steam": True, "clamav": False}, self.HW, {})
        assert out == {"steam": True, "clamav": False}

    def test_feature_ids_only_for_features_that_are_on(self):
        pkgs = {"steam": ["steam"], "asus": ["asusctl", "supergfxctl"], "vbox": ["virtualbox"]}
        flags = {"steam": True, "asus": False, "vbox": True}
        assert alpi.alpi_feature_ids(pkgs, flags) == ["steam", "virtualbox"]

    def test_feature_ids_ignore_unknown_flags(self):
        assert alpi.alpi_feature_ids({"x": ["a"]}, {}) == []

    def test_kernel_suffix(self):
        catalog = {"nv": {"all": ["nvidia-driver-620-open", "linux-modules-nvidia-620-open-generic", "libnvidia-gl-620:i386"]},
                   "nv580": {"all": {"native": ["linux-modules-nvidia-580-generic"], "swap": True}},
                   "vb": {"all": ["virtualbox-7.2", "linux-headers-generic"]}}
        ids = ["nv", "nv580", "vb", "pkg:linux-headers-generic"]
        out = alpi.alpi_resolve(ids, catalog, ["all"], None, "-hwe-24.04")
        assert out["native"] == ["nvidia-driver-620-open", "linux-modules-nvidia-620-open-generic-hwe-24.04",
                                 "libnvidia-gl-620:i386", "linux-modules-nvidia-580-generic-hwe-24.04",
                                 "virtualbox-7.2", "linux-headers-generic-hwe-24.04", "linux-headers-generic"]
        assert out["swap"] == ["linux-modules-nvidia-580-generic-hwe-24.04"]
        assert "linux-headers-generic" in alpi.alpi_resolve(["vb"], catalog, ["all"])["native"]

    # `lspci -nn` display lines, as env_setup's gpu_info holds them
    MX450 = "01:00.0 3D controller [0302]: NVIDIA Corporation TU117M [GeForce MX450] [10de:1f97] (rev a1)"
    GTX1060 = "01:00.0 VGA compatible controller [0300]: NVIDIA Corporation GP106 [GeForce GTX 1060 6GB] [10de:1c03] (rev a1)"
    GTX970 = "02:00.0 VGA compatible controller [0300]: NVIDIA Corporation GM204 [GeForce GTX 970] [10de:13c2] (rev a1)"
    TITANV = "03:00.0 VGA compatible controller [0300]: NVIDIA Corporation GV100 [TITAN V] [10de:1d81] (rev a1)"
    RTX3060 = "01:00.0 VGA compatible controller [0300]: NVIDIA Corporation GA106 [GeForce RTX 3060] [10de:2503] (rev a1)"
    GTX1650 = "01:00.0 VGA compatible controller [0300]: NVIDIA Corporation TU117 [GeForce GTX 1650] [10de:1f82] (rev a1)"
    INTEL = "00:02.0 VGA compatible controller [0300]: Intel Corporation TigerLake-LP GT2 [Iris Xe Graphics] [8086:9a49] (rev 01)"

    @pytest.mark.parametrize("lines, expected", [
        ([GTX1060], True),
        ([GTX970], True),
        ([TITANV], True),
        ([INTEL, GTX1060], True),     # an Optimus laptop with a Pascal GPU
        ([MX450], False),
        ([GTX1650], False),
        ([RTX3060], False),
        ([INTEL, MX450], False),
        ([GTX970, RTX3060], False),   # one GPU the open modules drive is enough
        ([INTEL], False),             # no NVIDIA GPU: nothing to skip
        ([], False),
    ])
    def test_nvidia_pre_turing(self, lines, expected):
        assert alpi.alpi_nvidia_pre_turing("\n".join(lines)) is expected

    def test_nvidia_pre_turing_without_ids(self):
        # Plain `lspci` (no -nn) carries no ids: never a reason to skip
        assert alpi.alpi_nvidia_pre_turing("01:00.0 VGA compatible controller: NVIDIA Corporation GP106") is False
        assert alpi.alpi_nvidia_pre_turing(None) is False

    GTX760 = "01:00.0 VGA compatible controller [0300]: NVIDIA Corporation GK104 [GeForce GTX 760] [10de:1187] (rev a1)"
    GTX750TI = "01:00.0 VGA compatible controller [0300]: NVIDIA Corporation GM107 [GeForce GTX 750 Ti] [10de:1380] (rev a2)"
    GM108 = "01:00.0 3D controller [0302]: NVIDIA Corporation GM108M [GeForce 830M] [10de:1340] (rev a2)"

    @pytest.mark.parametrize("lines, expected", [
        ([GTX760], True),
        ([INTEL, GTX760], True),
        ([GM108], False),             # the first Maxwell id
        ([GTX750TI], False),
        ([GTX1060], False),
        ([MX450], False),
        ([GTX760, GTX1060], False),   # one GPU the 580 branch drives is enough
        ([INTEL], False),
        ([], False),
    ])
    def test_nvidia_pre_maxwell(self, lines, expected):
        assert alpi.alpi_nvidia_pre_maxwell("\n".join(lines)) is expected

    def test_kepler_is_pre_turing_too(self):
        assert alpi.alpi_nvidia_pre_turing(self.GTX760) is True
        assert alpi.alpi_nvidia_pre_maxwell(None) is False

    # group_vars/os_AlmaLinux_10's patterns: RPM Fusion's, NVIDIA's CUDA repository's DKMS builds
    FOREIGN = ["akmod-nvidia*", "xorg-x11-drv-nvidia*", "kmod-nvidia-latest-dkms",
               "kmod-nvidia-open-dkms", "nvidia-kmod*"]

    @pytest.mark.parametrize("installed, expected", [
        # AlmaLinux's own driver (nvidia-kmod-common is its dependency) and the firmware
        ("nvidia-open-kmod\nkmod-nvidia-open\nnvidia-driver\nnvidia-driver-libs\nnvidia-kmod-common\n"
         "nvidia-driver-cuda\nnvidia-gpu-firmware\nlibva-nvidia-driver\n", []),
        ("akmod-nvidia\nxorg-x11-drv-nvidia\nxorg-x11-drv-nvidia-cuda-libs\nbash\n",
         ["akmod-nvidia", "xorg-x11-drv-nvidia", "xorg-x11-drv-nvidia-cuda-libs"]),
        ("kmod-nvidia-latest-dkms\nnvidia-kmod-common\n", ["kmod-nvidia-latest-dkms"]),
        (["nvidia-kmod-open-dkms", "kmod-nvidia-open-dkms"], ["kmod-nvidia-open-dkms", "nvidia-kmod-open-dkms"]),
        ("", []),
        (None, []),
    ])
    def test_nvidia_foreign(self, installed, expected):
        assert alpi.alpi_nvidia_foreign(installed, self.FOREIGN, ["nvidia-kmod-common"]) == expected

    def test_filters_are_registered(self):
        assert set(alpi.FilterModule().filters()) == {
            "alpi_mcp_plan", "alpi_mcp_result", "alpi_mcp_servers", "alpi_resolve", "alpi_warning", "alpi_support", "alpi_apt_components", "alpi_apt_simulation", "alpi_canonical", "alpi_features", "alpi_nvidia_pre_turing", "alpi_nvidia_pre_maxwell", "alpi_nvidia_foreign", "alpi_repos", "alpi_feature_ids",
            "alpi_flatpak_overrides", "alpi_cedilla_xwayland", "alpi_zram_plan", "alpi_xwayland_entries", "alpi_steam_launcher", "alpi_luks_aliases", "alpi_invalid_luks", "alpi_zsh_aliases", "alpi_java_alternatives", "alpi_retired_aliases", "alpi_pipx_name", "alpi_pipx_plan",
            "alpi_appimage_release", "alpi_github_release", "alpi_upstream_missing", "alpi_upstream_package_current",
            "alpi_release_headers", "alpi_dns_connections", "alpi_dns_invalid", "alpi_dns_plan",
        }


# --- alpi_support ------------------------------------------------------------------------------
SUPPORT = {"Fedora": {"min": 41, "max": 45}, "AlmaLinux": {"min": 10, "max": 10},
           "Ubuntu": {"version": "26.04"}}
# Two exact versions (Ubuntu's LTS releases), as group_vars/all/support.yml lists them
SUPPORT_LTS = {"Debian": {"min": 13, "max": 13}, "Ubuntu": {"version": ["24.04", "26.04"]}}


@pytest.mark.parametrize("distro,version,major,expected", [
    ("Fedora", "44", "44", True),
    ("Fedora", "41", "41", True),
    ("Fedora", "40", "40", False),
    ("Fedora", "45", "45", True),
    ("Fedora", "46", "46", False),
    ("AlmaLinux", "10.0", "10", True),
    # Ubuntu's major (26) is the same for 26.04 and 26.10: an exact version, not a range
    ("Ubuntu", "26.04", "26", True),
    ("Ubuntu", "26.10", "26", False),
    ("Debian", "13", "13", False),
])
def test_support(distro, version, major, expected):
    assert alpi.alpi_support(SUPPORT, distro, version, major)["supported"] is expected


@pytest.mark.parametrize("version,major,expected", [
    ("24.04", "24", True),   # every point release: 24.04.5's VERSION_ID is 24.04
    ("26.04", "26", True),
    ("24.10", "24", False),  # interim releases share the LTS's major
    ("25.10", "25", False),
    ("26.10", "26", False),
    ("22.04", "22", False),
])
def test_support_exact_versions_list(version, major, expected):
    assert alpi.alpi_support(SUPPORT_LTS, "Ubuntu", version, major)["supported"] is expected


def test_support_lists_several_exact_versions():
    assert alpi.alpi_support(SUPPORT_LTS, "Fedora", "44", "44")["listed"] == "Debian 13, Ubuntu 24.04 and 26.04"


def test_support_lists_ranges_single_majors_and_exact_versions():
    assert alpi.alpi_support(SUPPORT, "Debian", "13", "13")["listed"] == \
        "Fedora 41-45, AlmaLinux 10, Ubuntu 26.04"


# --- alpi_apt_components -----------------------------------------------------------------------
COMPS = ["main", "contrib", "non-free", "non-free-firmware"]
DEBIAN_SOURCES = """Types: deb
# http://snapshot.debian.org/archive/debian/20250101T000000Z
URIs: http://deb.debian.org/debian
Suites: trixie trixie-updates
Components: main
Signed-By: /usr/share/keyrings/debian-archive-keyring.pgp

Types: deb
URIs: http://deb.debian.org/debian-security
Suites: trixie-security
Components: main
Signed-By: /usr/share/keyrings/debian-archive-keyring.pgp
"""


def test_apt_components_deb822_every_stanza_of_the_release():
    out = alpi.alpi_apt_components(DEBIAN_SOURCES, COMPS, "trixie")
    assert out.count("Components: main contrib non-free non-free-firmware\n") == 2
    assert out.replace("Components: main contrib non-free non-free-firmware", "Components: main") == DEBIAN_SOURCES


def test_apt_components_one_line_format_skips_cdrom_comments_and_other_suites():
    text = (
        "deb cdrom:[Debian GNU/Linux 13.1.0 _Trixie_]/ trixie main non-free-firmware\n"
        "deb http://deb.debian.org/debian/ trixie main non-free-firmware\n"
        "deb-src http://deb.debian.org/debian/ trixie main non-free-firmware\n"
        "# deb http://deb.debian.org/debian/ trixie main\n"
        "deb [signed-by=/k.gpg] http://security.debian.org/debian-security trixie-security main\n"
        "deb https://example.org/repo stable main\n"
    )
    out = alpi.alpi_apt_components(text, COMPS, "trixie").splitlines()
    assert out[0] == "deb cdrom:[Debian GNU/Linux 13.1.0 _Trixie_]/ trixie main non-free-firmware"
    assert out[1] == "deb http://deb.debian.org/debian/ trixie main non-free-firmware contrib non-free"
    assert out[2] == "deb-src http://deb.debian.org/debian/ trixie main non-free-firmware contrib non-free"
    assert out[3] == "# deb http://deb.debian.org/debian/ trixie main"
    assert out[4] == ("deb [signed-by=/k.gpg] http://security.debian.org/debian-security trixie-security "
                      "main contrib non-free non-free-firmware")
    assert out[5] == "deb https://example.org/repo stable main"


def test_apt_components_are_idempotent():
    once = alpi.alpi_apt_components(DEBIAN_SOURCES, COMPS, "trixie")
    assert alpi.alpi_apt_components(once, COMPS, "trixie") == once
    assert alpi.alpi_apt_components("", COMPS, "trixie") == ""


# --- alpi_apt_simulation -----------------------------------------------------------------------
# Output of apt-get install -s on Debian 13 (2026-10-25)

def test_apt_simulation_missing_names_and_no_candidate():
    out = alpi.alpi_apt_simulation([
        "Reading package lists...",
        "Package steam-installer is not available, but is referred to by another package.",
        "E: Unable to locate package nosuchpkg1",
        "E: Unable to locate package nosuchpkg2",
        "E: Package 'steam-installer' has no installation candidate",
        "E: Unable to locate package nosuchpkg1",
    ])
    assert out == {"missing": ["nosuchpkg1", "nosuchpkg2", "steam-installer"], "unresolved": []}


def test_apt_simulation_unmet_dependencies():
    out = alpi.alpi_apt_simulation([
        "Solving dependencies...",
        "Some packages could not be installed. This may mean that you have",
        "The following information may help to resolve the situation:",
        "",
        "The following packages have unmet dependencies:",
        " steam-installer : Depends: steam-libs-i386 (= 1:1.0.0.83~ds-3) but it is not installable",
        "E: Unable to correct problems, you have held broken packages.",
        "E: The following information from --solver 3.0 may provide additional context:",
        "   Unable to satisfy dependencies. Reached two conflicting decisions:",
    ])
    assert out["missing"] == []
    assert out["unresolved"] == [
        "steam-installer : Depends: steam-libs-i386 (= 1:1.0.0.83~ds-3) but it is not installable",
        "E: Unable to correct problems, you have held broken packages.",
        "E: The following information from --solver 3.0 may provide additional context:",
    ]


def test_apt_simulation_clean_run_and_warnings():
    assert alpi.alpi_apt_simulation([
        "W: Some warning", "Inst vim (2:9.1 Debian:13.7/stable [amd64])", "Conf vim (2:9.1 Debian:13.7/stable [amd64])",
    ]) == {"missing": [], "unresolved": []}
    assert alpi.alpi_apt_simulation(None) == {"missing": [], "unresolved": []}


# --- alpi_flatpak_overrides --------------------------------------------------------------------

BW = "com.bitwarden.desktop"
ZOOM = "us.zoom.Zoom"
ZAP = "com.rtosta.zapzap"


def test_flatpak_overrides_merge_layers_and_folders_in_order():
    res = alpi.alpi_flatpak_overrides(
        [{BW: ["--socket=wayland", "--nosocket=x11"]}, {BW: ["--socket=wayland", "--env=A=1"]}],
        {BW: ["/srv/wks:ro"]},
        [BW],
    )
    assert res == {"apply": [{"app": BW, "flags": ["--socket=wayland", "--nosocket=x11", "--env=A=1",
                                                   "--filesystem=/srv/wks:ro"], "reset_if": ""}],
                   "skipped": [], "invalid": []}


def test_flatpak_overrides_only_for_selected_apps():
    res = alpi.alpi_flatpak_overrides([{BW: ["--socket=wayland"], ZOOM: ["--socket=wayland"]}],
                                      {ZAP: ["/srv/wks:ro"]}, [BW, ZAP])
    assert [a["app"] for a in res["apply"]] == [BW, ZAP]
    assert res["skipped"] == [ZOOM]


def test_flatpak_overrides_report_flags_without_dashes_even_when_skipped():
    res = alpi.alpi_flatpak_overrides([{BW: ["socket=wayland"], ZOOM: ["-x"]}], {}, [BW])
    assert res["invalid"] == [f"{BW}: socket=wayland", f"{ZOOM}: -x"]


@pytest.mark.parametrize("layers, filesystem", [(None, None), ([None, {}], {}), ([{BW: None}], {BW: []})])
def test_flatpak_overrides_empty_inputs(layers, filesystem):
    assert alpi.alpi_flatpak_overrides(layers, filesystem, [BW]) == {"apply": [], "skipped": [], "invalid": []}


def test_flatpak_overrides_reset_if_for_selected_apps_even_without_flags():
    res = alpi.alpi_flatpak_overrides([{BW: ["--socket=wayland"]}], {}, [BW, ZAP],
                                      {BW: ".XCompose", ZAP: ".XCompose", ZOOM: ".XCompose"})
    assert res["apply"] == [{"app": BW, "flags": ["--socket=wayland"], "reset_if": ".XCompose"},
                            {"app": ZAP, "flags": [], "reset_if": ".XCompose"}]
    assert res["skipped"] == [ZOOM]


# --- alpi_cedilla_xwayland ---------------------------------------------------------------------

@pytest.mark.parametrize(
    "setting, is_kde, kwin, expected",
    [
        ("auto", True, "6.6.4", True),
        ("auto", True, "6.7.5", False),
        ("auto", True, "6.10.0", False),   # numeric, not string, comparison
        ("auto", True, "5.27.11", True),
        ("auto", True, "", False),         # KWin not installed
        ("auto", False, "6.6.4", False),   # not a KDE session
        (True, True, "6.7.5", True),
        (True, False, "6.6.4", False),     # forced on KDE only
        (False, True, "6.6.4", False),
        # dpkg versions: the epoch and the revision are not part of the upstream version
        ("auto", True, "4:6.6.6-0ubuntu0.1", True),
        ("auto", True, "4:6.7.0-1", False),
        ("auto", True, "4:6.3.6-1", True),
        ("auto", True, "6.7-1", False),      # a revision does not make 6.7 newer than 6.7
    ],
)
def test_cedilla_xwayland(setting, is_kde, kwin, expected):
    assert alpi.alpi_cedilla_xwayland(setting, is_kde, kwin, "6.7") is expected


# --- alpi_xwayland_entries ---------------------------------------------------------------------

FLAG = "--ozone-platform=x11"
MARK = "ALPI: XWayland copy"
SYS = "[Desktop Entry]\nName=Code\nExec=/usr/share/code/code %F\n[Desktop Action new]\nExec=/usr/share/code/code --new-window %F\n"
SYS_X11 = SYS.replace("code/code ", "code/code " + FLAG + " ")
OWN = "[Desktop Entry]\nName=My Code\nExec=/opt/code/code\n"


def _slurp(name, text):
    return {"item": name} if text is None else {"item": name, "content": base64.b64encode(text.encode()).decode()}


def plan(sys_text, usr_text, enabled):
    return alpi.alpi_xwayland_entries([_slurp("c.desktop", sys_text)], [_slurp("c.desktop", usr_text)],
                                      FLAG, enabled, MARK)


def test_xwayland_on_copies_the_system_entry_with_the_flag_and_marker():
    assert plan(SYS, None, True) == [{"name": "c.desktop", "state": "present",
                                      "content": f"# {MARK}\n" + SYS_X11}]


def test_xwayland_on_is_stable_and_rebuilds_ours_from_the_system_entry():
    ours = f"# {MARK}\n" + SYS_X11
    assert plan(SYS, ours, True) == []
    newer = SYS.replace("Name=Code", "Name=Code 2")
    assert plan(newer, ours, True)[0]["content"] == f"# {MARK}\n" + SYS_X11.replace("Name=Code", "Name=Code 2")


def test_xwayland_on_adds_the_flag_once_to_a_users_own_copy():
    res = plan(SYS, OWN, True)
    assert res == [{"name": "c.desktop", "state": "present", "content": OWN.replace("code/code", "code/code " + FLAG)}]
    assert plan(SYS, res[0]["content"], True) == []


def test_xwayland_aapi_copy_without_marker_is_ours():
    assert plan(SYS, SYS_X11, True)[0]["content"] == f"# {MARK}\n" + SYS_X11
    assert plan(SYS, SYS_X11, False) == [{"name": "c.desktop", "state": "absent", "content": ""}]


def test_xwayland_off_removes_ours_and_strips_the_flag_from_the_users_own():
    assert plan(SYS, f"# {MARK}\n" + SYS_X11, False) == [{"name": "c.desktop", "state": "absent", "content": ""}]
    own_x11 = OWN.replace("code/code", "code/code " + FLAG)
    assert plan(SYS, own_x11, False) == [{"name": "c.desktop", "state": "present", "content": OWN}]
    assert plan(SYS, OWN, False) == []


def test_xwayland_nothing_without_the_app():
    assert plan(None, None, True) == []
    assert plan(None, None, False) == []
    assert plan(None, f"# {MARK}\n" + SYS_X11, True) == [{"name": "c.desktop", "state": "absent", "content": ""}]
    assert plan(None, OWN, True) == [{"name": "c.desktop", "state": "present", "content": OWN.replace("code/code", "code/code " + FLAG)}]


# --- alpi_steam_launcher -------------------------------------------------------------------------
# Debian's and Ubuntu's steam-installer launcher (checked 2026-10-25): no GPU keys
DEB_STEAM = "[Desktop Entry]\nName=Steam\nExec=/usr/games/steam %U\n\n[Desktop Action Store]\nExec=/usr/games/steam steam://store\n"
FEDORA_STEAM = "[Desktop Entry]\nName=Steam\nExec=/usr/bin/steam %U\nPrefersNonDefaultGPU=true\nX-KDE-RunOnDiscreteGpu=true\n"
MARK = "ALPI: Steam on the NVIDIA GPU"
OLD_ALPI = "[Desktop Entry]\nExec=env __NV_PRIME_RENDER_OFFLOAD=1 __GLX_VENDOR_LIBRARY_NAME=nvidia /usr/bin/steam %U\n"


def test_steam_launcher_copy_asks_for_the_gpu_in_the_entry_group_only():
    plan = alpi.alpi_steam_launcher(DEB_STEAM, None, True, MARK)
    assert plan["state"] == "present"
    assert plan["content"] == (f"# {MARK}\n[Desktop Entry]\nPrefersNonDefaultGPU=true\nX-KDE-RunOnDiscreteGpu=true\n"
                               "Name=Steam\nExec=/usr/games/steam %U\n\n[Desktop Action Store]\n"
                               "Exec=/usr/games/steam steam://store\n")
    # rebuilt the same: nothing to do; the old offload copy is replaced by it
    assert alpi.alpi_steam_launcher(DEB_STEAM, plan["content"], True, MARK)["state"] == "keep"
    assert alpi.alpi_steam_launcher(DEB_STEAM, OLD_ALPI, True, MARK) == plan


def test_steam_launcher_a_false_key_is_replaced():
    plan = alpi.alpi_steam_launcher(DEB_STEAM.replace("Name=Steam\n", "Name=Steam\nPrefersNonDefaultGPU=false\n"), None, True, MARK)
    assert "PrefersNonDefaultGPU=false" not in plan["content"] and plan["content"].count("PrefersNonDefaultGPU=true") == 1


def test_steam_launcher_users_own_kept_ours_removed_when_not_wanted():
    own = "[Desktop Entry]\nName=My Steam\nExec=/opt/steam/steam\n"
    assert alpi.alpi_steam_launcher(DEB_STEAM, own, True, MARK)["state"] == "keep"
    ours = alpi.alpi_steam_launcher(DEB_STEAM, None, True, MARK)["content"]
    assert alpi.alpi_steam_launcher(DEB_STEAM, ours, False, MARK)["state"] == "absent"
    assert alpi.alpi_steam_launcher(DEB_STEAM, own, False, MARK)["state"] == "keep"
    # Fedora's launcher already asks: the old offload copy goes, no new one
    assert alpi.alpi_steam_launcher(FEDORA_STEAM, OLD_ALPI, True, MARK)["state"] == "absent"
    assert alpi.alpi_steam_launcher(FEDORA_STEAM, None, True, MARK)["state"] == "keep"
    # Steam gone: ours goes
    assert alpi.alpi_steam_launcher(None, ours, True, MARK)["state"] == "absent"


# --- alpi_luks_aliases ---------------------------------------------------------------------------

UUID = "ad99f7e6-cf3a-4581-9c46-de99119b00d4"


def test_luks_aliases_by_uuid():
    assert alpi.alpi_luks_aliases({"thevoid": UUID}).splitlines() == [
        f'alias open-thevoid="udisksctl unlock -b /dev/disk/by-uuid/{UUID} && '
        f'udisksctl mount -b /dev/mapper/luks-{UUID}"',
        f'alias close-thevoid="udisksctl unmount -b /dev/mapper/luks-{UUID} && '
        f'udisksctl lock -b /dev/disk/by-uuid/{UUID}"',
    ]


@pytest.mark.parametrize("volumes", [None, {}])
def test_luks_aliases_empty(volumes):
    assert alpi.alpi_luks_aliases(volumes) == ""


@pytest.mark.parametrize("volumes, bad", [
    ({"thevoid": UUID, "data_2": UUID.upper()}, []),
    ({"the void": UUID}, [f"the void: {UUID}"]),
    ({"x": "not-a-uuid", "y": UUID + "; rm"}, ["x: not-a-uuid", f"y: {UUID}; rm"]),
    ({"nl": UUID + "\n"}, [f"nl: {UUID}\n"]),
    (None, []),
])
def test_invalid_luks(volumes, bad):
    assert alpi.alpi_invalid_luks(volumes) == bad


# --- alpi_zsh_aliases ----------------------------------------------------------------------------

ZSH = {
    "lls": {"cmd": "ls -lh", "root": True},
    "agycli": {"cmd": "cd ~/wks; agy", "requires": "antigravity_cli"},
    "say": {"cmd": "echo 'hi'"},
    "full-update": {"cmd": "sudo dnf upgrade"},
}
SAY = "alias say='echo '\\''hi'\\'''"  # a quote in the command closes, escapes and reopens


def test_zsh_aliases_user_gets_every_alias_on_in_order():
    assert alpi.alpi_zsh_aliases(ZSH, {}, ["antigravity_cli"]).splitlines() == [
        "alias lls='ls -lh'", "alias agycli='cd ~/wks; agy'", SAY, "alias full-update='sudo dnf upgrade'"]


def test_zsh_aliases_root_gets_only_root_ones():
    assert alpi.alpi_zsh_aliases(ZSH, {}, ["antigravity_cli"], True) == "alias lls='ls -lh'"


def test_zsh_aliases_off_or_missing_their_requirement_are_left_out():
    out = alpi.alpi_zsh_aliases(ZSH, {"lls": False, "say": True}, ["vim"])
    assert out.splitlines() == [SAY, "alias full-update='sudo dnf upgrade'"]


@pytest.mark.parametrize("definitions", [None, {}])
def test_zsh_aliases_empty(definitions):
    assert alpi.alpi_zsh_aliases(definitions, None, None) == ""


def test_zsh_alias_quoting_survives_a_shell():
    line = alpi.alpi_zsh_aliases(ZSH, {}, [])
    out = subprocess.run(["bash", "-c", line.replace("\n", ";") + "\nshopt -s expand_aliases\nalias say"],
                         capture_output=True, text=True, check=True).stdout
    assert out.strip() == SAY


# --- pipx --------------------------------------------------------------------------------------

PIPX_CATALOG = {
    "markitdown": {"all": {"pipx": "markitdown[all]"}},
    "tool_el": {"fedora": {"pipx": "tool"}, "el": None},
}


def test_resolve_pipx_entries_and_raw_prefix():
    res = alpi.alpi_resolve(["markitdown", "pipx:cowsay==6.1", "tool_el"], PIPX_CATALOG, EL10)
    assert res["pipx"] == ["markitdown[all]", "cowsay==6.1"]
    assert res["native"] == [] and res["flatpak"] == [] and res["repos"] == []
    assert res["unavailable"] == ["tool_el"]


def test_resolve_upstream_entries_per_distro():
    catalog = {"roboto": {"fedora": "google-roboto-fonts", "el": {"upstream": "roboto"}},
               "both": {"all": {"upstream": "src"}}}
    res = alpi.alpi_resolve(["roboto", "both", "roboto"], catalog, EL10)
    assert res["upstream"] == ["roboto", "src"]
    assert res["native"] == [] and res["unavailable"] == [] and res["repos"] == []
    res = alpi.alpi_resolve(["roboto"], catalog, FEDORA)
    assert res["native"] == ["google-roboto-fonts"] and res["upstream"] == []


@pytest.mark.parametrize("spec, name", [
    ("markitdown[all]", "markitdown"), ("notebooklm-py[browser]", "notebooklm-py"),
    ("pdf2docx", "pdf2docx"), ("cowsay==6.1", "cowsay"), ("x>=1; python_version>'3'", "x"),
    (" spaced ", "spaced"),
])
def test_pipx_name(spec, name):
    assert alpi.alpi_pipx_name(spec) == name


# The real manifest's shape (2.22.0, 2026-10-10): a .deb next to the AppImage, sha512 in base64
SHA = bytes(range(64))
MANIFEST = {
    "version": "2.22.0",
    "files": [
        {"url": "https://example.org/2.22.0/Antigravity.deb", "sha512": base64.b64encode(b"x" * 64).decode()},
        {"url": "https://example.org/2.22.0/Antigravity.AppImage", "sha512": base64.b64encode(SHA).decode()},
    ],
    "path": "Antigravity.AppImage",
}


def test_appimage_release_picks_the_appimage_with_a_hex_checksum():
    assert alpi.alpi_appimage_release(MANIFEST) == {
        "version": "2.22.0", "url": "https://example.org/2.22.0/Antigravity.AppImage", "sha512": SHA.hex()}


@pytest.mark.parametrize("manifest, error", [
    (None, "no AppImage"), ("not a mapping", "no AppImage"), ({"files": []}, "no AppImage"),
    ({"files": [MANIFEST["files"][0]]}, "no AppImage"),
    ({"files": [{"url": "a/x.AppImage"}]}, "no valid sha512"),
    ({"files": [{"url": "a/x.AppImage", "sha512": "not base64!"}]}, "no valid sha512"),
    ({"files": [{"url": "a/x.AppImage", "sha512": base64.b64encode(b"short").decode()}]}, "no valid sha512"),
])
def test_appimage_release_errors(manifest, error):
    assert error in alpi.alpi_appimage_release(manifest)["error"]


# The real release's shape (roboto-3-classic v3.016, 2026-10-10)
DIGEST = "sha256:" + "ab" * 32
RELEASE = {"tag_name": "v3.016", "assets": [
    {"name": "Roboto_v3.016.zip", "digest": DIGEST,
     "browser_download_url": "https://example.org/v3.016/Roboto_v3.016.zip"},
    {"name": "notes.txt", "browser_download_url": "https://example.org/notes.txt"},
]}


def test_github_release_picks_the_matching_asset():
    assert alpi.alpi_github_release(RELEASE, "[.]zip$") == {
        "tag": "v3.016", "name": "Roboto_v3.016.zip",
        "url": "https://example.org/v3.016/Roboto_v3.016.zip", "checksum": DIGEST}


@pytest.mark.parametrize("digest", [None, "", "sha512:" + "ab" * 64, "sha256:short", "md5:x"])
def test_github_release_without_a_usable_digest(digest):
    release = {"tag_name": "v1", "assets": [{"name": "a.zip", "digest": digest, "browser_download_url": "u"}]}
    assert alpi.alpi_github_release(release, "zip$")["checksum"] == ""


@pytest.mark.parametrize("release, pattern, error", [
    (None, "zip$", "no tag_name"), ({"assets": []}, "zip$", "no tag_name"),
    (RELEASE, "[.]tar[.]gz$", "no asset matching"), ({"tag_name": "v1"}, "zip$", "no asset matching"),
    ({"tag_name": "v1", "assets": [{"name": "a.zip"}]}, "zip$", "no asset matching"),
    (RELEASE, "(", "bad asset pattern"),
])
def test_github_release_errors(release, pattern, error):
    assert error in alpi.alpi_github_release(release, pattern)["error"]


# Gitea's shape (gitea/tea v0.16.0, 2026-10-28): no digests, a .sha256 file per archive
GITEA_RELEASE = {"tag_name": "v0.16.0", "assets": [
    {"name": "tea-0.16.0-linux-amd64", "browser_download_url": "https://example.org/tea-0.16.0-linux-amd64"},
    {"name": "tea-0.16.0-linux-amd64.xz", "browser_download_url": "https://example.org/tea-0.16.0-linux-amd64.xz"},
    {"name": "tea-0.16.0-linux-amd64.xz.sha256",
     "browser_download_url": "https://example.org/tea-0.16.0-linux-amd64.xz.sha256"},
]}


def test_github_release_checksum_from_a_checksum_asset():
    assert alpi.alpi_github_release(GITEA_RELEASE, "-linux-amd64[.]xz$", "-linux-amd64[.]xz[.]sha256$") == {
        "tag": "v0.16.0", "name": "tea-0.16.0-linux-amd64.xz",
        "url": "https://example.org/tea-0.16.0-linux-amd64.xz",
        "checksum": "sha256:https://example.org/tea-0.16.0-linux-amd64.xz.sha256"}
    # Without the pattern, no checksum; GitHub's digest wins over a checksum asset
    assert alpi.alpi_github_release(GITEA_RELEASE, "-linux-amd64[.]xz$")["checksum"] == ""
    assert alpi.alpi_github_release(RELEASE, "[.]zip$", "notes")["checksum"] == DIGEST


def test_github_release_missing_checksum_asset_is_an_error():
    assert "no asset matching" in alpi.alpi_github_release(GITEA_RELEASE, "xz$", "[.]sha512$")["error"]
    assert "bad asset pattern" in alpi.alpi_github_release(GITEA_RELEASE, "xz$", "(")["error"]


def test_upstream_missing_decides_only_on_answers():
    import json
    sources = {"ok": {"asset": "zip$"}, "moved": {"asset": "zip$"}, "noasset": {"asset": "tar$"},
               "down": {"asset": "zip$"}, "limited": {"asset": "zip$"}, "garbled": {"asset": "zip$"},
               "sums": {"asset": "xz$", "checksum_asset": "xz[.]sha256$"},
               "nosums": {"asset": "xz$", "checksum_asset": "xz[.]sha512$"}}
    results = [
        {"item": "ok", "status": 200, "content": json.dumps(RELEASE)},
        {"item": "moved", "status": 404},
        {"item": "noasset", "status": 200, "content": json.dumps(RELEASE)},
        {"item": "down", "status": -1},
        {"item": "limited", "status": 403, "content": "{}"},
        {"item": "garbled", "status": 200, "content": "<html>"},
        {"item": "sums", "status": 200, "content": json.dumps(GITEA_RELEASE)},
        {"item": "nosums", "status": 200, "content": json.dumps(GITEA_RELEASE)},
    ]
    assert alpi.alpi_upstream_missing(results, sources) == ["moved", "noasset", "garbled", "nosums"]
    assert alpi.alpi_upstream_missing(None, {}) == []


# --- alpi_upstream_package_current ---------------------------------------------------------------

@pytest.mark.parametrize("query, tag, current", [
    ("installed 0.9.0", "v0.9.0", True),                # rpm -q --qf 'installed %{VERSION}'
    ("installed 0.9.0\n", "0.9.0", True),               # a tag without 'v'
    ("installed 0.9.0", "v0.10.0", False),              # an update
    ("installed 0.10.0", "v0.9.0", False),              # not "newer is fine": the release wins
    ("installed 0.9.0-1", "v0.9.0", True),              # dpkg revision
    ("installed 1:0.9.0-2", "v0.9.0", True),            # dpkg epoch and revision
    ("installed 1.0-rc1", "v1.0-rc1", True),            # a tag with '-'
    ("config-files 0.9.0", "v0.9.0", False),           # removed, configuration left (dpkg)
    ("package openlogi is not installed", "v0.9.0", False),  # rpm -q's own message
    ("", "v0.9.0", False),
    (None, "v0.9.0", False),
    ("installed ", "v0.9.0", False),
    ("installed 0.9.0", "", False),
])
def test_upstream_package_current(query, tag, current):
    assert alpi.alpi_upstream_package_current(query, tag) is current


# alpi_zram_plan: swapon --raw --bytes lines (NAME TYPE SIZE PRIO)
GIB = 2**30
ZRAM0 = f"/dev/zram0 partition {8 * GIB} 100"
SWAPFILE = f"/swap/swapfile file {4 * GIB} -2"
MARKER = "Managed by ALPI"


def _conf(text):
    return {"content": base64.b64encode(text.encode()).decode()}


def zram_plan(setting="auto", swaps="", zswap="N", generator=True, etc_conf=None,
              hibernate=False, mem_mb=32768):
    return alpi.alpi_zram_plan(setting, swaps, zswap, generator, etc_conf or {"failed": True},
                               MARKER, hibernate, mem_mb)


@pytest.mark.parametrize("swaps,generator", [("", False), (ZRAM0, True), (SWAPFILE, False)])
def test_zram_auto_is_on_without_conflicts(swaps, generator):
    plan = zram_plan(swaps=swaps, generator=generator)
    assert plan["state"] == "on" and plan["error"] == "" and not plan["mask"]


def test_zram_swaps_are_split_into_zram_and_disk():
    plan = zram_plan(swaps=ZRAM0 + "\n" + SWAPFILE + "\n/dev/my\\x20disk partition 1024 -3")
    assert [d["name"] for d in plan["zram"]] == ["/dev/zram0"]
    assert plan["disk"] == [{"name": "/swap/swapfile", "type": "file", "size": 4 * GIB, "prio": -2},
                            {"name": "/dev/my disk", "type": "partition", "size": 1024, "prio": -3}]
    assert any("zram (priority 100) is used first" in n for n in plan["notes"])


def test_zram_summary():
    assert zram_plan(mem_mb=16384)["summary"] == ["RAM 16.0 GiB", "no swap", "zram: on"]
    assert zram_plan(swaps=ZRAM0)["summary"][1] == "zram /dev/zram0: 8.0 GiB, priority 100"


def test_zram_off_masks_only_with_the_generator():
    assert zram_plan(False, swaps=ZRAM0)["mask"] is True
    off = zram_plan(False, generator=False)
    assert off["state"] == "off" and off["mask"] is False


def test_zram_own_mask_is_recognized():
    plan = zram_plan(etc_conf=_conf(f"# {MARKER}\n"))
    assert plan["state"] == "on" and plan["own_mask"]


@pytest.mark.parametrize("kwargs,why", [
    ({"etc_conf": _conf("[zram0]\nzram-size = ram\n")}, "your own zram configuration"),
    ({"swaps": ZRAM0, "generator": False}, "set up by something other than zram-generator"),
    ({"zswap": "Y\n"}, "zswap is on"),
])
def test_zram_conflicts_skip_on_auto_and_fail_when_forced(kwargs, why):
    auto = zram_plan(**kwargs)
    assert auto["state"] == "skip" and auto["error"] == ""
    assert any(why in n and "leaves it alone" in n for n in auto["notes"])
    forced = zram_plan(True, **kwargs)
    assert forced["state"] == "skip" and why in forced["error"]
    assert forced["error"].startswith("zram: true cannot be applied")


def test_zram_false_with_zswap_is_just_off():
    assert zram_plan(False, zswap="Y")["state"] == "off"


def test_zram_own_config_beats_false():
    plan = zram_plan(False, etc_conf=_conf("[zram0]\n"))
    assert plan["state"] == "skip" and plan["error"].startswith("zram: false cannot be applied")


@pytest.mark.parametrize("swaps,hibernate,expected", [
    ("", True, True),
    (SWAPFILE, True, True),                       # 4 GiB < 32 GiB of RAM
    (f"/swap/swapfile file {40 * GIB} -2", True, False),
    (ZRAM0, True, True),                          # zram does not count
    ("", False, False),
])
def test_zram_hibernate_reminder(swaps, hibernate, expected):
    assert zram_plan(swaps=swaps, hibernate=hibernate)["hibernate_reminder"] is expected


# --- alpi_pipx_plan ----------------------------------------------------------------------------
# `pipx list --json` as pipx 1.4.3 (Ubuntu 24.04) prints it, trimmed to what the plan reads:
# cowsay with six injected, markdown installed with an extra
PIPX_LIST = {"pipx_spec_version": "0.1", "venvs": {
    "cowsay": {"metadata": {"main_package": {"package": "cowsay", "package_or_url": "cowsay"},
                            "injected_packages": {"six": {"package": "six"}}}},
    "markdown": {"metadata": {"main_package": {"package": "markdown", "package_or_url": "markdown[extra]"},
                              "injected_packages": {}}}}}


def test_pipx_plan_nothing_installed_yet():
    for listing in ("", None, {"pipx_spec_version": "0.1", "venvs": {}}):
        assert alpi.alpi_pipx_plan(listing, ["uv", "notebooklm-py[browser]"], {"notebooklm-py": ["playwright"]},
                                   ["nano"]) == {
            "install": ["uv", "notebooklm-py[browser]"],
            "inject": [{"app": "notebooklm-py", "packages": ["playwright"]}],
            "uninstall": []}


def test_pipx_plan_reads_the_json_text():
    assert alpi.alpi_pipx_plan(json.dumps(PIPX_LIST), ["cowsay"]) == {"install": [], "inject": [], "uninstall": []}


def test_pipx_plan_everything_in_place_runs_nothing():
    assert alpi.alpi_pipx_plan(PIPX_LIST, ["cowsay", "Markdown[extra]"], {"cowsay": ["six"]}) == \
        {"install": [], "inject": [], "uninstall": []}


def test_pipx_plan_installs_missing_injects_missing_removes_present():
    plan = alpi.alpi_pipx_plan(PIPX_LIST, ["cowsay", "uv"], {"cowsay": ["six", "Pyyaml>=6"], "uv": ["x"],
                                                            "not-wanted": ["y"]},
                               ["markdown", "nothere"])
    assert plan == {"install": ["uv"],
                    "inject": [{"app": "cowsay", "packages": ["Pyyaml>=6"]}, {"app": "uv", "packages": ["x"]}],
                    "uninstall": ["markdown"]}


def test_pipx_plan_names_compare_as_pypi_does():
    # PEP 503: notebooklm_py, NotebookLM.py and notebooklm-py are one project
    listing = {"venvs": {"notebooklm_py": {"metadata": {"injected_packages": {"Playwright": {}}}}}}
    assert alpi.alpi_pipx_plan(listing, ["notebooklm-py[browser]"], {"NotebookLM.py": ["playwright"]},
                               ["NOTEBOOKLM-PY"]) == {"install": [], "inject": [], "uninstall": ["NOTEBOOKLM-PY"]}


# --- alpi_release_headers ----------------------------------------------------------------------
GH_API = "https://api.github.com/repos/AprilNEA/OpenLogi/releases/latest"


def test_release_headers_send_the_token_to_github():
    assert alpi.alpi_release_headers(GH_API, " t0k ") == {
        "Accept": "application/vnd.github+json", "Authorization": "Bearer t0k"}


@pytest.mark.parametrize("token", ["", None, "  "])
def test_release_headers_without_a_token(token):
    assert alpi.alpi_release_headers(GH_API, token) == {"Accept": "application/vnd.github+json"}


@pytest.mark.parametrize("url", [
    "https://gitea.com/api/v1/repos/gitea/tea/releases/latest",          # another forge
    "https://codeberg.org/api/v1/repos/forgejo-contrib/forgejo-cli/releases/latest",
    "http://127.0.0.1:8766/repos/roboto/releases/latest",               # the tests' stand-in
    "http://api.github.com/repos/a/b/releases/latest",                  # not https
    "https://api.github.com.evil.example/repos/a/b/releases/latest",    # look-alike host
    "https://evil.example/?u=https://api.github.com/",
    "",
])
def test_release_headers_keep_the_token_from_other_hosts(url):
    assert "Authorization" not in alpi.alpi_release_headers(url, "t0k")


# --- Fixed DNS (roles/dns) ------------------------------------------------------------------

U1 = "11111111-2222-4333-8444-555555555555"
U2 = "22222222-2222-4333-8444-555555555555"
V4 = ["1.1.1.1", "1.0.0.1"]
V6 = ["2606:4700:4700::1111", "2606:4700:4700::1001"]
OURS = "auto\n1.1.1.1,1.0.0.1\nyes\nauto\n2606\\:4700\\:4700\\:\\:1111,2606\\:4700\\:4700\\:\\:1001\nyes"
FRESH = "auto\n\nno\nauto\n\nno"


def read(stdout, uuid=U1, name="Home", rc=0):
    return {"item": {"uuid": uuid, "name": name}, "rc": rc, "stdout": stdout}


def test_dns_connections_custom_replaces_the_picker_list():
    sel = {U1: "Home", U2: "Office"}
    assert alpi.alpi_dns_connections(None, sel) == [{"uuid": U1, "name": "Home"}, {"uuid": U2, "name": "Office"}]
    assert alpi.alpi_dns_connections([U2, U2.upper()], sel) == [{"uuid": U2, "name": U2}]
    assert alpi.alpi_dns_connections({U2: None}, sel) == [{"uuid": U2, "name": U2}]
    assert alpi.alpi_dns_connections([], sel) == []
    assert alpi.alpi_dns_connections(None, None) == []


def test_dns_invalid_checks_addresses_families_and_uuids():
    ok = [{"uuid": U1, "name": "Home"}]
    assert alpi.alpi_dns_invalid(V4, V6, ok) == []
    assert alpi.alpi_dns_invalid(V4, [], ok) == []
    errors = alpi.alpi_dns_invalid(["1.1.1", "2606:4700::1"], ["1.1.1.1"], [{"uuid": "home", "name": "x"}])
    assert len(errors) == 3
    assert "1.1.1, 2606:4700::1" in errors[0] and "1.1.1.1" in errors[1] and "home" in errors[2]
    assert "both empty" in alpi.alpi_dns_invalid([], [], ok)[0]
    assert "must be a list" in alpi.alpi_dns_invalid("1.1.1.1", V6, ok)[0]


def test_nm_values_unescape_ipv6():
    assert alpi._nm_values("2606\\:4700\\:\\:1,1.1.1.1") == ["2606:4700::1", "1.1.1.1"]
    assert alpi._nm_values("") == []


def test_dns_plan_on_sets_what_differs_and_reapplies_active_devices():
    plan = alpi.alpi_dns_plan([read(FRESH), read(OURS, U2, "Office")], V4, V6, True,
                              f"{U1}:wlp2s0\n{U2}:enp3s0\nlo-uuid:lo")
    assert plan == {"modify": [{"uuid": U1, "name": "Home", "device": "wlp2s0", "args": [
        "ipv4.dns", "1.1.1.1 1.0.0.1", "ipv4.ignore-auto-dns", "yes",
        "ipv6.dns", "2606:4700:4700::1111 2606:4700:4700::1001", "ipv6.ignore-auto-dns", "yes"]}],
        "missing": [], "kept": []}


def test_dns_plan_on_fixes_order_and_auto_dns_and_skips_families_without_servers():
    # Same servers, other order: set again; IPv6 disabled: left alone
    out = "auto\n1.0.0.1,1.1.1.1\nyes\ndisabled\n\nno"
    plan = alpi.alpi_dns_plan([read(out)], V4, V6, True)
    assert plan["modify"][0]["args"] == ["ipv4.dns", "1.1.1.1 1.0.0.1", "ipv4.ignore-auto-dns", "yes"]
    assert plan["modify"][0]["device"] == ""
    # Right servers, automatic DNS still on: set
    out = "auto\n1.1.1.1,1.0.0.1\nno\nignore\n\nno"
    assert alpi.alpi_dns_plan([read(out)], V4, V6, True)["modify"][0]["args"][-1] == "yes"
    # IPv6 written longhand by nmcli compares equal
    longhand = OURS.replace("2606\\:4700\\:4700\\:\\:1111", "2606\\:4700\\:4700\\:0\\:0\\:0\\:0\\:1111")
    assert alpi.alpi_dns_plan([read(longhand)], V4, V6, True)["modify"] == []
    # No IPv6 servers configured: IPv6 untouched
    assert alpi.alpi_dns_plan([read(FRESH)], V4, [], True)["modify"][0]["args"] == [
        "ipv4.dns", "1.1.1.1 1.0.0.1", "ipv4.ignore-auto-dns", "yes"]


def test_dns_plan_reports_missing_connections():
    plan = alpi.alpi_dns_plan([read("", U2, "Gone", rc=10), read(OURS)], V4, V6, True)
    assert plan == {"modify": [], "missing": ["Gone"], "kept": []}


def test_dns_plan_off_restores_only_alpis_servers():
    own = "auto\n9.9.9.9\nyes\nauto\n\nno"
    plan = alpi.alpi_dns_plan([read(OURS), read(own, U2, "Own"), read(FRESH, U2, "Fresh")], V4, V6, False)
    assert plan["modify"] == [{"uuid": U1, "name": "Home", "device": "", "args": [
        "ipv4.dns", "", "ipv4.ignore-auto-dns", "no", "ipv6.dns", "", "ipv6.ignore-auto-dns", "no"]}]
    assert plan["kept"] == ["Own"]
    # Only IPv4 is ALPI's: IPv4 restored, the user's IPv6 kept
    mixed = "auto\n1.1.1.1,1.0.0.1\nyes\nauto\nfd00\\:\\:53\nyes"
    plan = alpi.alpi_dns_plan([read(mixed)], V4, V6, False)
    assert plan["modify"][0]["args"] == ["ipv4.dns", "", "ipv4.ignore-auto-dns", "no"]
    assert plan["kept"] == ["Home"]


# --- roles/java -----------------------------------------------------------------------------

T = "/usr/lib/jvm/java-25-temurin-jdk"


def test_java_alternatives_sets_what_another_jdk_or_the_priority_decides():
    # EL10 with OpenJDK 21: java is the distro's, javac Temurin's by priority; keytool follows java
    offers = f"/var/lib/alternatives/java:{T}/bin/java\n/var/lib/alternatives/java:{T}/bin/keytool\n" \
             f"/var/lib/alternatives/javac:{T}/bin/javac"
    choices = f"jre_21\tauto\t/usr/lib/jvm/java-21-openjdk\njava  \tauto  \t/usr/lib/jvm/java-21-openjdk/bin/java\n" \
              f"javac  \tauto  \t{T}/bin/javac\n"
    assert alpi.alpi_java_alternatives(offers, choices) == [
        {"name": "java", "path": f"{T}/bin/java"}, {"name": "javac", "path": f"{T}/bin/javac"}]


def test_java_alternatives_nothing_left_once_set_by_hand():
    offers = f"/var/lib/dpkg/alternatives/jexec:{T}/lib/jexec\n/var/lib/dpkg/alternatives/java:{T}/bin/java"
    choices = f"java   manual   {T}/bin/java\njexec   manual   {T}/lib/jexec\n"
    assert alpi.alpi_java_alternatives(offers, choices) == []
    # by hand, but another JDK
    other = choices.replace(f"{T}/bin/java", "/usr/lib/jvm/other/bin/java")
    assert alpi.alpi_java_alternatives(offers, other) == [{"name": "java", "path": f"{T}/bin/java"}]


@pytest.mark.parametrize("order", [("bin", "lib"), ("lib", "bin")])
def test_java_alternatives_jfr_is_the_program_not_the_directory(order):
    # Adoptium's .deb registers both; lib/jfr is a directory
    offers = "\n".join(f"/var/lib/dpkg/alternatives/jfr:{T}/{d}/jfr" for d in order)
    assert alpi.alpi_java_alternatives(offers, f"jfr auto {T}/lib/jfr") == [{"name": "jfr", "path": f"{T}/bin/jfr"}]
    assert alpi.alpi_java_alternatives(offers, f"jfr manual {T}/bin/jfr") == []


def test_java_alternatives_without_the_package():
    assert alpi.alpi_java_alternatives("", "") == []


# --- roles/mcp ------------------------------------------------------------------------------

C7 = {"url": "https://c7.example/mcp"}
CDP = {"command": ["npx", "-y", "cdp"]}


def reads(**files):
    names = {"claude": ".claude.json", "agy": "agy.json", "codex": "config.toml", "json": "opencode.json", "jsonc": "opencode.jsonc"}
    return [{"item": names[k], **({} if v is None else {"content": base64.b64encode(v.encode()).decode()})} for k, v in files.items()]


def mcp(on_c7=True, on_cdp=True):
    return {"context7": {"on": on_c7, "feature": "a", **C7}, "cdp": {"on": on_cdp, "needs": "npx", **CDP}}


@pytest.mark.parametrize("agent, files, commands", [
    ("claude", {"claude": None}, [["claude", "mcp", "add", "-s", "user", "-t", "http", "context7", C7["url"]],
                                  ["claude", "mcp", "add", "-s", "user", "cdp", "--", "npx", "-y", "cdp"]]),
    ("agy", {"agy": ""}, [["agy", "mcp", "add", "context7", C7["url"]], ["agy", "mcp", "add", "cdp", "--", "npx", "-y", "cdp"]]),
    ("opencode", {"json": None, "jsonc": None}, [["opencode", "mcp", "add", "--global", "--url", C7["url"], "context7"],
                                                 ["opencode", "mcp", "add", "--global", "cdp", "--", "npx", "-y", "cdp"]]),
])
def test_mcp_added_with_the_agents_command(agent, files, commands):
    plan = alpi.alpi_mcp_plan(reads(**files), agent, mcp())
    assert (plan["commands"], plan["write"], plan["changes"]) == (commands, {}, {"context7": C7, "cdp": CDP})


@pytest.mark.parametrize("before", [None, "", '# mine\nmodel = "x"\n', '[tui]\na = 1'])
def test_mcp_codex_is_written_not_run(before):
    plan = alpi.alpi_mcp_plan(reads(codex=before), "codex", mcp())
    assert plan["commands"] == [] and plan["write"]["new"] == (before is None)
    assert plan["write"]["content"].startswith(before or "[mcp_servers.context7]")
    after = reads(codex=plan["write"]["content"])
    assert alpi.alpi_mcp_result(after, "codex", plan["changes"]) == {"record": {"context7": C7, "cdp": CDP}, "failed": []}
    # a second run has nothing to do, and turning them off gives the file back
    assert alpi.alpi_mcp_plan(after, "codex", mcp(), {"context7": C7, "cdp": CDP})["changes"] == {}
    off = alpi.alpi_mcp_plan(after, "codex", mcp(False, False), {"context7": C7, "cdp": CDP})
    assert off["write"]["content"].strip() == (before or "").strip()


def test_mcp_servers_on_with_their_feature_and_what_they_need():
    servers = {"a": {"feature": "fa"}, "b": {"feature": "fb", "needs": "npx"}, "c": {"feature": "fc"}}
    on = alpi.alpi_mcp_servers(servers, {"fa": True, "fb": True, "fc": False}, ["git"])
    assert {n: s["on"] for n, s in on.items()} == {"a": True, "b": False, "c": False}
    assert alpi.alpi_mcp_servers(servers, {"fb": True}, ["npx"])["b"]["on"]
    both = {"d": {"feature": "fd", "needs": ["blender", "uv"]}}
    assert not alpi.alpi_mcp_servers(both, {"fd": True}, ["uv"])["d"]["on"]
    assert alpi.alpi_mcp_servers(both, {"fd": True}, ["uv", "blender"])["d"]["on"]


def test_mcp_codex_inline_table_is_left_alone():
    plan = alpi.alpi_mcp_plan(reads(codex='mcp_servers = {a = {command = "x"}}\n'), "codex", mcp())
    assert plan["write"] == {} and plan["changes"] == {} and "cannot add" in plan["error"]


@pytest.mark.parametrize("entry", [
    {"type": "http", "url": C7["url"], "headers": {"X-API-Key": "k"}},  # with the user's key
    {"type": "sse", "url": C7["url"]}, {"type": "http", "url": "https://other"}, {"command": "x"}])
def test_mcp_the_users_own_server_stays(entry):
    text = json.dumps({"mcpServers": {"context7": entry}})
    # even when ALPI had added one of that name before
    for record in ({}, {"context7": C7}):
        on = alpi.alpi_mcp_plan(reads(claude=text), "claude", mcp(on_cdp=False), record)
        assert (on["kept"], on["commands"]) == (["context7"], [])
        assert alpi.alpi_mcp_plan(reads(claude=text), "claude", mcp(False, False), record)["commands"] == []


def test_mcp_the_same_server_added_by_hand_is_not_removed():
    text = json.dumps({"mcpServers": {"context7": {"type": "http", "url": C7["url"]}}})
    assert alpi.alpi_mcp_plan(reads(claude=text), "claude", mcp(on_cdp=False))["kept"] == []
    assert alpi.alpi_mcp_plan(reads(claude=text), "claude", mcp(False, False))["commands"] == []
    assert alpi.alpi_mcp_plan(reads(claude=text), "claude", mcp(False, False), {"context7": C7})["commands"] == [
        ["claude", "mcp", "remove", "-s", "user", "context7"]]


def test_mcp_switched_off_in_the_agent_stays_off():
    text = json.dumps({"mcpServers": {"context7": {"serverUrl": C7["url"], "disabled": True}}})
    assert alpi.alpi_mcp_plan(reads(agy=text), "agy", mcp(on_cdp=False), {"context7": C7})["commands"] == []


def test_mcp_a_new_definition_replaces_alpis_old_one():
    old = {"command": ["npx", "old"]}
    text = json.dumps({"mcpServers": {"cdp": {"command": "npx", "args": ["old"], "disabled": False}}})
    plan = alpi.alpi_mcp_plan(reads(agy=text), "agy", mcp(on_c7=False), {"cdp": old})
    assert plan["commands"] == [["agy", "mcp", "remove", "cdp"], ["agy", "mcp", "add", "cdp", "--", "npx", "-y", "cdp"]]


def test_mcp_opencode_reads_both_formats_and_keeps_comments():
    text = '{ // mine, "x"\n "a": "http://b", "mcp": {"cdp": {"type": "local", "command": ["mine"]},' \
           ' "servers": {"context7": {"type": "remote", "url": "%s"},}},}' % C7["url"]
    files = reads(json=None, jsonc=text)
    assert alpi.alpi_mcp_plan(files, "opencode", mcp())["kept"] == ["cdp"]
    off = alpi.alpi_mcp_plan(files, "opencode", mcp(False, False), {"context7": C7})
    assert (off["manual"], off["write"], off["changes"]) == (["context7"], {}, {})
    plain = json.dumps({"theme": "é", "mcp": {"servers": {"context7": {"type": "remote", "url": C7["url"]}}}})
    off = alpi.alpi_mcp_plan(reads(json=plain, jsonc=None), "opencode", mcp(False, False), {"context7": C7})
    assert json.loads(off["write"]["content"]) == {"theme": "é", "mcp": {"servers": {}}}
    assert (off["write"]["path"], off["changes"]) == ("opencode.json", {"context7": None})


def test_mcp_a_broken_file_is_reported_without_its_content():
    plan = alpi.alpi_mcp_plan(reads(claude='{"key": "secret"'), "claude", mcp())
    assert plan["commands"] == [] and "could not be read" in plan["error"] and "secret" not in plan["error"]


def test_mcp_result_tells_what_did_not_work():
    text = json.dumps({"mcpServers": {"cdp": {"command": "npx", "args": ["-y", "cdp"]}}})
    assert alpi.alpi_mcp_result(reads(claude=text), "claude", {"context7": C7, "cdp": CDP}) == {
        "record": {"cdp": CDP}, "failed": ["context7"]}
    # one that would not go is still ALPI's
    assert alpi.alpi_mcp_result(reads(claude=text), "claude", {"cdp": None}, {"cdp": CDP}) == {
        "record": {"cdp": CDP}, "failed": ["cdp"]}
