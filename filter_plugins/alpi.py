# ALPI filters: resolve logical package ids through the catalog (see PROPOSAL.md, "Customization").

import base64
import binascii
import fnmatch
import json
import re
from urllib.parse import urlsplit

# Raw names bypass the catalog: "pkg:<native name>", "flatpak:<app id>" or "pipx:<PyPI spec>".
RAW_PREFIXES = {"pkg": "native", "flatpak": "flatpak", "pipx": "pipx"}


# Ubuntu packages that follow a kernel flavour: headers and Canonical's prebuilt NVIDIA modules
KERNEL_FLAVOUR_RE = re.compile(r"^(linux-(?:headers|modules-nvidia-\d+(?:-open)?)-generic)$")


def alpi_resolve(ids, catalog, keys, aliases=None, kernel_suffix=""):
    """Resolve logical ids for the current distro.

    keys: catalog keys to try, most specific first (e.g. ["el10", "el", "all"]).
    kernel_suffix: "-hwe-24.04" where Ubuntu runs its HWE kernel (env_setup): the catalog's
    linux-headers-generic and linux-modules-nvidia-NNN[-open]-generic get it. Never a user's pkg:.
    Returns a dict:
      native / flatpak / pipx: names to install with the package manager / Flatpak / pipx (pipx
                   values are PyPI specs, extras included: "markitdown[all]");
      upstream:    source ids ({upstream: <id>}, defined in upstream_sources) that roles/upstream
                   installs from their vendor's releases where the distro has no package;
      unknown:     ids missing from the catalog (user or repo error);
      missing:     ids in the catalog with no entry for any of the keys (catalog bug);
      unavailable: ids marked ~ (null) for this distro (skipped with a warning);
      repos:       repository ids that the resolved native packages need (an entry's 'repo'
                   key, a string or a list; Flatpak values need no repository). A per-distro
                   value {native: <name or list>, repo: <id or list>} names its own
                   repository instead, for a source that only one distro needs;
      swap:        native names of entries with 'swap: true', which replace a conflicting
                   package (ffmpeg-free -> ffmpeg) and are installed first with allowerasing.
                   They are in 'native' too, so name checks and verification cover them. A
                   per-distro value {native: …, swap: true|false} overrides the entry's 'swap'
                   for that distro.
    """
    aliases = aliases or {}
    out = {"native": [], "flatpak": [], "pipx": [], "upstream": [], "unknown": [], "missing": [],
           "unavailable": [], "repos": [], "swap": []}

    def add(kind, names):
        for name in names:
            if name not in out[kind]:
                out[kind].append(name)

    for item in ids or []:
        item = str(item)
        prefix, sep, raw = item.partition(":")
        if sep and prefix in RAW_PREFIXES:
            add(RAW_PREFIXES[prefix], [raw])
            continue
        pid = aliases.get(item, item)
        if pid not in catalog:
            add("unknown", [item])
            continue
        entry = catalog[pid] or {}
        key = next((k for k in keys if k in entry), None)
        if key is None:
            add("missing", [pid])
            continue
        value = entry[key]
        if value is None:
            add("unavailable", [pid])
        elif isinstance(value, dict) and "flatpak" in value:
            add("flatpak", [value["flatpak"]])
        elif isinstance(value, dict) and "pipx" in value:
            add("pipx", [value["pipx"]])
        elif isinstance(value, dict) and "upstream" in value:
            add("upstream", [str(value["upstream"])])
        else:
            repo = entry.get("repo") or []
            swap = entry.get("swap")
            if isinstance(value, dict):
                repo = value.get("repo") or []
                swap = value.get("swap", swap)
                value = value["native"]
            names = [str(v) for v in value] if isinstance(value, (list, tuple)) else [str(value)]
            if kernel_suffix:
                names = [KERNEL_FLAVOUR_RE.sub(lambda m: m.group(1) + kernel_suffix, n) for n in names]
            add("native", names)
            if swap:
                add("swap", names)
            add("repos", [repo] if isinstance(repo, str) else list(repo))
    return out


def alpi_support(matrix, distro, version, major):
    """Whether the distro is in the support matrix, and the matrix as text for the error.

    matrix: {distro: {min: N, max: N}} (major versions, inclusive) or {distro: {version: "26.04"}}
    (that exact distribution_version: Ubuntu's major is 26 for both 26.04 and 26.10), or a list of
    them ({version: ["24.04", "26.04"]}: two LTS releases, not the interim ones between).
    Returns {"supported": bool, "listed": "Fedora 41-45, AlmaLinux 10, Ubuntu 24.04 and 26.04"}.
    """
    def versions(entry):
        v = entry["version"]
        return [str(x) for x in v] if isinstance(v, (list, tuple)) else [str(v)]

    def text(name, entry):
        if "version" in entry:
            return f"{name} {' and '.join(versions(entry))}"
        lo, hi = entry["min"], entry["max"]
        return f"{name} {lo}" if lo == hi else f"{name} {lo}-{hi}"

    entry = (matrix or {}).get(distro)
    if entry is None:
        supported = False
    elif "version" in entry:
        supported = str(version) in versions(entry)
    else:
        supported = str(major).isdigit() and int(entry["min"]) <= int(major) <= int(entry["max"])
    return {"supported": supported,
            "listed": ", ".join(text(name, e) for name, e in (matrix or {}).items())}


