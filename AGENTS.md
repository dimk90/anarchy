# AGENTS.md

Guidance for AI coding agents working in this repository.

## Project Overview

Anarchy is a personal Arch Linux configuration and automation repository.
It contains shell scripts that install and configure CLI tools, fonts, and system settings.
Scripts are deployed via GitHub Pages and invoked remotely with `curl -fsSL https://dimk90.github.io/anarchy/<script-name> | bash`.

## Architecture

### `common` Library

The central shared library (~1200 lines, versioned via `COMMON_VERSION`) sourced by all scripts.
Provides:
- ANSI color definitions and styled output (gum integration)
- Logging, error handling, and assertions
- File operations (backup, line replacement, config parameter setting)
- Environment management (persistent env vars and aliases across bash/fish)
- Package management wrappers (pacman)
- Interactive TUI functions (gum-based spinners, inputs, permission requests)

Scripts download and source `common` dynamically:
```bash
COMMON=$(curl -fsSL "https://dimk90.github.io/anarchy/common")
source <(echo "$COMMON")
```

When reading `common` yourself, use the local file at the repo root — the published URL lags local edits.

Bump `COMMON_VERSION` only for new features or behavior-affecting changes (new helper, changed contract).
It's shown to users at script start as a "what changed" signal — routine refactors, tweaks,
and doc edits ship without a bump.

`CHANGELOG.md` tracks `common` and nothing else. Write an entry only when you bump
`COMMON_VERSION`, in the same commit: a new dated version heading on top in the file's
existing format, items grouped under `### New` / `### Changed` / `### Fixed`.
`common` changes that don't bump the version, and changes to scripts, config assets
or docs, get no entry.

### Script Pattern

All install/configure scripts share one skeleton: strict mode, source `common` via curl,
helper functions, gum-based interactive `main` with assert-based error handling.
The full pattern — skeleton, output flow, helpers, privilege handling —
lives in the `anarchy-script` skill (`.agents/skills/anarchy-script/SKILL.md`);
use it for any script authoring or editing.

Esc in any `gum` menu or input means "stop": the script must exit without making
further changes, never fall back to a default and continue. Details in the skill's
Selection Menus section.

### Directory Layout

- Root scripts: `install-*`, `configure-*`, `create-user`, and `wipe-disk` are the executable entry points
- `common`: Shared shell library (a file, not a directory)
- `.agents/`: Skills for agents working *on this repo* (e.g. `anarchy-script`)
- `agents/`: Personal AI agent config and skills, installed *onto the target system*
- `apple/`: systemd user drop-in that starts UxPlay with the graphical session (`uxplay-session.conf`), and a udev rule, user service and script that mount iPhone media storage on USB connection (`90-iphone-media.rules`, `mount-iphone-media.service`, `mount-iphone-media`)
- `audio/`: ALSA card profile set and WirePlumber rule that show analog and HDMI outputs at once on Intel HDA
- `boot/`: Limine bootloader config, kernel cmdline, pacman hooks
- `cli/`: Config files for bat, eza, fzf helpers, git theming
- `desktop/`: Desktop configs for `install-desktop`
  - `hypr/`: Hyprland config (`hyprland.lua`), workspace bind helpers (`workspaces.lua`) and Noctalia integration (`shell.lua`, not `noctalia.lua`, which the Noctalia Hyprland color template owns). `hyprland.lua` also loads `languages.lua` (keyboard layouts), which `install-desktop` writes from the selected languages, and the user-owned `user.lua`, which is never installed, if they exist, and last `hyprland-settings.lua`, which the Hyprland Settings Noctalia plugin owns and `install-desktop` only creates empty
  - `noctalia/`: Noctalia Shell config (`config.toml`), Noctalia Greeter config (`greeter.toml`), the lock screen layout that `install-desktop` repeats for each connected monitor (`lockscreen-template.toml`), and the optional hook that switches the power profile by charger and battery level (`power-profile.sh`, run by the `[hooks]` in `power-profile.toml`), and the optional template for VS Code backgrounds (`vscode.toml`, `vscode-colors.jsonc`) with the hook that copies the rendered colors into `settings.json` (`vscode-colors.sh`), and the optional template for LibreWolf colors (`librewolf.toml`, `librewolf-colors.json`)
  - `librewolf/`: LibreWolf policy that installs the Pywalfox extension (`overlay.json`), the script that merges it with the packaged policies (`librewolf-policies-merge`) and the pacman hook that runs the script on every update (`librewolf-policies.hook`)
  - `ghostty/`: Ghostty config (`config.ghostty`) and its font include (`fonts.ghostty`)
  - `luciole/`: Luciole file manager settings (`settings.toml`)
  - `imv/`: imv config (`config`) that binds `Esc` to quit and `Ctrl+E` to the Noctalia annotator
  - `mpv/`: mpv config (`mpv.conf`) and key binds (`input.conf`)
  - `fontconfig/`: fontconfig defaults (`50-iosevka.conf`)
  - `greetd/`: greetd systemd drop-in that hides the VT 7 cursor (`hide-cursor.conf`)
  - `plymouth/`: Plymouth theme (`arch-white-on-black/`) with a LUKS passphrase prompt, kept for manual install. `install-desktop` uses the default Plymouth theme instead
  - `wayland-sessions/`: Hyprland session for Noctalia Greeter that hides startup output (`hyprland.desktop`)
