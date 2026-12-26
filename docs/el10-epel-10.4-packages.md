# AlmaLinux 10.3: replace packages installed from EPEL 10.4

`almalinux-repos` 10.2 shipped a dnf variable (`/etc/dnf/vars/stream`) that made EPEL serve CentOS
Stream's packages, built for 10.4. AlmaLinux dropped it in 10.3-15 and ALPI updates that package
before it uses EPEL, but neither changes what is already installed. dnf treats `el10_4` as newer
than `el10_3`, so the packages stay until they are replaced by hand, as below.

For AlmaLinux 10.3 only. On 10.4, `el10_4` packages are the right ones.

Checked on 2026-12-26 on the work machine (KDE, 268 packages) up to the preview (step 3). Not yet
run for real: update this line once it has been.

## 1. Check the cause is gone

```bash
cat /etc/almalinux-release      # 10.3
rpm -q almalinux-repos          # 10.3-15 or newer
ls /etc/dnf/vars/stream         # "No such file or directory"
```

If the file is still there, update the package first, then check again:

```bash
sudo dnf upgrade almalinux-repos
```

## 2. List the packages

```bash
rpm -qa --qf '%{NAME} %{RELEASE}\n' | awk '/el10_4/{print $1}' | sort -u > ~/el104.txt
wc -l ~/el104.txt
```

**0 lines: stop here, there is nothing to do.** With an empty list, `dnf distro-sync` would sync the
whole system. The commands below start with `[ -s ~/el104.txt ] &&` to prevent that.

## 3. Preview (changes nothing)

```bash
sudo dnf clean metadata
[ -s ~/el104.txt ] && sudo dnf distro-sync --assumeno $(cat ~/el104.txt) 2>&1 | tee ~/sync.txt
grep -nE 'Problem|Removing|^Install |^Upgrade |^Downgrade |^Remove ' ~/sync.txt
```

"Operation aborted" at the end is expected. Go on only if:

- `Downgrade` is about the number of lines in `~/el104.txt`;
- there is no `Problem`, `Removing` or `Remove` line;
- the kernel and the NVIDIA driver are not in the list.

On the work machine: 268 downgrades, 1 install (`perl-Pod-Html`), no removals, 533 MB. Of those, 263
keep the same version and build number. These go back: `uv`, `intel-vpl-gpu-rt`, `perltidy`,
`libwmf-lite`, `libmodplug`.

## 4. Run it in tmux, from a text console

This replaces Plasma and KWin, so do not run it in a Konsole window: if the desktop session ends, it
can take the terminal and dnf with it. tmux keeps dnf running if the console is closed.

1. Install tmux while still in the desktop: `sudo dnf install tmux`
2. Save your work, close the apps and log out of Plasma.
3. Press **Ctrl+Alt+F3** and log in with your user (not root).
4. Start a named session:

   ```bash
   tmux new -s epel
   ```

5. Inside it, run:

   ```bash
   [ -s ~/el104.txt ] && sudo dnf distro-sync $(cat ~/el104.txt)
   ```

6. Compare the summary with the preview and answer `y`. Do not power off or press Ctrl+C while it
   runs.

tmux keys (press **Ctrl+b**, release, then the key):

| Action | How |
|---|---|
| Leave it running and get the shell back | `Ctrl+b`, then `d` |
| Return to it, also after logging in again | `tmux attach -t epel` |
| List the sessions | `tmux ls` |
| Scroll back | `Ctrl+b`, then `[`; arrows or PgUp; `q` to leave |
| Close it when dnf has finished | `exit` |

## 5. Check, then reboot

Still in tmux:

```bash
rpm -qa | grep -c el10_4       # 0
sudo dnf check                 # no output
sudo dnf upgrade --assumeno    # offers no el10_4 package
```

If `dnf check` reports a problem, sort it out before rebooting. If all is well:

```bash
sudo reboot
```

Then check that you can log in to Plasma and that Konsole and Dolphin open, and delete the lists:
`rm ~/el104.txt ~/sync.txt`. If `packages_skip` was set in ALPI's `custom.yml` as a workaround for
this, remove it.

## If something goes wrong

- **The console closed or you got disconnected:** log in again and run `tmux attach -t epel`.
- **dnf was interrupted:** repeat steps 2 and 3, then step 4 with the new list. If `sudo dnf check`
  reports duplicates, look at `sudo dnf remove --duplicates --assumeno` before running it for real.
- **Plasma does not start after the reboot:** press Ctrl+Alt+F3, log in, and look at
  `sudo dnf check`, `sudo dnf history info last` and `journalctl -b -p err`.
- **Do not count on `dnf history undo`:** many of the exact 10.4 builds are no longer in EPEL (about 97
  of the 268 on 2026-12-26). Repair towards 10.3 instead.
