-- Noctalia Shell integration for Hyprland, loaded by hyprland.lua with require("noctalia")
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

hl.bind(mainMod .. " + Space", hl.dsp.exec_cmd(ipc .. "panel-toggle launcher"))
hl.bind(mainMod .. " + S",     hl.dsp.exec_cmd(ipc .. "panel-toggle control-center"))
hl.bind(mainMod .. " + comma", hl.dsp.exec_cmd(ipc .. "settings-toggle"))
hl.bind("ALT + Tab",           hl.dsp.exec_cmd(ipc .. "window-switcher hold"))
hl.bind("ALT + SHIFT + Tab",   hl.dsp.exec_cmd(ipc .. "window-switcher hold reverse"))
hl.bind(mainMod .. " + F1",    hl.dsp.exec_cmd(ipc .. "panel-toggle kenn/keybind-cheatsheet:cheatsheet"))

-- Screenshots are saved to ~/Pictures and copied to the clipboard, see [shell.screenshot] in the Noctalia docs
hl.bind("Print",         hl.dsp.exec_cmd(ipc .. "screenshot-region"))
hl.bind("SHIFT + Print", hl.dsp.exec_cmd(ipc .. "screenshot-fullscreen"))
hl.bind("ALT + Print",   hl.dsp.exec_cmd(ipc .. "screenshot-window"))

-- Noctalia shows an OSD for these, the default wpctl/brightnessctl binds don't
hl.bind("XF86AudioRaiseVolume",  hl.dsp.exec_cmd(ipc .. "volume-up"),       { locked = true, repeating = true })
hl.bind("XF86AudioLowerVolume",  hl.dsp.exec_cmd(ipc .. "volume-down"),     { locked = true, repeating = true })
hl.bind("XF86AudioMute",         hl.dsp.exec_cmd(ipc .. "volume-mute"),     { locked = true })
hl.bind("XF86MonBrightnessUp",   hl.dsp.exec_cmd(ipc .. "brightness-up"),   { locked = true, repeating = true })
hl.bind("XF86MonBrightnessDown", hl.dsp.exec_cmd(ipc .. "brightness-down"), { locked = true, repeating = true })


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
