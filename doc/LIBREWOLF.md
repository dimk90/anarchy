# LibreWolf

Notes on LibreWolf settings that differ from its defaults.

## Overrides File

LibreWolf reads `librewolf.overrides.cfg` on every start, after its own `librewolf.cfg`.
The file applies to all profiles. With the XDG paths it lives in:

```
~/.config/librewolf/librewolf/librewolf.overrides.cfg
```

Other locations are listed in the [LibreWolf settings docs](https://librewolf.net/docs/settings/).
The file is JavaScript:

- `defaultPref(name, value)` sets the default. A value set in Settings or `about:config` still wins.
- `pref(name, value)` forces the value on every start.

Current content:

```js
// Restore previous windows and tabs on startup
defaultPref("browser.startup.page", 3);
```

To check that the file is loaded, open `about:config` and search for the pref.
Values set with `defaultPref()` are not shown in bold.

## Policies

`install-desktop` (**Palette Sync - LibreWolf**) installs the Pywalfox extension with a policy.
Noctalia sends its colors to this extension.

LibreWolf doesn't merge policy files. When `/etc/librewolf/policies/policies.json` exists, it ignores the packaged
`/usr/lib/librewolf/distribution/policies.json`, which installs uBlock Origin and turns telemetry off.
So `librewolf-policies-merge` writes the `/etc` file from the packaged one and `overlay.json`,
and a pacman hook runs it on every LibreWolf update.

To add a policy, edit `/etc/librewolf/policies/overlay.json` and merge again:

```bash
sudo librewolf-policies-merge
```

A re-run of `install-desktop` with the item selected replaces `overlay.json` and keeps the old one
as `.bakN`. Without the item, the script leaves the file as it is, unless you choose to remove it.
Removal makes no backup.
Check the result in `about:policies`.

## Stay Logged in to Selected Sites

LibreWolf deletes cookies and site data when it closes.
To keep a login, the site must be in the exceptions list of the **clear data when closed** setting
(Settings → Privacy & Security → History, or Browsing data in the new settings layout).

The cookie **Allow** exceptions in Cookies and Site Data → Manage Exceptions are **not** enough.
Since Firefox 161 (LibreWolf 161), shutdown cleanup keeps only sites with a `persist-data-on-shutdown` permission,
and only the history exceptions list creates it.
See Mozilla [bug 2098794](https://bugzilla.mozilla.org/show_bug.cgi?id=2098794) and bug 2065902.

Add every host the login uses, for example:

| Site   | Exceptions                                          |
|--------|-----------------------------------------------------|
| GitHub | `https://github.com`                                |
| Google | `https://google.com`, `https://accounts.google.com` |

To see which sites are kept, query `permissions.sqlite` while LibreWolf is closed:

```bash
sqlite3 ~/.config/librewolf/librewolf/*.default-release/permissions.sqlite \
  "select origin from moz_perms where type = 'persist-data-on-shutdown'"
```

Don't set `browser.sessionstore.privacy_level` to `0` to fix lost logins.
It doesn't help, and it saves session cookies and form data of all sites in session restore.
