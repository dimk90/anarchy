-- Noctalia Shell integration for Hyprland, loaded by hyprland.lua with require("shell")
-- Not named noctalia.lua: the Noctalia Hyprland color template writes and deletes that file
-- Source: https://docs.noctalia.dev/noctalia/compositor-settings/hyprland/

-- Each required file is a separate Lua scope, so hyprland.lua locals are not visible here
local mainMod = "SUPER"
local ipc     = "noctalia msg "


-------------------
---- AUTOSTART ----
-------------------

hl.on("hyprland.start", function()
    hl.exec_cmd("noctalia")
end)


---------------------
---- KEYBINDINGS ----
---------------------

-- "-- N. Name" headings and descriptions group and label binds in the keybind cheatsheet (SUPER + F1)

-- 6. Shell
hl.bind(mainMod .. " + Space", hl.dsp.exec_cmd(ipc .. "panel-toggle launcher"),                          { description = "Open launcher" })
hl.bind(mainMod .. " + S",     hl.dsp.exec_cmd(ipc .. "panel-toggle control-center"),                    { description = "Open control center" })
hl.bind(mainMod .. " + comma", hl.dsp.exec_cmd(ipc .. "settings-toggle"),                               { description = "Open settings" })
hl.bind(mainMod .. " + L",     hl.dsp.exec_cmd(ipc .. "session lock"),                                  { description = "Lock screen" })
hl.bind(mainMod .. " + F1",    hl.dsp.exec_cmd(ipc .. "panel-toggle kenn/keybind-cheatsheet:cheatsheet"), { description = "Show keybinds" })
hl.bind(mainMod .. " + slash", hl.dsp.exec_cmd(ipc .. "panel-toggle kenn/keybind-cheatsheet:cheatsheet"), { description = "Show keybinds" })
hl.bind("ALT + Tab",           hl.dsp.exec_cmd(ipc .. "window-switcher hold"),                          { description = "Switch windows" })
hl.bind("ALT + SHIFT + Tab",   hl.dsp.exec_cmd(ipc .. "window-switcher hold reverse"),                  { description = "Switch windows backwards" })

-- 7. Screenshots
-- Screenshots open the annotation editor to copy or save, see [shell.screenshot] in noctalia/config.toml
hl.bind("Print",         hl.dsp.exec_cmd(ipc .. "screenshot-region"),     { description = "Screenshot region" })
hl.bind("SHIFT + Print", hl.dsp.exec_cmd(ipc .. "screenshot-fullscreen"), { description = "Screenshot screen" })
hl.bind("ALT + Print",   hl.dsp.exec_cmd(ipc .. "screenshot-window"),     { description = "Screenshot window" })

-- 5. Media
-- Noctalia shows an OSD for these, the default wpctl/brightnessctl binds don't
hl.bind("XF86AudioRaiseVolume",  hl.dsp.exec_cmd(ipc .. "volume-up"),       { locked = true, repeating = true, description = "Volume up" })
hl.bind("XF86AudioLowerVolume",  hl.dsp.exec_cmd(ipc .. "volume-down"),     { locked = true, repeating = true, description = "Volume down" })
hl.bind("XF86AudioMute",         hl.dsp.exec_cmd(ipc .. "volume-mute"),     { locked = true, description = "Mute audio" })
hl.bind("XF86MonBrightnessUp",   hl.dsp.exec_cmd(ipc .. "brightness-up"),   { locked = true, repeating = true, description = "Brightness up" })
hl.bind("XF86MonBrightnessDown", hl.dsp.exec_cmd(ipc .. "brightness-down"), { locked = true, repeating = true, description = "Brightness down" })


---------------
---- RULES ----
---------------

hl.window_rule({
    name  = "noctalia-settings",
    match = { class = "dev.noctalia.Noctalia" },
    float = true,
    size  = "monitor_w*0.5625 monitor_h*0.85",
})

-- Noctalia animates its own surfaces, Hyprland layer animations on top of them cause glitches
hl.layer_rule({
    name  = "noctalia-no-anim",
    match = {
        namespace = "^noctalia-(bar-.+|notification|dock|panel|attached-panel|osd|window-switcher)$",
    },
    no_anim = true,
})
