-- Workspace helpers for Hyprland binds, loaded by hyprland.lua with require("workspaces")
--
-- Each monitor counts its own workspaces from 1 to 10. Hyprland workspace IDs are global,
-- so every monitor gets a block of IDs, left to right: the first monitor 1-10, the second 11-20
-- and so on. Binds take a slot (1-10) and add the block offset of the focused monitor.
-- Workspace rules pin each block to its monitor. Every workspace is renamed after its slot,
-- so the bar shows 1-10 on every monitor. A workspace on a monitor outside its block,
-- e.g. moved there by Hyprland after an unplug, is named after its ID instead.

local M = {}

local SLOTS = 10

-- Block offset per monitor name, refreshed by pin_blocks
local offsets = {}

-- Return the enabled, non-mirrored monitors sorted left to right, then top to bottom
local function get_sorted_monitors()
    local monitors = {}
    for _, monitor in ipairs(hl.get_monitors()) do
        if not monitor.is_mirror then
            table.insert(monitors, monitor)
        end
    end

    table.sort(monitors, function(a, b)
        if a.x ~= b.x then return a.x < b.x end
        return a.y < b.y
    end)
    return monitors
end

-- Return the workspace ID of a slot on the focused monitor
local function get_workspace_id(slot)
    local monitor = hl.get_active_monitor()
    local offset = monitor and offsets[monitor.name] or 0
    return offset + slot
end

-- Return the first empty slot after the active workspace on the focused monitor,
-- wrapping around inside the block. Return nil when every slot has windows
local function find_empty_slot()
    local first_id = get_workspace_id(1)
    local active = hl.get_active_workspace()
    local active_slot = active and active.id - first_id + 1 or 0

    for step = 1, SLOTS do
        local slot = (active_slot + step - 1) % SLOTS + 1
        local workspace = hl.get_workspace(tostring(first_id + slot - 1))
        if not workspace or workspace.windows == 0 then
            return slot
        end
    end
end

-- Switch a monitor to the first slot of its block when it shows an empty workspace
-- from another block. A newly connected monitor gets the first free workspace ID,
-- which can belong to another monitor
local function show_own_block(monitor, offset)
    local active = monitor.active_workspace
    if not active then return end

    local in_block = active.id > offset and active.id <= offset + SLOTS
    if not in_block and active.windows == 0 then
        monitor:set_workspace(tostring(offset + 1))
    end
end

-- Name a workspace after its slot when it is in its monitor's block, otherwise after its ID.
-- After an unplug, Hyprland moves workspaces to another monitor, and slot names would repeat there
local function name_workspace(workspace)
    if workspace.special or not workspace.monitor then return end

    local offset = offsets[workspace.monitor.name]
    if not offset then return end

    local in_block = workspace.id > offset and workspace.id <= offset + SLOTS
    local name = tostring(in_block and workspace.id - offset or workspace.id)
    if workspace.name ~= name then
        hl.dispatch(hl.dsp.workspace.rename({ workspace = tostring(workspace.id), name = name }))
    end
end

-- Assign blocks to the monitors and pin them with workspace rules.
-- Blocks can shift after an unplug, so every workspace is named again.
-- Rules with the same selector replace each other, so running it again does not pile them up.
-- Rules of an unplugged monitor stay, and Hyprland moves its workspaces back on replug.
local function pin_blocks()
    offsets = {}

    for index, monitor in ipairs(get_sorted_monitors()) do
        local offset = (index - 1) * SLOTS
        offsets[monitor.name] = offset

        -- No default_name here: Noctalia puts a rule's default_name over a workspace
        -- named after its ID, so the ID name of a moved workspace would never show
        for slot = 1, SLOTS do
            hl.workspace_rule({
                workspace = tostring(offset + slot),
                monitor   = monitor.name,
                default   = slot == 1,
            })
        end

        show_own_block(monitor, offset)
    end

    for _, workspace in ipairs(hl.get_workspaces()) do
        name_workspace(workspace)
    end
end

-- Return a bind function that sends the workspace ID of the picked slot to a dispatcher.
-- Does nothing when pick_slot returns nil
local function make_bind(dispatcher, pick_slot)
    return function()
        local slot = pick_slot()
        if slot then
            hl.dispatch(dispatcher({ workspace = get_workspace_id(slot) }))
        end
    end
end

-- Pin the workspace blocks now and again whenever monitors change, and name new and moved workspaces.
-- At startup no monitors exist yet, the events cover them
function M.setup()
    pin_blocks()
    hl.on("monitor.layout_changed", pin_blocks)
    hl.on("monitor.added", pin_blocks)
    hl.on("workspace.created", name_workspace)
    hl.on("workspace.move_to_monitor", name_workspace)
end

-- Return a bind function that focuses a slot (1-10) on the focused monitor
function M.focus(slot)
    return make_bind(hl.dsp.focus, function() return slot end)
end

-- Return a bind function that moves the active window to a slot (1-10) on the focused monitor
function M.move(slot)
    return make_bind(hl.dsp.window.move, function() return slot end)
end

-- Return a bind function that focuses the next empty slot on the focused monitor
function M.focus_empty()
    return make_bind(hl.dsp.focus, find_empty_slot)
end

-- Return a bind function that moves the active window to the next empty slot on the focused monitor
function M.move_empty()
    return make_bind(hl.dsp.window.move, find_empty_slot)
end

-- Return a bind function that goes to the next open workspace on the focused monitor
-- in the given direction (1 or -1) and stops at the first and last.
-- The "e+1" / "e-1" selectors wrap around instead
function M.scroll(step)
    return function()
        local current = hl.get_active_workspace()
        if not current or not current.monitor then return end

        local target
        for _, ws in ipairs(hl.get_workspaces()) do
            local same_monitor = ws.monitor and ws.monitor.id == current.monitor.id
            local ahead = (ws.id - current.id) * step > 0
            if not ws.special and same_monitor and ahead and (not target or (ws.id - target.id) * step < 0) then
                target = ws
            end
        end

        if target then
            hl.dispatch(hl.dsp.focus({ workspace = target.id }))
        end
    end
end

return M
