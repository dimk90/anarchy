# Aliases

Aliases, functions and abbreviations the scripts install.
Aliases set by `alias_set_permanent` work in bash and fish, also after `sudo`.

| Alias            | Description                                                   | Script               |
|------------------|---------------------------------------------------------------|----------------------|
| `cd`             | Jump to a directory with zoxide (`j`)                         | `install-modern-cli` |
| `cdi`            | Pick a directory interactively with zoxide (`ji`)             | `install-modern-cli` |
| `cat`            | Show files with syntax highlighting (`bat`)                   | `install-modern-cli` |
| `grep`           | Search text with ripgrep (`rg`)                               | `install-modern-cli` |
| `ls`             | List files with `eza`                                         | `install-modern-cli` |
| `ll`             | Long list of all files, with icons, directories first         | `install-modern-cli` |
| `lh`             | `ll` for hidden files only                                    | `install-modern-cli` |
| `ll-size`        | `ll` with total directory sizes                               | `install-modern-cli` |
| `lt`             | `ll` as a tree, 2 levels deep                                 | `install-modern-cli` |
| `lt-size`        | `lt` with total directory sizes                               | `install-modern-cli` |
| `help`           | Colorized `--help` output of a command (fish only)            | `install-modern-cli` |
| `--help`         | Pipe help output to `bat` for colors (fish abbr)              | `install-modern-cli` |
| `fzf-fd`         | Search files with `fd` and fzf                                | `install-modern-cli` |
| `fzf-ps`         | Search processes with fzf                                     | `install-modern-cli` |
| `fzf-history`    | Search command history with fzf                               | `install-modern-cli` |
| `fzf-env`        | Search environment variables with fzf                         | `install-modern-cli` |
| `fzf-git-log`    | Search git log with fzf                                       | `install-modern-cli` |
| `fzf-git-status` | Search git status with fzf                                    | `install-modern-cli` |
| `less`           | `less` with colors, mouse, smart search and 4-wide tabs       | `configure-alias`    |
| `df`             | Disk usage with file system types, no `tmpfs`/`squashfs`      | `configure-alias`    |
| `jerr`           | Errors from the current boot                                  | `configure-alias`    |
| `jwarn`          | Warnings and errors from the current boot                     | `configure-alias`    |
| `jkern`          | Kernel messages from the current boot                         | `configure-alias`    |
| `jf`             | Follow new journal entries                                    | `configure-alias`    |
| `snap-imp-ls`    | List important snapshots of all snapper configs               | `configure-alias`    |
| `snap-imp-root`  | Create an important `root` snapshot: `snap-imp-root "msg"`    | `configure-alias`    |
| `snap-imp-home`  | Create an important `home` snapshot: `snap-imp-home "msg"`    | `configure-alias`    |
| `unset`          | Erase variables, like bash `unset` (fish only)                | `configure-alias`    |
| `pacman`         | `pacman` with colors also in a pipe                           | `configure-pacman`   |
| `yay`            | `yay` with colors also in a pipe                              | `install-yay`        |
