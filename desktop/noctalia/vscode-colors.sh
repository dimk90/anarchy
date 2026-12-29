#!/bin/bash
#
# Copy the colors rendered by Noctalia into VS Code settings.json, between the
# noctalia-begin and noctalia-end comments in workbench.colorCustomizations.
# Everything outside the comments stays unchanged.
#
# Run by the post_hook in vscode.toml.
# Installed by install-desktop to ~/.config/noctalia/hooks/.

set -o nounset
set -o pipefail


SETTINGS="${XDG_CONFIG_HOME:-$HOME/.config}/Code/User/settings.json"
# Same as output_path in vscode.toml
COLORS="${XDG_CACHE_HOME:-$HOME/.cache}/noctalia/vscode-colors.jsonc"


main() {
    [[ -f $SETTINGS && -s $COLORS ]] || return 0

    # Without exactly one ordered pair of markers sed could delete other settings
    local markers
    markers=$(grep -oE '// noctalia-(begin|end)' "$SETTINGS")
    if [[ $markers != $'// noctalia-begin\n// noctalia-end' ]]; then
        printf 'no valid noctalia markers in %s\n' "$SETTINGS" >&2
        return 1
    fi

    # Keep the line endings of settings.json
    local line_end=''
    grep -q $'\r$' "$SETTINGS" && line_end=$'\r'

    sed "s/\$/${line_end}/" "$COLORS" |
        sed -i --follow-symlinks                                 \
            -e '/\/\/ noctalia-begin/,/\/\/ noctalia-end/{//!d}' \
            -e '/\/\/ noctalia-begin/r /dev/stdin'               \
            "$SETTINGS"
}


main "$@"
