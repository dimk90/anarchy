#!/bin/bash
#
# Pick the power profile from the charger and the battery level:
#   charger attached      performance
#   on battery            balanced
#   on battery below 10%  power-saver
#
# Run by the [hooks] in power-profile.toml.
# Installed by install-desktop to ~/.config/noctalia/hooks/.

set -o nounset


LOW_BATTERY_PERCENT=10
# In the runtime directory, so the profile is applied again after a reboot
STATE_FILE="${XDG_RUNTIME_DIR:?}/noctalia-power-profile"

UPOWER='org.freedesktop.UPower'
UPOWER_PATH='/org/freedesktop/UPower'


main() {
    local on_battery is_present percent
    local profile previous=''

    # DisplayDevice is the system battery, without styluses, mice and headsets
    on_battery=$(get_upower_property "$UPOWER_PATH" "$UPOWER" 'OnBattery') || return 1
    is_present=$(get_upower_property "${UPOWER_PATH}/devices/DisplayDevice" "${UPOWER}.Device" 'IsPresent') || return 1
    percent=$(get_upower_property "${UPOWER_PATH}/devices/DisplayDevice" "${UPOWER}.Device" 'Percentage') || return 1

    # Leave a desktop PC alone
    [ "$is_present" = 'true' ] || return 0

    if [ "$on_battery" = 'false' ]; then
        profile='performance'
    elif (( ${percent%%.*} < LOW_BATTERY_PERCENT )); then
        profile='power-saver'
    else
        profile='balanced'
    fi

    # Hooks run on every 1% change. Switch only when the condition changes, to keep
    # a profile picked by hand.
    [[ -r $STATE_FILE ]] && previous=$(< "$STATE_FILE")
    [ "$profile" = "$previous" ] && return 0

    noctalia msg power-set "$profile" || return 1
    printf '%s\n' "$profile" > "$STATE_FILE"
}


## Internal

get_upower_property() {
    #
    # Print the value of a UPower D-Bus property.
    # Returns non-zero when UPower does not answer.
    #
    # Parameters:
    #   $1 - object_path - D-Bus object path.
    #   $2 - interface - D-Bus interface of the property.
    #   $3 - property - property name.
    #
    # Example:
    #   on_battery=$(get_upower_property "$UPOWER_PATH" "$UPOWER" 'OnBattery')
    #
    local object_path="$1"
    local interface="$2"
    local property="$3"
    local reply

    # The reply is the type and the value, like "d 95.5"
    reply=$(LC_ALL=C busctl get-property "$UPOWER" "$object_path" "$interface" "$property") || return 1
    printf '%s\n' "${reply#* }"
}


main "$@"