def alpi_apt_components(text, components, release):
    """Add the missing components to the distro's own apt sources, in either format.

    text: /etc/apt/sources.list (one-line) or a deb822 .sources file. Only the entries whose suite
    is the release or one of its pockets (trixie, trixie-updates, trixie-security) change; cdrom:
    lines, comments and other repositories are kept as they are. Missing components are appended,
    the existing ones keep their order. Returns the new text (the same text when nothing is missing).
    """
    def ours(suite):
        return suite == release or suite.startswith(release + "-")

    def merged(present):
        return present + [c for c in components if c not in present]

    lines = str(text).split("\n")
    if any(re.match(r"(?i)^(Types|URIs|Suites):", l) for l in lines):
        # deb822: stanzas separated by blank lines; change Components where Suites is ours
        out, stanza = [], []
        for line in lines + [""]:
            if line.strip():
                stanza.append(line)
                continue
            suites = next((l.split(":", 1)[1].split() for l in stanza if re.match(r"(?i)^Suites:", l)), [])
            if any(ours(s) for s in suites):
                stanza = [f"Components: {' '.join(merged(l.split(':', 1)[1].split()))}"
                          if re.match(r"(?i)^Components:", l) else l for l in stanza]
            out.extend(stanza + [line])
            stanza = []
        return "\n".join(out[:-1])
    out = []
    for line in lines:
        m = re.match(r"^(deb(?:-src)?\s+(?:\[[^\]]*\]\s+)?)(\S+)\s+(\S+)((?:\s+\S+)*)\s*$", line)
        if m and not m.group(2).startswith("cdrom:") and ours(m.group(3)):
            line = f"{m.group(1)}{m.group(2)} {m.group(3)} {' '.join(merged(m.group(4).split()))}"
        out.append(line)
    return "\n".join(out)


def alpi_apt_simulation(lines):
    """Read the output of `apt-get install -s <names>` (LC_ALL=C).

    missing: names apt does not know ("Unable to locate package") or knows only as a name other
    packages refer to ("has no installation candidate"); apt reports them all and resolves
    nothing. unresolved: when nothing is missing, the "unmet dependencies" block and the other
    E: lines (no transaction was reached). W: lines are not errors.
    """
    lines = [str(l) for l in lines or []]
    missing = []
    for line in lines:
        m = re.match(r"^E: (?:Unable to locate package (\S+)|Package '([^']+)' has no installation candidate)", line)
        if m and (m.group(1) or m.group(2)) not in missing:
            missing.append(m.group(1) or m.group(2))
    if missing:
        return {"missing": missing, "unresolved": []}
    unresolved, block = [], False
    for line in lines:
        if line.startswith("The following packages have unmet dependencies:"):
            block = True
        elif line.startswith("E: "):
            block = False
            unresolved.append(line)
        elif block and line.strip():
            unresolved.append(line.strip())
    return {"missing": [], "unresolved": unresolved}


def alpi_feature_ids(feature_packages, flags):
    """Package ids of the features that are on (feature_packages: feature -> list of ids)."""
    ids = []
    for name, pkgs in (feature_packages or {}).items():
        if flags.get(name):
            ids.extend(i for i in pkgs or [] if i not in ids)
    return ids


def alpi_repos(definitions, always, needed):
    """Order the repositories to enable: 'always' first (in its order), then the needed ones.

    Returns {"enabled": [definition + {"id": ...}, ...], "unknown": [ids with no definition]}.
    """
    enabled, unknown, seen = [], [], set()
    for rid in list(always or []) + list(needed or []):
        if rid in seen:
            continue
        seen.add(rid)
        if rid in (definitions or {}):
            enabled.append(dict(definitions[rid], id=rid))
        else:
            unknown.append(rid)
    return {"enabled": enabled, "unknown": unknown}


def alpi_canonical(ids, aliases=None):
    """Map ids through the aliases (raw prefixed names are kept as they are)."""
    aliases = aliases or {}
    return [aliases.get(str(i), str(i)) for i in ids or []]


def alpi_features(merged, hardware, detected):
    """Turn merged feature settings into booleans.

    Hardware features follow detection: 'auto' (or true) is on only when the hardware was
    detected, false vetoes it. Other features are plain booleans.
    """
    out = {}
    for name, value in merged.items():
        if name in hardware:
            out[name] = bool(detected.get(name)) and value is not False
        else:
            out[name] = bool(value)
    return out


# First device ids of two generations, checked on 2026-12-31 against the ids Ubuntu's drivers list:
# 580 (the last branch for Maxwell, Pascal and Volta) starts at 0x1340 (GM108), 620-open at 0x1e02
# (TU102). Kepler and older sit below the first, every Turing and later GPU above the second.
NVIDIA_MAXWELL_FIRST_ID = 0x1340
NVIDIA_TURING_FIRST_ID = 0x1E00
NVIDIA_DEVICE_RE = re.compile(r"\[10de:([0-9a-f]{4})\]", re.IGNORECASE)


def _nvidia_all_below(lspci, first_id):
    """Whether `lspci -nn` output has NVIDIA device ids ("[10de:<device id>]"), all below first_id."""
    ids = [int(m, 16) for m in NVIDIA_DEVICE_RE.findall(str(lspci or ""))]
    return bool(ids) and all(i < first_id for i in ids)


def alpi_nvidia_pre_turing(lspci):
    """Whether every NVIDIA GPU in `lspci -nn` output (env_setup's gpu_info) predates Turing.

    Open kernel modules, and every branch after 580, drive only Turing and newer. False when no
    NVIDIA device id is found, or when any NVIDIA GPU is Turing or newer (that one is driven).
    """
    return _nvidia_all_below(lspci, NVIDIA_TURING_FIRST_ID)


def alpi_nvidia_pre_maxwell(lspci):
    """Whether every NVIDIA GPU in `lspci -nn` output predates Maxwell (Kepler and older).

    Not even the 580 branch drives those. False as in alpi_nvidia_pre_turing.
    """
    return _nvidia_all_below(lspci, NVIDIA_MAXWELL_FIRST_ID)


def alpi_nvidia_foreign(installed, patterns, allowed=None):
    """Installed packages from another NVIDIA driver source, sorted.

    installed: package names, one per line (`rpm -qa --qf '%{NAME}\\n'`) or a list. patterns:
    shell globs (fnmatch) naming the other sources' packages (nvidia_foreign_packages); allowed:
    exact names that match a pattern but belong to the distro's own driver (nvidia-kmod-common
    matches nvidia-kmod*).
    """
    names = installed.splitlines() if isinstance(installed, str) else list(installed or [])
    allowed = set(allowed or [])
    return sorted({
        n.strip() for n in names
        if n.strip() and n.strip() not in allowed
        and any(fnmatch.fnmatchcase(n.strip(), p) for p in patterns or [])
    })


