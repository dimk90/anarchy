-- Workspace helpers for Hyprland binds, loaded by hyprland.lua with require("workspaces")

local M = {}

-- Return a bind function that goes to the next open workspace in the given direction
-- (1 or -1) and stops at the first and last. The "e+1" / "e-1" selectors wrap around instead
function M.scroll(step)
    return function()
        local current = hl.get_active_workspace()
        if not current then return end

        local target
        for _, ws in ipairs(hl.get_workspaces()) do
            local ahead = (ws.id - current.id) * step > 0
            if not ws.special and ahead and (not target or (ws.id - target.id) * step < 0) then
                target = ws
            end
        end

        if target then
            hl.dispatch(hl.dsp.focus({ workspace = target.id }))
        end
    end
end

return M
