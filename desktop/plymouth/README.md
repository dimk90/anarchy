# Plymouth Theme

`arch-white-on-black` is a white Arch logo on a black screen, with a progress bar and
a LUKS passphrase prompt. No script installs it: `install-desktop` sets up Plymouth with
its default theme.

| Loading | Passphrase |
|---|---|
| ![Loading](arch-white-on-black/preview-loading.gif) | ![Passphrase](arch-white-on-black/preview-passphrase.png) |

## Install

Needs the `plymouth` package. Run from the repo root, also after every change to the theme:

```bash
sudo install -Dm644 -t /usr/share/plymouth/themes/arch-white-on-black desktop/plymouth/arch-white-on-black/{arch-white-on-black.*,logo.png,progress_bar.png,entry.png,bullet.png}
sudo plymouth-set-default-theme arch-white-on-black
```

The `preview-*` images are left out, because the whole theme directory goes into the initramfs.

This is enough for the preview. The boot screen uses the copy in the initramfs, so it changes
only after the next rebuild, with `sudo mkinitcpio -P` or a kernel update. With Limine
snapshots, run `sudo limine-snapper-sync` after `mkinitcpio -P`.

To return to the default theme, run `sudo plymouth-set-default-theme --reset` and rebuild
the same way.

## Preview

Plymouth draws directly to the screen, so run the preview from a text console, not from
a terminal on the desktop:

1. Save your work and press `Ctrl+Alt+F1`, then log in.
2. Run one of the commands below.
3. Press `Ctrl+Alt+F7` to return to the desktop.

The commands show the selected theme. Check it with `plymouth-set-default-theme`.

### Loading

Shows the logo and the progress bar for 5 seconds:

```bash
sudo sh -c '
    plymouthd --mode=boot --kernel-command-line="quiet splash"
    plymouth show-splash
    sleep 5
    plymouth quit
'
```

### Passphrase

Shows the prompt until you press `Enter`, then the progress bar for 2 seconds.
Type any text, it is not checked or saved:

```bash
sudo sh -c '
    plymouthd --mode=boot --kernel-command-line="quiet splash"
    plymouth show-splash
    plymouth ask-for-password --prompt="Please enter passphrase for disk cryptroot" > /dev/null
    sleep 2
    plymouth quit
'
```

If the screen stays on the splash, switch to another console with `Ctrl+Alt+F2`,
log in and run `sudo plymouth quit`.