def alpi_flatpak_overrides(layers, filesystem, selected, reset_if=None):
    """Merge Flatpak override layers and keep the apps that are selected.

    layers:     list of {app id: [flatpak override flags]} (repo, desktop, user), merged in order;
    filesystem: {app id: [folders]}, the user's folder grants, turned into --filesystem=<folder>;
    selected:   Flatpak app ids in the resolved sets (only those get overrides);
    reset_if:   {app id: text}: a selected app's override file is reset before its flags are
                applied when it contains that text (a workaround that no longer applies, such as
                the cedilla's XWayland flags). Those apps get an entry even without flags.
    Returns {"apply": [{"app", "flags", "reset_if"}], "skipped": [app ids not selected],
             "invalid": ["<app>: <flag>" for flags not starting with "--"]}.
    """
    merged = {}
    sources = list(layers or []) + [
        {app: ["--filesystem=" + str(f) for f in folders or []] for app, folders in (filesystem or {}).items()}
    ]
    for layer in sources:
        for app, flags in (layer or {}).items():
            out = merged.setdefault(str(app), [])
            out.extend(str(f) for f in flags or [] if str(f) not in out)
    reset_if = {str(app): str(text) for app, text in (reset_if or {}).items()}
    for app in reset_if:
        merged.setdefault(app, [])
    selected = set(selected or [])
    result = {"apply": [], "skipped": [], "invalid": []}
    for app, flags in merged.items():
        result["invalid"].extend(f"{app}: {f}" for f in flags if not f.startswith("--"))
        if app not in selected:
            result["skipped"].append(app)
        elif flags or app in reset_if:
            result["apply"].append({"app": app, "flags": flags, "reset_if": reset_if.get(app, "")})
    return result


def _version(text):
    """Upstream version numbers: a dpkg epoch ('4:') and the revision or release after the first
    '-' are dropped, so '4:6.6.6-0ubuntu0.1' reads as (6, 6, 6)."""
    upstream = re.sub(r"^\d+:", "", str(text).strip()).split("-", 1)[0]
    return tuple(int(n) for n in re.findall(r"\d+", upstream))


def alpi_cedilla_xwayland(setting, is_kde, kwin_version, below):
    """Whether the cedilla workaround runs Chromium/Electron apps on XWayland.

    On native Wayland they ignore ~/.XCompose under KWin 6.6 (EL10, Fedora 44 before its 6.7
    update) and type "ć". Only on KDE; setting (cedilla_xwayland): "auto" follows the KWin version
    (older than 'below'; no KWin installed means no), true/false force it on KDE.
    """
    if not is_kde or setting is False:
        return False
    if setting is True:
        return True
    return bool(_version(kwin_version)) and _version(kwin_version) < _version(below)


def _gib(size):
    return f"{size / 2**30:.1f} GiB"


def alpi_zram_plan(setting, swaps, zswap, generator, etc_conf, marker, hibernate, mem_mb):
    """What roles/memory does with zram, from what the machine already has.

    setting:   zram (auto/true/false);
    swaps:     stdout of 'swapon --show --raw --noheadings --bytes --output NAME,TYPE,SIZE,PRIO';
    zswap:     /sys/module/zswap/parameters/enabled ("Y"/"N"; "" when there is no zswap);
    generator: zram-generator is installed;
    etc_conf:  slurp result of /etc/systemd/zram-generator.conf ('content' when it exists); a
               file without the marker is the user's own configuration;
    hibernate: the machine hibernates, so its disk swap must hold all of RAM (zram cannot);
    mem_mb:    RAM size.
    A zram device that zram-generator did not make, or the user's own configuration, is left
    alone; so is zram while zswap is on (it would compress every page twice). auto says why in
    'notes'; true/false, which ALPI cannot honor there, get an 'error'.
    Returns {"state": "on"|"off"|"skip", "error", "notes", "summary", "zram", "disk",
             "own_mask": /etc/systemd/zram-generator.conf is ALPI's switch-off file,
             "mask": write that file (off, with zram-generator installed),
             "hibernate_reminder": hibernate is on and disk swap is smaller than RAM}.
    """
    zram, disk = [], []
    for line in str(swaps or "").splitlines():
        fields = line.split()
        if len(fields) < 4:
            continue
        name = fields[0].replace("\\x20", " ")
        dev = {"name": name, "type": fields[1], "size": int(fields[2]), "prio": int(fields[3])}
        (zram if re.fullmatch(r"/dev/zram\d+", name) else disk).append(dev)
    conf = None
    if isinstance(etc_conf, dict) and etc_conf.get("content") is not None:
        conf = base64.b64decode(etc_conf["content"]).decode(errors="replace")
    own_mask = conf is not None and marker in conf
    notes, error, state = [], "", "on"

    def leave(why):
        nonlocal state, error
        state = "skip"
        if setting == "auto":
            notes.append(why + " ALPI leaves it alone.")
        else:
            error = f"zram: {str(setting).lower()} cannot be applied: {why}"

    if conf is not None and not own_mask:
        leave("/etc/systemd/zram-generator.conf is your own zram configuration.")
    elif zram and not generator:
        leave(f"{', '.join(d['name'] for d in zram)} was set up by something other than zram-generator.")
    elif setting is False:
        state = "off"
    elif str(zswap).strip() == "Y":
        leave("zswap is on; with zram too, every swapped page would be compressed twice. To use "
              "zram, turn zswap off (kernel argument zswap.enabled=0).")

    ram = int(mem_mb) * 2**20
    disk_total = sum(d["size"] for d in disk)
    summary = [f"RAM {_gib(ram)}"]
    summary += [f"zram {d['name']}: {_gib(d['size'])}, priority {d['prio']}" for d in zram]
    summary += [f"disk swap {d['name']} ({d['type']}): {_gib(d['size'])}, priority {d['prio']}"
                for d in disk]
    if not zram and not disk:
        summary.append("no swap")
    summary.append(f"zram: {state}")
    if state == "on" and disk:
        notes.append("Disk swap stays: zram (priority 100) is used first, the disk when zram is full.")
    return {"state": state, "error": error, "notes": notes, "summary": summary, "zram": zram,
            "disk": disk, "own_mask": own_mask, "mask": state == "off" and generator,
            "hibernate_reminder": bool(hibernate) and disk_total < ram}