- `doc/`: Step-by-step Arch install guides
  - `ALIASES.md` lists every alias, function and abbr the scripts install — update it when a script adds, changes or removes one
  - `guides/` is a local symlink to the user's Obsidian notes with the install guides, not tracked in the repo.
    After changing a script or its config assets, suggest the matching update for the guide note that covers it,
    and edit the note only after the user confirms
- `font/`: Iosevka, Nerd Symbols, Noto Emoji fonts; `font/limine/` and `font/psf/` hold console/boot-menu fonts
- `marimo/`: Marimo notebook config (`pyproject.toml`) and custom CSS styles
- `micro/`: Micro editor keybindings, settings, and plugins
- `prompt/`: Shell prompt theme variants (TOML), selector scripts, fish key bindings
- `snapper/`: Snapper systemd drop-ins (daily timeline creation)
- `sudo/`: Sudoers drop-ins (proxy and editor env passthrough)
- `tmux/`: tmux config (`tmux.conf`)
- `vconsole/`: Custom keyboard layout map
- `zram/`: Compressed RAM disk config

## Testing

**Never run `install-*`, `configure-*`, `create-user`, or `wipe-disk` to try out a change.**
They act on the real machine — replacing or removing existing configs, installing packages,
rewriting bootloader/fstab/disk state — and most of it isn't reversible.

Verify by reading the code, plus `bash -n <script>` and `shellcheck -x <script>`
(`-x` follows `source` into the local `common`, otherwise you get false SC1091/SC2086 notes).

If something genuinely has to execute, test a **small isolated piece** —
one `common` helper or one `action_*` call — not a whole script, and point it
at **decoy files** in a temp dir instead of real targets like `/etc/...` or `~/.config/...`.
Put such scratch harnesses in `test.*` at the repo root; `.gitignore` already
covers that pattern, so they stay unpublished.

Only the color test scripts are safe to run as-is:
```bash
./color-test16          # 16 ANSI colors
./color-test256         # 256 colors
./color-test-common     # Colors from common lib
./color-gum             # Gum framework colors
```

## Writing Conventions

- **Title Case headers**: `printf_section` titles and markdown headers (in `doc/`, skills, README)
  use English Title Case — capitalize major words, lowercase articles/prepositions
  (e.g. "Install Packages", "Files and Env", "Set Up the User"). Doesn't apply to
  commit messages, comments, or log lines.
- **Concise markdown, no duplication**: in guides (`doc/`), state each fact or
  explanation exactly once — cross-link the canonical spot instead of re-explaining;
  keep a single source of truth for values.
- **Verify against official docs**: before suggesting a CLI flag, command sequence,
  or multi-component design (boot, encryption, filesystems, snapshots), check
  the official docs/man pages — flag existence, step compatibility, and each
  component's support for its assigned role. Don't rely on recall.

## Commit Convention

Commits use the format: `[scope] Description` where scope matches the affected area.
Reuse an existing scope — list them by frequency with:
```bash
git log --format='%s' | grep -oP '^\[[^]]+\]' | sort | uniq -c | sort -rn
```
Most used: `[common]`, `[modern-cli]`, `[font]`, `[agents]`, `[prompt]`, `[micro]`, `[configure-disk]`, `[vconsole]`, `[boot]`, `[doc]`.

Some areas have both a bare and a `configure-`-prefixed scope (`[vconsole]` / `[configure-vconsole]`, `[boot]` / `[configure-boot]`) —
match whatever that area's most recent commits used, don't invent a third variant.

## Deployment

The repository is served as a static GitHub Pages site — `.nojekyll` at the root disables Jekyll,
so every tracked file is published byte-for-byte at its own path. Scripts are fetched raw from the pages URL, so:
- Every file in root must be valid for direct shell execution, `index.html` aside
- Don't drop scratch files at the repo root — they get published (except gitignored `test.*`, see [Testing](#testing))
- New asset directories are reachable at `https://dimk90.github.io/anarchy/<dir>/<file>` automatically, no build step
- `.md` files (`README.md`, skills, docs) are served as-is, front matter included — no HTML rendering, no `.html` variants
- `index.html` only redirects the site root to the GitHub repo; without it `/` would 404
- `*.ttf`, `*.otf` and `*.ttc` are stored in Git LFS, and Pages serves only their LFS pointer.
  Scripts download them from `https://github.com/dimk90/anarchy/raw/refs/heads/main/font/...` instead
