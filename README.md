# Anarchy

[![License: BSD-3-Clause](https://img.shields.io/badge/License-BSD--3--Clause-blue.svg?style=flat-square)](https://opensource.org/licenses/BSD-3-Clause)
[![Deployed](https://img.shields.io/github/deployments/dimk90/anarchy/github-pages?label=Deployed&style=flat-square)](https://dimk90.github.io/anarchy/)

Highly disorganized personal configs and install scripts for Arch Linux.  


[![Open Aliases List](https://img.shields.io/badge/Open-Aliases_List-1793D1?style=for-the-badge)](doc/ALIASES.md)

> [!Note]
> Badges next to each heading list the distros the script is *tested* on.


## Configs


### wipe-disk ![Arch Linux](https://img.shields.io/badge/Arch_Linux-1793D1?style=flat-square&logo=archlinux&logoColor=white)

Pre-install cleanup: erase an existing install on the target disk before
running `configure-disk`. Must be run as root from the live USB. The script
scans available disks, asks the user to pick one, closes any leftover LUKS
mappers and stale mounts, then wipes signatures (`wipefs -a`), zaps the
partition table (`sgdisk --zap-all`), and issues a whole-device TRIM
(`blkdiscard -f`):
```bash
curl -fsSL https://dimk90.github.io/anarchy/wipe-disk | bash
```

This is destructive and irreversible — `wipefs`, `sgdisk --zap-all`, and
`blkdiscard` cannot be undone. Double-check the target disk before confirming.

### disk ![Arch Linux](https://img.shields.io/badge/Arch_Linux-1793D1?style=flat-square&logo=archlinux&logoColor=white)

Partition the target disk and prepare mount points for an Arch install
(GPT + LUKS2 + btrfs subvolumes). Must be run as root from the live USB.
The script scans available disks, asks the user to pick one, refuses to
proceed unless the disk is empty, and runs `genfstab` at the end:
```bash
curl -fsSL https://dimk90.github.io/anarchy/configure-disk | bash
```

Resulting layout:

| Part | Size     | Encryption | Filesystem | Label    | Subvolume         | Mount point        |
| :--: | :------- | :--------- | :--------- | :------- | :---------------- | :----------------- |
|  p1  | 6 GiB    | —          | FAT32      | —        | —                 | `/boot`            |
|  p2  | rest     | LUKS2      | btrfs      | `rootfs` | `@`               | `/`                |
|  p2  | (shared) | LUKS2      | btrfs      | `rootfs` | `@home`           | `/home`            |
|  p2  | (shared) | LUKS2      | btrfs      | `rootfs` | `@home-snapshots` | `/home/.snapshots` |
|  p2  | (shared) | LUKS2      | btrfs      | `rootfs` | `@log`            | `/var/log`         |
|  p2  | (shared) | LUKS2      | btrfs      | `rootfs` | `@cache`          | `/var/cache`       |
|  p2  | (shared) | LUKS2      | btrfs      | `rootfs` | `@snapshots`      | `/.snapshots`      |

The snapshot holders `@snapshots` and `@home-snapshots` are optional and picked
in a menu. The encrypted partition is opened as `/dev/mapper/cryptroot`.
Btrfs is mounted with `noatime,ssd,discard=async,commit=120,compress=zstd:1,space_cache=v2`.

### boot ![Arch Linux](https://img.shields.io/badge/Arch_Linux-1793D1?style=flat-square&logo=archlinux&logoColor=white)

Set up UEFI boot for an encrypted Arch install. Both targets are selectable:
a Unified Kernel Image (UKI) that unlocks the LUKS root from
`/etc/crypttab`, and an EDK2 UEFI Shell entry for low-level diagnostics. Must be run
from inside the chroot with the ESP mounted at `/boot`. The script
switches `mkinitcpio` to systemd-flavor HOOKS, writes
`/etc/kernel/cmdline` and the `x-initrd.attach` root line in `/etc/crypttab`, builds the UKI via
`mkinitcpio -P`, and registers entries in NVRAM via `efibootmgr`:
```bash
curl -fsSL https://dimk90.github.io/anarchy/configure-boot | bash
```

CPU microcode is bundled into the UKI by mkinitcpio's `microcode` hook
(`intel-ucode` on Intel; AMD/other vendors must install microcode
manually). The preset also emits a split `initramfs-linux.img` (paired
with `vmlinuz-linux` + microcode) that `configure-snapshots` consumes for
the snapshot boot path.

### snapshots ![Arch Linux](https://img.shields.io/badge/Arch_Linux-1793D1?style=flat-square&logo=archlinux&logoColor=white)

Set up btrfs snapshots with boot-to-snapshot recovery. Installs the
Limine bootloader (registered as a separate NVRAM entry, ordered *after*
the UKI so the UKI stays the default), its AUR companion
`limine-snapper-sync`, and `snapper` +
`snap-pac`. Both targets are selectable: a `root` config (pacman-triggered
via snap-pac, no timeline, 20-snapshot rollback window) and a `home` config
(timeline-driven — daily/weekly/monthly), provisioning the
`@snapshots`/`@home-snapshots` holder subvolumes and their fstab entries
if missing. Must be run as a non-root user (AUR tools can't build as root):
```bash
curl -fsSL https://dimk90.github.io/anarchy/configure-snapshots | bash
```

Fills the Limine `//Current` snapshot-boot template's cmdline from
`/etc/kernel/cmdline`, installs `post.d` hooks that strip `resume=` from
snapshot entries (and optionally flatten their submenus), enables
`limine-snapper-sync.service` (turns each new snapshot into a Limine boot
entry) and, for `home`, `snapper-timeline.timer`. Requires the
`configure-disk` layout (open `cryptroot`, btrfs `subvol=@`), the UKI and
`/etc/kernel/cmdline` from `configure-boot`, and `yay` or
`paru` (`install-aur`). The Limine theme (monochrome HiDPI menu with a
selectable bitmap font) is optional.

Only `root` snapshots boot through Limine, so deselecting that target skips
the whole bootloader half — a `home`-only run needs neither UEFI, nor a UKI,
nor an AUR helper, and configures just snapper plus its timers.

### tpm ![Arch Linux](https://img.shields.io/badge/Arch_Linux-1793D1?style=flat-square&logo=archlinux&logoColor=white)

Set up Secure Boot with own `sbctl` keys and unlock the LUKS volume through the
TPM2 without a passphrase. The script reads the Secure Boot state and runs the matching
stage, so it is run several times with firmware changes in between:
```bash
curl -fsSL https://dimk90.github.io/anarchy/configure-tpm | bash
```

1. **Setup Mode**: the firmware has no own keys yet. The script asks to erase
   the Secure Boot settings in firmware setup and re-run.
2. **Secure Boot**: creates and enrolls the keys signs the UKI, and sets up Limine under Secure Boot with
   `limine-entry-tool`. Then asks to enforce Secure Boot in firmware setup and re-run.
3. **TPM**: creates a PCR 11 signing key with `ukify`, adds
   `tpm2-device=auto` to `/etc/crypttab`, rebuilds the signed UKI,
   and enrolls a TPM2 key bound to PCR 7 and signed PCR 11.

Requires UEFI, a TPM2, the UKI from `configure-boot`, Limine from `configure-snapshots`, and
`yay` or `paru` (`install-aur`). Must be run as a non-root user.

### user ![Arch Linux](https://img.shields.io/badge/Arch_Linux-1793D1?style=flat-square&logo=archlinux&logoColor=white)

Create a new user with home dir, optional `/opt/<user>` workspace, and
an optional btrfs `@<user>-cache` subvolume mounted at `~/.cache` (no-CoW
via inherited `+C` attribute). Prompts for username and password, always
creates the user account, and asks which of the two optional steps
(workspace and cache subvolume) to run (both selected by default):
```bash
curl -fsSL https://dimk90.github.io/anarchy/create-user | bash
```

Run **before** the user's first login — apps populate `~/.cache` on
startup, and switching to a subvolume after that requires moving files.

### drivers ![Arch Linux](https://img.shields.io/badge/Arch_Linux-1793D1?style=flat-square&logo=archlinux&logoColor=white)

Install hardware drivers grouped by category — Video (mesa + Intel GPU),
Input (libinput + IIO sensors), Power (tuned), Audio (PipeWire + ALSA),
Bluetooth (BlueZ + iwd), and Expansion (webcam, removable drives, MTP/PTP).
The script asks which categories to install (all selected by default) and
enables the relevant systemd services (`tuned`, `bluetooth`):
```bash
curl -fsSL https://dimk90.github.io/anarchy/install-drivers | bash
```

Vendor-specific GPU packages are installed only on Intel CPUs; AMD/NVIDIA
hosts get `mesa` plus a warning to install vendor drivers manually.

On Intel HDA cards the Audio category also adds a card profile with analog and
HDMI outputs at the same time, so an HDMI monitor shows up as an audio output.

### vconsole ![Arch Linux](https://img.shields.io/badge/Arch_Linux-1793D1?style=flat-square&logo=archlinux&logoColor=white)

Configure the virtual console. Each item is selectable: locale, keymap,
HiDPI font (terminus, spleen, or profont), and GPM mouse support for
copy/paste:
```bash
curl -fsSL https://dimk90.github.io/anarchy/configure-vconsole | bash
```

### micro ![Arch Linux](https://img.shields.io/badge/Arch_Linux-1793D1?style=flat-square&logo=archlinux&logoColor=white) ![Ubuntu 24.04 LTS](https://img.shields.io/badge/Ubuntu_24.04_LTS-E95420?style=flat-square&logo=ubuntu&logoColor=white)

Install and configure the Micro text editor — settings, keybindings, default
editor, `EDITOR` passthrough for `sudo`, and clipboard support. The keybindings add a `movelines` Lua plugin that
fixes the view not scrolling when a selection is moved up past the top edge with
Alt+Up:
```bash
curl -fsSL https://dimk90.github.io/anarchy/install-micro | bash
```

### tmux ![Arch Linux](https://img.shields.io/badge/Arch_Linux-1793D1?style=flat-square&logo=archlinux&logoColor=white)

Install tmux with a config for extended keys, true color, mouse, scrollbars and
new panes in the current directory. An old `~/.tmux.conf` is moved to a backup:
```bash
curl -fsSL https://dimk90.github.io/anarchy/install-tmux | bash
```

### pacman ![Arch Linux](https://img.shields.io/badge/Arch_Linux-1793D1?style=flat-square&logo=archlinux&logoColor=white)

Configure pacman. Each step is selectable: enable colors (plus a
`pacman --color=always` alias), enable the progress bar, set up `reflector`
for automatic mirror ranking, and refresh the mirrorlist:
```bash
curl -fsSL https://dimk90.github.io/anarchy/configure-pacman | bash
```

### aur ![Arch Linux](https://img.shields.io/badge/Arch_Linux-1793D1?style=flat-square&logo=archlinux&logoColor=white)

Install AUR helpers and switch them to [VAUR](https://vaur.butterfly.so/), a verified subset
of the AUR. Each item is selectable: `yay` and VAUR are pre-selected, `paru` is not.
Must be run as a non-root user:
```bash
curl -fsSL https://dimk90.github.io/anarchy/install-aur | bash
```

### alias ![Arch Linux](https://img.shields.io/badge/Arch_Linux-1793D1?style=flat-square&logo=archlinux&logoColor=white) ![Ubuntu 24.04 LTS](https://img.shields.io/badge/Ubuntu_24.04_LTS-E95420?style=flat-square&logo=ubuntu&logoColor=white)

Configure aliases for common commands, listed in [doc/ALIASES.md](doc/ALIASES.md):
```bash
curl -fsSL https://dimk90.github.io/anarchy/configure-alias | bash
```

### git ![Arch Linux](https://img.shields.io/badge/Arch_Linux-1793D1?style=flat-square&logo=archlinux&logoColor=white)

Configure the global git settings. Each item is selectable: user and email, `develop` as
the default branch, `EDITOR` as the editor, no pager for `git branch`, no line ending
conversion, long paths, fast-forward only pull with autostash, automatic upstream on push,
and Git LFS. Installs `git` and `git-lfs` if they are missing:
```bash
curl -fsSL https://dimk90.github.io/anarchy/configure-git | bash
```

### zram ![Arch Linux](https://img.shields.io/badge/Arch_Linux-1793D1?style=flat-square&logo=archlinux&logoColor=white)

Configure zram using `zram-generator`:
```bash
curl -fsSL https://dimk90.github.io/anarchy/configure-zram | bash
```

### swap ![Arch Linux](https://img.shields.io/badge/Arch_Linux-1793D1?style=flat-square&logo=archlinux&logoColor=white)

Create a btrfs `@swap` subvolume at `/swap`, allocate a RAM-sized swap
file via `btrfs filesystem mkswapfile`, and optionally configure
hibernation (`resume=UUID=… resume_offset=…` appended to the UKI cmdline
+ `mkinitcpio -P` rebuild):
```bash
curl -fsSL https://dimk90.github.io/anarchy/configure-swap | bash
```

Disk swap is registered with `pri=10` so it sits below zram (`pri=100`
from `zram-generator.conf`) and only takes overflow plus the hibernation
image. Requires an open `/dev/mapper/cryptroot` btrfs filesystem;
hibernation also requires `/etc/kernel/cmdline` from `configure-boot`.

### prompt ![Arch Linux](https://img.shields.io/badge/Arch_Linux-1793D1?style=flat-square&logo=archlinux&logoColor=white) ![Ubuntu 24.04 LTS](https://img.shields.io/badge/Ubuntu_24.04_LTS-E95420?style=flat-square&logo=ubuntu&logoColor=white)

Install and configure `starship` prompt with a TERM-aware fallback for the
Linux console and a nerd-font variant for modern terminals. The theme
(`pure`, `capsule`, or `pure-text`) is picked up front. Fonts, fish tweaks
(colors, greeting, text selection), and bash key bindings are opt-out
components:
```bash
curl -fsSL https://dimk90.github.io/anarchy/configure-prompt | bash
```

### font ![Arch Linux](https://img.shields.io/badge/Arch_Linux-1793D1?style=flat-square&logo=archlinux&logoColor=white)

Install the bundled fonts from [font/](font/Versions.md): Iosevka Code,
Iosevka Term, Iosevka Text, and Noto Color Emoji. Each font is selectable.
Fonts are installed system-wide to `/usr/local/share/fonts`:
```bash
curl -fsSL https://dimk90.github.io/anarchy/install-font | bash
```

### desktop ![Arch Linux](https://img.shields.io/badge/Arch_Linux-1793D1?style=flat-square&logo=archlinux&logoColor=white)

Install and configure a [Hyprland](https://hypr.land/) desktop with Noctalia Shell.
Optional items are selectable: Noto fonts, Ghostty, the Luciole file manager, `imv` and `mpv`
for pictures and video, GNOME Keyring, Noctalia Greeter, a lock screen layout for all connected monitors, VS Code backgrounds that
follow the wallpaper palette, a keyboard layout switcher (off by default), automatic power profiles (on by
default only on laptops), and a Plymouth boot splash (needs `configure-boot`). Iosevka as the default font is offered when `install-font` has
already installed it. Must be run as a non-root user:
```bash
curl -fsSL https://dimk90.github.io/anarchy/install-desktop | bash
```

Keybinds are listed in [doc/desktop-keybinds.pdf](doc/desktop-keybinds.pdf), or press
`SUPER + F1` on the desktop.

### modern-cli ![Arch Linux](https://img.shields.io/badge/Arch_Linux-1793D1?style=flat-square&logo=archlinux&logoColor=white) ![Ubuntu 24.04 LTS](https://img.shields.io/badge/Ubuntu_24.04_LTS-E95420?style=flat-square&logo=ubuntu&logoColor=white)

Install and configure modern CLI replacements (`zoxide`, `bat`, `fd`, `ripgrep`,
`eza`, `fzf`, `git-delta`, `tldr`, `less`, `bash-completion`) with aliases, shell
integrations, and color themes for bash and fish. Dependencies of the selected
tools are added automatically (`git-delta` → `fzf` → `fd`, `eza`, `bat`):
```bash
curl -fsSL https://dimk90.github.io/anarchy/install-modern-cli | bash
```

### pi ![Arch Linux](https://img.shields.io/badge/Arch_Linux-1793D1?style=flat-square&logo=archlinux&logoColor=white)

Install the [pi](https://www.npmjs.com/package/@earendil-works/pi-coding-agent)
coding agent via `npm` (global prefix `~/.local`, no sudo needed) and its
configs from [agents/](agents/). Each config group is selectable: settings,
keybindings, extension settings, skills, global `AGENTS.md`, and CLI completions:
```bash
curl -fsSL https://dimk90.github.io/anarchy/configure-pi | bash
```

### ufw ![Arch Linux](https://img.shields.io/badge/Arch_Linux-1793D1?style=flat-square&logo=archlinux&logoColor=white)

Install and enable the [ufw](https://wiki.archlinux.org/title/Uncomplicated_Firewall) firewall:
incoming connections are denied, outgoing are allowed. Finds services that need rules and asks
about each one: SSH (rate limited), UxPlay and CUPS (local subnet only). Existing rules are kept.
The order doesn't matter: `configure-apple` and `configure-print` add the same rules themselves
when `ufw` is already active:
```bash
curl -fsSL https://dimk90.github.io/anarchy/install-ufw | bash
```

### apple ![Arch Linux](https://img.shields.io/badge/Arch_Linux-1793D1?style=flat-square&logo=archlinux&logoColor=white)

Set up iPhone features. Each one is selectable:

**Screen Mirroring** over the local network with
[UxPlay](https://github.com/FDH2/UxPlay), an AirPlay receiver. Installs `uxplay-git`
from the AUR, writes `~/.config/uxplayrc` with the hostname as the AirPlay name, and
opens the mDNS and UxPlay ports for the local subnet if `ufw` is active.
Asks for a fixed 4-digit pin, which the iPhone needs on the first connection. Enables the
`uxplay` user service, so UxPlay starts with the graphical session. Requires `yay` or `paru`
(`install-aur`) and NetworkManager.

**USB File Access** with `gvfs-afc`, which shows iPhone photos, videos and app documents
in a file manager with GVfs support, such as Luciole. GVfs doesn't list the photo storage
itself, so a udev rule and the `mount-iphone-media` user service mount it on connection.

Must be run as a non-root user:
```bash
curl -fsSL https://dimk90.github.io/anarchy/configure-apple | bash
```

For file access, connect the unlocked iPhone by USB, tap **Trust** and open
**\<name\>'s iPhone** in the file manager. The plain **iPhone** entry is the camera
connection and may be empty.

For mirroring, pick the hostname in Control Center → Screen Mirroring. UxPlay
reads the IP address only at start, so restart it after switching to another network:
`systemctl --user restart uxplay`.

### print ![Arch Linux](https://img.shields.io/badge/Arch_Linux-1793D1?style=flat-square&logo=archlinux&logoColor=white)

Set up printing to a network printer with AirPrint or IPP Everywhere, no driver needed.
Installs CUPS and Avahi, finds printers over mDNS, adds the one you pick and makes it
the default. Sets the paper size to A4 and opens the mDNS port for the local subnet if `ufw`
is active.
`install-desktop` enables the Noctalia
[Printers](https://noctalia.dev/plugins/community/printers) plugin, which shows the print queue in the bar:
```bash
curl -fsSL https://dimk90.github.io/anarchy/configure-print | bash
```

Turn the printer on before running the script. If it isn't found, the script suggests starting
the connection setup on the printer (e.g. Smartphone Connect on Epson) and can search again.


## Tools


### Limine Theme Editor

Preview and edit the Limine boot menu theme online. It can also show the 16-colour
fallback text console. Colours, font and scale are editable, and the conf is
exported with its comments kept:

[![Open Limine Theme Editor](https://img.shields.io/badge/Open-Limine_Theme_Editor-1793D1?style=for-the-badge)](https://dimk90.github.io/anarchy/boot/limine-theme.html)

### Font Report Generator

Build a self-contained HTML report of the glyphs in one or more fonts:
playground, metrics, OpenType features, ligatures, Unicode blocks, and Nerd Font
icons. Needs only [uv](https://docs.astral.sh/uv/). Details in
[font/font-report.md](font/font-report.md):
```bash
uv run https://dimk90.github.io/anarchy/font/font-report.py <font.ttc|ttf|otf|woff|woff2>... [report.html]
```


## Tests


### color-test16

Test standard ANSI colors 0-15 (3 & 4 bit mode):
```bash
curl -fsSL https://dimk90.github.io/anarchy/color-test16 | bash
```

### color-test256

Test 256 colors (8-bit mode):
```bash
curl -fsSL https://dimk90.github.io/anarchy/color-test256 | bash
```

### color-test-common

Test colors from `common` lib:
```bash
curl -fsSL https://dimk90.github.io/anarchy/color-test-common | bash
```


### color-gum

Test colors selected for `gum`:
```bash
curl -fsSL https://dimk90.github.io/anarchy/color-gum | bash
```