def _exec_flag(text, flag, add):
    """Add flag after the command of every Exec= line (once), or remove it from them."""
    out = []
    for line in text.splitlines(keepends=True):
        if line.startswith("Exec="):
            body = line.rstrip("\r\n")
            end = line[len(body):]
            words = body.split(" ")
            if add and flag not in words:
                words.insert(1, flag)
            elif not add:
                words = [w for w in words if w != flag]
            line = " ".join(words) + end
        out.append(line)
    return "".join(out)


def alpi_xwayland_entries(system, user, flag, enabled, marker):
    """What to do with the user's copies of system menu entries for the XWayland flag.

    system, user: slurp results (each with 'item', the entry's file name, and 'content' when the
    file exists) of /usr/share/applications/<name> and ~/.local/share/applications/<name>.
    A copy is ALPI's when it has the marker, or when it is the system entry plus the flag (AAPI
    made those, without a marker). On: ALPI's copy is rebuilt from the system entry (or removed
    when the app is gone); a user's own copy only gets the flag. Off: ALPI's copy is removed and
    the flag is taken out of a user's own copy.
    Returns [{"name", "state": "present"|"absent", "content"}] for files that must change.
    """
    def text(result):
        return base64.b64decode(result["content"]).decode() if result.get("content") else None

    users = {str(r["item"]): text(r) for r in user or []}
    plan = []
    for result in system or []:
        name, sys_text = str(result["item"]), text(result)
        usr = users.get(name)
        ours = usr is not None and (marker in usr or (sys_text is not None
                                                      and _exec_flag(usr, flag, False) == sys_text))
        if usr is None and not (enabled and sys_text is not None):
            continue
        if ours and not (enabled and sys_text is not None):
            plan.append({"name": name, "state": "absent", "content": ""})
            continue
        if enabled and (usr is None or ours):
            content = f"# {marker}\n" + _exec_flag(sys_text, flag, True)
        else:
            content = _exec_flag(usr, flag, enabled)
        if content != usr:
            plan.append({"name": name, "state": "present", "content": content})
    return plan


_STEAM_GPU_KEYS = ["PrefersNonDefaultGPU=true", "X-KDE-RunOnDiscreteGpu=true"]


def alpi_steam_launcher(system, user, enabled, marker):
    """What to do with the user's Steam launcher (~/.local/share/applications/steam.desktop).

    system, user: the system and user steam.desktop texts (None when missing). enabled: Steam
    should start on the NVIDIA GPU through the desktop (the driver selected, and a system launcher
    that does not ask for it, as Debian's and Ubuntu's). A launcher is ALPI's when it has the
    marker, or carries the PRIME offload variables (ALPI's and AFPI's old copies). Wanted: ALPI's
    copy is the system launcher plus PrefersNonDefaultGPU and X-KDE-RunOnDiscreteGpu in its
    [Desktop Entry], no variables; a user's own launcher is left alone. Not wanted: ALPI's goes.
    Returns {"state": "present"|"absent"|"keep", "content"}.
    """
    ours = user is not None and (marker in user or "Exec=env __NV_PRIME_RENDER_OFFLOAD=1 " in user)
    wanted = enabled and system is not None and _STEAM_GPU_KEYS[0] not in system
    if wanted and (user is None or ours):
        out, group = [f"# {marker}"], None
        for line in system.splitlines():
            if line.startswith("["):
                group = line.strip()
            if group == "[Desktop Entry]" and line.split("=", 1)[0] in ("PrefersNonDefaultGPU", "X-KDE-RunOnDiscreteGpu"):
                continue
            out.append(line)
            if line.strip() == "[Desktop Entry]":
                out.extend(_STEAM_GPU_KEYS)
        content = "\n".join(out) + "\n"
        return {"state": "keep" if content == user else "present", "content": content}
    if ours and not wanted:
        return {"state": "absent", "content": ""}
    return {"state": "keep", "content": ""}


def alpi_luks_aliases(volumes):
    """open-<name> / close-<name> zsh aliases for LUKS volumes ({name: LUKS UUID}).

    The partition is found by its UUID (/dev/disk/by-uuid/<UUID>), so renumbered disks do not
    matter; udisksctl names the unlocked device /dev/mapper/luks-<UUID>. Names and UUIDs are
    validated in tasks/env_setup.yml before this runs.
    """
    lines = []
    for name, uuid in (volumes or {}).items():
        dev, mapper = f"/dev/disk/by-uuid/{uuid}", f"/dev/mapper/luks-{uuid}"
        lines.append(f'alias open-{name}="udisksctl unlock -b {dev} && udisksctl mount -b {mapper}"')
        lines.append(f'alias close-{name}="udisksctl unmount -b {mapper} && udisksctl lock -b {dev}"')
    return "\n".join(lines)


def alpi_invalid_luks(volumes):
    """Entries of luks_volumes ({name: LUKS UUID}) that cannot make safe aliases, as "name: value"."""
    name_re = re.compile(r"[A-Za-z0-9_-]+")
    uuid_re = re.compile(r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
    return [f"{name}: {uuid}" for name, uuid in (volumes or {}).items()
            if not name_re.fullmatch(str(name)) or not uuid_re.fullmatch(str(uuid))]


def alpi_zsh_aliases(definitions, enabled, installed, root=False):
    """The alias lines for one .zshrc from the definitions ({name: {cmd, root, requires}},
    group_vars/all/zsh.yml), in their order.

    An alias is left out when switched off in enabled ({name: bool}, the picker's and custom.yml's
    choices), when its requires (a catalog id or feature) is not in installed, and in root's
    .zshrc (root=True) unless its definition says root: true. Single-quoted, so the command is
    expanded when the alias runs.
    """
    lines = []
    for name, d in (definitions or {}).items():
        if not (enabled or {}).get(name, True) or (root and not d.get("root")):
            continue
        if d.get("requires") and d["requires"] not in (installed or []):
            continue
        cmd = str(d["cmd"]).replace("'", "'\\''")
        lines.append(f"alias {name}='{cmd}'")
    return "\n".join(lines)


def alpi_java_alternatives(offers, choices):
    """What 'update-alternatives --set' must change for a JDK's programs to be the default:
    [{name, path}] (roles/java).

    offers: grep's '<registry>/<name>:<path>' lines, the JDK's paths in the alternatives registry.
    On RPM, java's file also names the paths that follow it (keytool): only a path of the
    alternative's own name is a candidate. Adoptium's .deb offers jfr twice, the program in bin/
    and the directory lib/jfr: bin/ wins. choices: '<name> <auto|manual> <path>' lines
    (alternatives --list, update-alternatives --get-selections). One already set by hand to that
    path is left out; an automatic one is not, since a JDK installed later could take it.
    """
    current = {}
    for line in choices.splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3:
            current[parts[0]] = (parts[1], parts[2].strip())
    wanted = {}
    for line in offers.splitlines():
        registry, _, path = line.partition(":")
        name = registry.rsplit("/", 1)[-1]
        if path.endswith(f"/bin/{name}") or (path.endswith(f"/{name}") and name not in wanted):
            wanted[name] = path
    return [{"name": name, "path": path} for name, path in sorted(wanted.items())
            if current.get(name) != ("manual", path)]


def alpi_retired_aliases(choices, retired):
    """The features an alias choice ({alias: bool}) now stands for: retired ({alias: feature}) names
    the aliases that became features, so a choice saved before that still counts."""
    return {retired[name]: bool(on) for name, on in (choices or {}).items() if name in (retired or {})}


def alpi_pipx_name(spec):
    """The package name of a pipx/PyPI spec: "notebooklm-py[browser]" -> "notebooklm-py"."""
    return re.split(r"[\[<>=!~;@ ]", str(spec).strip(), maxsplit=1)[0]


def _pypi_key(name):
    """PyPI's normalized name (PEP 503): case, '-', '_' and '.' do not matter."""
    return re.sub(r"[-_.]+", "-", str(name)).lower()


def alpi_pipx_plan(listing, specs, inject=None, absent=None):
    """What roles/pipx must run, from the user's `pipx list --json` (pipx_spec_version 0.1, the
    same from pipx 1.4.3 on: Ubuntu 24.04's to the newest), so a run that changes nothing runs
    nothing. Installed apps are never reinstalled for a changed spec, as `pipx install` would not.

    listing: the parsed JSON, its text, or empty (pipx has never run for the user).
    specs: PyPI specs to have ("markitdown[all]"); inject: {app: [packages]}, only for apps
    installed or about to be; absent: app names to remove.
    Returns {"install": [specs], "inject": [{"app", "packages"}], "uninstall": [names]}.
    """
    if isinstance(listing, str):
        listing = json.loads(listing) if listing.strip() else {}
    venvs = {_pypi_key(k): v for k, v in ((listing or {}).get("venvs") or {}).items()}

    def injected(app):
        meta = (venvs.get(_pypi_key(app)) or {}).get("metadata") or {}
        return {_pypi_key(p) for p in meta.get("injected_packages") or {}}

    install = [s for s in specs or [] if _pypi_key(alpi_pipx_name(s)) not in venvs]
    wanted = {_pypi_key(alpi_pipx_name(s)) for s in specs or []}
    plan_inject = []
    for app, packages in (inject or {}).items():
        if _pypi_key(app) not in wanted:
            continue
        have = injected(app)
        missing = [p for p in packages or [] if _pypi_key(alpi_pipx_name(p)) not in have]
        if missing:
            plan_inject.append({"app": app, "packages": missing})
    uninstall = [n for n in absent or [] if _pypi_key(n) in venvs]
    return {"install": install, "inject": plan_inject, "uninstall": uninstall}


def alpi_appimage_release(manifest):
    """The AppImage in an electron-updater manifest (latest-linux.yml, already parsed).

    Returns {"version", "url", "sha512"} with the checksum in hex (the manifest has it in base64,
    get_url wants hex), or {"error": <message>} when there is no usable AppImage entry.
    """
    files = (manifest or {}).get("files") if isinstance(manifest, dict) else None
    entry = next((f for f in files or [] if isinstance(f, dict)
                  and str(f.get("url", "")).endswith(".AppImage")), None)
    if entry is None:
        return {"error": "no AppImage in the manifest's files"}
    try:
        digest = base64.b64decode(str(entry.get("sha512", "")), validate=True)
    except (binascii.Error, ValueError):
        digest = b""
    if len(digest) != 64:
        return {"error": f"no valid sha512 for {entry['url']}"}
    return {"version": str(manifest.get("version", "")), "url": str(entry["url"]), "sha512": digest.hex()}


def _release_asset(release, pattern):
    """The first asset of a release whose name matches 'pattern' (regex), or an error message."""
    try:
        regex = re.compile(str(pattern))
    except re.error as exc:
        return None, f"bad asset pattern {pattern!r}: {exc}"
    asset = next((a for a in release.get("assets") or [] if isinstance(a, dict)
                  and regex.search(str(a.get("name", ""))) and a.get("browser_download_url")), None)
    if asset is None:
        return None, f"no asset matching {pattern!r} in {release['tag_name']}"
    return asset, None


def alpi_github_release(release, pattern, checksum_pattern=""):
    """The asset of a release (the API's JSON, parsed) whose name matches 'pattern' (regex).

    GitHub, Gitea and Forgejo answer in the same shape (tag_name, assets[].browser_download_url);
    only GitHub publishes digests. Returns {"tag", "name", "url", "checksum"}: checksum is what
    get_url takes, the asset's digest ("sha256:<hex>"), else, with 'checksum_pattern', the URL
    of the asset holding its sha256 ("sha256:<url>", Gitea's .sha256 files), else "" (older
    GitHub assets, releases with no checksum). {"error": <message>} when the release has no tag,
    or no asset (or checksum asset) matching.
    """
    if not isinstance(release, dict) or not release.get("tag_name"):
        return {"error": "not a release (no tag_name)"}
    asset, error = _release_asset(release, pattern)
    if error:
        return {"error": error}
    digest = str(asset.get("digest") or "")
    checksum = digest if re.fullmatch(r"sha256:[0-9a-f]{64}", digest) else ""
    if not checksum and checksum_pattern:
        sums, error = _release_asset(release, checksum_pattern)
        if error:
            return {"error": error}
        checksum = "sha256:" + str(sums["browser_download_url"])
    return {"tag": str(release["tag_name"]), "name": str(asset["name"]),
            "url": str(asset["browser_download_url"]), "checksum": checksum}


def alpi_upstream_missing(results, sources):
    """Upstream source ids whose release lookup shows the source is wrong.

    results: the uri loop results of the release lookups (item = source id); sources:
    upstream_sources. A 404, or a 200 whose release has no asset matching the source's pattern
    (or its checksum_asset pattern), is missing; any other status (offline, rate limit) is not decided here.
    """
    missing = []
    for res in results or []:
        sid, status = res.get("item"), res.get("status")
        if status == 404:
            missing.append(sid)
        elif status == 200:
            try:
                release = json.loads(res.get("content") or "")
            except ValueError:
                release = None
            source = sources.get(sid) or {}
            if "error" in alpi_github_release(release, source.get("asset", ""),
                                              source.get("checksum_asset", "")):
                missing.append(sid)
    return missing


def alpi_upstream_package_current(query, tag):
    """Whether an installed package is the release 'tag' (roles/upstream, release_package).

    query: the output of upstream_package_query ("installed <version>"; anything else, empty
    included, means not installed). The version is compared with the tag without its leading
    'v'; a dpkg epoch ("1:") and a packaging revision ("-1") are dropped first.
    """
    query = str(query or "").strip()
    if not query.startswith("installed "):
        return False
    version = query[len("installed "):].strip()
    version = version.split(":", 1)[-1]
    want = str(tag or "").strip()
    want = want[1:] if want[:1] in ("v", "V") else want
    if not version or not want:
        return False
    return want in (version, version.rsplit("-", 1)[0])


def alpi_release_headers(url, token=""):
    """Headers for a release API query (roles/upstream, roles/packages' check).

    GitHub's JSON media type always; the token (upstream_github_token, from ALPI_GITHUB_TOKEN)
    as a Bearer header only when the URL is GitHub's API over https: unauthenticated calls are
    limited to 60 an hour per address, and the token must never reach another forge.
    """
    headers = {"Accept": "application/vnd.github+json"}
    token = str(token or "").strip()
    parts = urlsplit(str(url or ""))
    if token and parts.scheme == "https" and (parts.hostname or "").lower() == "api.github.com":
        headers["Authorization"] = "Bearer " + token
    return headers


_UUID_RE = re.compile(r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
# NetworkManager refuses ipv4.dns/ipv6.dns on these methods ("not allowed for 'method=…'"):
# that IP family is left alone
_DNS_NO_SERVERS = ("disabled", "ignore")
# nmcli -g's fields for alpi_dns_plan, one per line (the last is never empty)
DNS_FIELDS = ("ipv4.method", "ipv4.dns", "ipv4.ignore-auto-dns",
              "ipv6.method", "ipv6.dns", "ipv6.ignore-auto-dns")


def _nm_values(text):
    """One field of nmcli's -g output as a list: split on unescaped commas, then '\\:' and '\\\\'
    unescaped (IPv6 addresses come out as 2606\\:4700\\:…)."""
    out, cur, i, text = [], "", 0, str(text or "")
    while i < len(text):
        if text[i] == "\\" and i + 1 < len(text):
            cur, i = cur + text[i + 1], i + 2
            continue
        if text[i] == ",":
            out.append(cur)
            cur = ""
        else:
            cur += text[i]
        i += 1
    out.append(cur)
    return [v.strip() for v in out if v.strip()]


def _ip_key(value):
    """An address in a form that compares equal however it is written."""
    import ipaddress
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        return value


def alpi_dns_connections(custom, selection):
    """The connections roles/dns manages, as [{uuid, name}].

    custom (dns_connections in custom.yml: a list of UUIDs or {uuid: name}; None when unset)
    replaces selection (dns_connections_selection in selection.yml, {uuid: name}, written by the
    picker).
    """
    source = selection if custom is None else custom
    if isinstance(source, dict):
        items = [(str(u), str(n or u)) for u, n in source.items()]
    else:
        items = [(str(u), str(u)) for u in source or []]
    seen, out = set(), []
    for uuid, name in items:
        if uuid.lower() not in seen:
            seen.add(uuid.lower())
            out.append({"uuid": uuid, "name": name})
    return out


def alpi_dns_invalid(ipv4, ipv6, connections):
    """Messages for invalid DNS settings: dns_ipv4/dns_ipv6 must be lists of addresses of their
    family (at least one server in all), connections ([{uuid, name}]) must carry UUIDs."""
    import ipaddress
    errors = []
    for key, value, cls in (("dns_ipv4", ipv4, ipaddress.IPv4Address),
                            ("dns_ipv6", ipv6, ipaddress.IPv6Address)):
        if not isinstance(value, list):
            errors.append(f"{key} must be a list of addresses, not '{value}'.")
            continue
        bad = []
        for v in value:
            try:
                cls(str(v))
            except ValueError:
                bad.append(str(v))
        if bad:
            errors.append(f"{key} has invalid addresses: {', '.join(bad)}.")
    if not errors and not ipv4 and not ipv6:
        errors.append("dns_ipv4 and dns_ipv6 are both empty: no servers to set.")
    bad = [c["uuid"] for c in connections or [] if not _UUID_RE.fullmatch(c["uuid"])]
    if bad:
        errors.append(f"DNS connections must be NetworkManager UUIDs (nmcli -g UUID,NAME connection "
                      f"show): {', '.join(bad)}.")
    return errors


def alpi_dns_plan(reads, ipv4, ipv6, on, active=""):
    """What roles/dns changes on its connections.

    reads: the role's registered loop results, each with item {uuid, name}, rc and stdout (nmcli
    -g DNS_FIELDS connection show <uuid>; rc 10 = no such connection). active: nmcli -t -g
    UUID,DEVICE connection show --active. on: the dns feature.
    On: each IP family whose method allows servers gets its servers, in order, with
    ignore-auto-dns yes (a family with no servers configured is left alone). Off: a family that
    still has exactly these servers and ignore-auto-dns yes gets its own DNS back (servers
    cleared, ignore-auto-dns no); anything else is the user's and stays.
    Returns {modify: [{uuid, name, args, device}], missing: [names], kept: [names]}.
    """
    devices = {}
    for line in str(active or "").splitlines():
        uuid, _, device = line.partition(":")
        if device and uuid not in devices:
            devices[uuid] = device
    want = {"ipv4": [str(a) for a in ipv4 or []], "ipv6": [str(a) for a in ipv6 or []]}
    plan = {"modify": [], "missing": [], "kept": []}
    for r in reads or []:
        item = r["item"]
        if r.get("rc") != 0:
            plan["missing"].append(item["name"])
            continue
        lines = str(r.get("stdout", "")).split("\n")
        lines += [""] * (len(DNS_FIELDS) - len(lines))
        got = dict(zip(DNS_FIELDS, lines))
        args, kept = [], False
        for fam in ("ipv4", "ipv6"):
            servers = want[fam]
            if not servers or got[f"{fam}.method"].strip() in _DNS_NO_SERVERS:
                continue
            current = [_ip_key(v) for v in _nm_values(got[f"{fam}.dns"])]
            ignore = got[f"{fam}.ignore-auto-dns"].strip() == "yes"
            ours = current == [_ip_key(s) for s in servers] and ignore
            if on and not ours:
                args += [f"{fam}.dns", " ".join(servers), f"{fam}.ignore-auto-dns", "yes"]
            elif not on and ours:
                args += [f"{fam}.dns", "", f"{fam}.ignore-auto-dns", "no"]
            elif not on and (current or ignore):
                kept = True
        if args:
            plan["modify"].append({"uuid": item["uuid"], "name": item["name"], "args": args,
                                   "device": devices.get(item["uuid"], "")})
        if kept:
            plan["kept"].append(item["name"])
    return plan


def _jsonc(text):
    """JSON with // and /* */ comments and trailing commas (OpenCode's configuration)."""
    token = re.compile(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*.*?\*/', re.DOTALL)
    text = token.sub(lambda m: m.group() if m.group().startswith('"') else " ", text)
    comma = re.compile(r'"(?:\\.|[^"\\])*"|,(?=\s*[}\]])', re.DOTALL)
    text = comma.sub(lambda m: m.group() if m.group().startswith('"') else "", text)
    return json.loads(text) if text.strip() else {}


def _mcp_files(reads):
    """[(path, text or None)] from a slurp loop's results (None: no such file)."""
    return [(r["item"], base64.b64decode(r["content"]).decode() if "content" in r else None) for r in reads]


def _mcp_tables(agent, text):
    """The {name: entry} tables of one configuration file (ValueError when it cannot be read)."""
    if agent == "codex":
        import tomllib  # here: Python 3.11+, only on the controller

        return [tomllib.loads(text or "").get("mcp_servers") or {}]
    data = _jsonc(text or "")
    if not isinstance(data, dict):
        raise ValueError("not a JSON object")
    if agent != "opencode":
        return [data.get("mcpServers") or {}]
    # v2: mcp.servers; v1: the servers right under mcp
    old = data.get("mcp") or {}
    return [old.get("servers") or {}, {k: v for k, v in old.items() if k != "servers" and isinstance(v, dict)}]


def _mcp_entries(agent, files):
    return {name: entry for _, text in files for table in _mcp_tables(agent, text) for name, entry in table.items()}


def _mcp_definition(entry):
    """An agent's entry as {url} or {command: [...]}; None when it says anything more (a header, a
    variable, switched off): not what ALPI writes."""
    entry = {k: v for k, v in entry.items() if v not in (None, False, "", [], {})}
    if entry.pop("type", "http") not in ("http", "stdio", "remote", "local"):
        return None
    if entry.get("enabled") is True:
        del entry["enabled"]
    url = entry.pop("url", None) or entry.pop("serverUrl", None)
    command, args = entry.pop("command", None), entry.pop("args", [])
    if entry or bool(url) == bool(command):
        return None
    return {"url": url} if url else {"command": (command if isinstance(command, list) else [command]) + args}


def _mcp_without(agent, text, name):
    """The file's text without the server, or None when it cannot be rewritten safely."""
    if agent == "codex":
        out, skip = [], False
        for line in text.splitlines(keepends=True):
            header = line.strip()
            if header in (f"[mcp_servers.{name}]", f'[mcp_servers."{name}"]'):
                skip = True
                continue
            skip = skip and bool(header) and not header.startswith("[")
            if not skip:
                out.append(line)
        new = "".join(out)
        left = {k: v for k, v in _mcp_tables(agent, text)[0].items() if k != name}
        try:
            return new if _mcp_tables(agent, new)[0] == left else None
        except ValueError:
            return None
    try:
        data = json.loads(text)
    except ValueError:  # comments, which a rewrite would lose
        return None
    for table in (data["mcp"].get("servers") or {}, data["mcp"]):
        table.pop(name, None)
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def alpi_mcp_servers(servers, features, ids):
    """mcp_servers with 'on': the server's feature is on, and the catalog ids it needs (one or a list) are
    installed."""
    def needs(server):
        ids_needed = server.get("needs") or []
        return [ids_needed] if isinstance(ids_needed, str) else ids_needed

    return {name: {**s, "on": bool(features.get(s["feature"])) and all(i in ids for i in needs(s))}
            for name, s in servers.items()}


def alpi_mcp_plan(reads, agent, servers, record=None):
    """What to change in one AI agent's MCP servers (roles/mcp).

    reads: the slurp loop over the agent's files; servers: {name: {on, url | command}}; record: what
    ALPI added before, {name: {url} | {command}}. Only an entry that is still as recorded is
    changed (its definition moved on) or removed (off); one of the same name that differs, or that
    ALPI did not add, is the user's.
    Returns commands (argv lists), write ({path, content, new}, or {}), changes ({name: definition,
    None when removed}), kept, manual (names to remove by hand) and error.
    """
    record = record or {}
    plan = {"commands": [], "write": {}, "changes": {}, "kept": [], "manual": [], "error": ""}
    files = _mcp_files(reads)
    try:
        entries = _mcp_entries(agent, files)
    except (ValueError, AttributeError, TypeError) as err:
        plan["error"] = f"{agent}: its configuration could not be read, so its MCP servers were left alone ({type(err).__name__})."
        return plan
    texts = dict(files)
    # New servers go where the agent's own command would put them: the file there is
    path = next((p for p, text in files if text is not None), files[0][0])
    touched = None

    def add(name, want):
        if agent == "codex":
            # JSON's strings and lists are TOML's too
            text = texts[path] or ""
            lines = [f"[mcp_servers.{name}]"]
            if "url" in want:
                lines.append(f"url = {json.dumps(want['url'])}")
            else:
                lines += [f"command = {json.dumps(want['command'][0])}", f"args = {json.dumps(want['command'][1:])}"]
            gap = "" if not text else "\n" if text.endswith("\n") else "\n\n"
            texts[path] = text + gap + "\n".join(lines) + "\n"
            return True
        base = {"claude": ["claude", "mcp", "add", "-s", "user"], "agy": ["agy", "mcp", "add"],
                "opencode": ["opencode", "mcp", "add", "--global"]}[agent]
        if "command" in want:
            plan["commands"].append(base + [name, "--"] + want["command"])
        elif agent == "opencode":
            plan["commands"].append(base + ["--url", want["url"], name])
        else:
            plan["commands"].append(base + (["-t", "http"] if agent == "claude" else []) + [name, want["url"]])
        return False

    for name, server in servers.items():
        want = {k: server[k] for k in ("url", "command") if k in server}
        have = _mcp_definition(entries[name]) if name in entries else None
        ours = name in record and have == record[name]
        if server["on"] and name in entries and have != want and not ours:
            plan["kept"].append(name)
        if (server["on"] and have == want) or (name in entries and not ours) or (name not in entries and not server["on"]):
            continue
        if name in entries:
            if agent in ("claude", "agy"):
                plan["commands"].append([agent, "mcp", "remove"] + (["-s", "user"] if agent == "claude" else []) + [name])
            else:
                where = next(p for p, text in files if any(name in t for t in _mcp_tables(agent, text)))
                new = _mcp_without(agent, texts[where], name)
                if new is None:
                    plan["manual"].append(name)
                    continue
                texts[where], touched = new, where
        if server["on"] and add(name, want):
            touched = path
        plan["changes"][name] = want if server["on"] else None
    if touched:
        try:
            _mcp_tables(agent, texts[touched])
        except ValueError:  # e.g. mcp_servers as an inline table, which takes no more tables
            return dict(plan, commands=[], changes={}, manual=[],
                        error=f"{agent}: ALPI cannot add to this configuration, so its MCP servers were left alone.")
        plan["write"] = {"path": touched, "content": texts[touched], "new": dict(files)[touched] is None}
    return plan


def alpi_mcp_result(reads, agent, changes, record=None):
    """After alpi_mcp_plan's changes, from the files read again: {record: what is ALPI's now, failed: the
    names that did not end up as planned}."""
    try:
        entries = _mcp_entries(agent, _mcp_files(reads))
    except (ValueError, AttributeError, TypeError):
        return {"record": record or {}, "failed": sorted(changes)}
    now = {name: _mcp_definition(entry) for name, entry in entries.items()}
    failed = [n for n, want in changes.items() if (now.get(n) != want if want else n in entries)]
    ours = {**(record or {}), **{n: want for n, want in changes.items() if want}}
    return {"record": {n: d for n, d in ours.items() if now.get(n) == d}, "failed": sorted(failed)}


def alpi_warning(message):
    """The message, also printed at once as a warning: full-update hides 'ok' results
    (ANSIBLE_DISPLAY_OK_HOSTS), a debug's message with them. Not Display.warning(): since
    ansible-core 2.19 a task's warnings belong to its result and are hidden with it."""
    from ansible import constants  # here: pick.py loads this file without Ansible
    from ansible.utils.display import Display

    Display().display(f"[WARNING]: {message}", color=constants.COLOR_WARN)
    return message


class FilterModule(object):
    def filters(self):
        return {
            "alpi_resolve": alpi_resolve,
            "alpi_warning": alpi_warning,
            "alpi_support": alpi_support,
            "alpi_apt_components": alpi_apt_components,
            "alpi_apt_simulation": alpi_apt_simulation,
            "alpi_canonical": alpi_canonical,
            "alpi_features": alpi_features,
            "alpi_nvidia_pre_turing": alpi_nvidia_pre_turing,
            "alpi_nvidia_pre_maxwell": alpi_nvidia_pre_maxwell,
            "alpi_nvidia_foreign": alpi_nvidia_foreign,
            "alpi_repos": alpi_repos,
            "alpi_feature_ids": alpi_feature_ids,
            "alpi_flatpak_overrides": alpi_flatpak_overrides,
            "alpi_cedilla_xwayland": alpi_cedilla_xwayland,
            "alpi_zram_plan": alpi_zram_plan,
            "alpi_xwayland_entries": alpi_xwayland_entries,
            "alpi_steam_launcher": alpi_steam_launcher,
            "alpi_luks_aliases": alpi_luks_aliases,
            "alpi_invalid_luks": alpi_invalid_luks,
            "alpi_zsh_aliases": alpi_zsh_aliases,
            "alpi_java_alternatives": alpi_java_alternatives,
            "alpi_retired_aliases": alpi_retired_aliases,
            "alpi_pipx_name": alpi_pipx_name,
            "alpi_pipx_plan": alpi_pipx_plan,
            "alpi_appimage_release": alpi_appimage_release,
            "alpi_github_release": alpi_github_release,
            "alpi_upstream_missing": alpi_upstream_missing,
            "alpi_upstream_package_current": alpi_upstream_package_current,
            "alpi_release_headers": alpi_release_headers,
            "alpi_dns_connections": alpi_dns_connections,
            "alpi_dns_invalid": alpi_dns_invalid,
            "alpi_dns_plan": alpi_dns_plan,
            "alpi_mcp_plan": alpi_mcp_plan,
            "alpi_mcp_result": alpi_mcp_result,
            "alpi_mcp_servers": alpi_mcp_servers,
        }
