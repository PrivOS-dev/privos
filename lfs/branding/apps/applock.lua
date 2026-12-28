-- PrivOS app lock, the part inside the window manager. The shell loads it (shell/AppLock.qml) and tells it which apps are locked.
-- A window of a locked app goes to a hidden workspace before its first picture is drawn, and comes back to where it was when the PIN was
-- right. Which app a window belongs to: the control group that privos-run made for it, or else the class of the window.
-- What it says to the shell are events like "custom>>applock ask zen".
local M = privos_applock or {}
privos_applock = M
M.apps = M.apps or {}               -- id -> true: locked now; false: on the list, but open at the moment
M.classes = M.classes or {}         -- window class (small letters) -> id
M.back = M.back or {}               -- address of a hidden window -> the workspace it came from
if M.loaded then return end
M.loaded = true

local PLACE = "special:privoslock"

local function say(text) hl.dispatch(hl.dsp.event("applock " .. text)) end

local function away(w) return w.workspace ~= nil and w.workspace.name == PLACE end

-- the app of a window, when it is on the list
function M.owner(w)
    local class = M.classes[string.lower(w.class or "")] or M.classes[string.lower(w.initial_class or "")]
    if class and M.apps[class] then return class end
    local f = io.open(string.format("/proc/%d/cgroup", w.pid or 0), "r")
    if f then
        local id = string.match(f:read("a") or "", "/app%-([%w%._%-]+)%-%x%x%x%x%x%x%x%x%.scope")
        f:close()
        if id and M.apps[id] ~= nil then return id end
    end
    return class
end

local function hide(w)
    if away(w) then return end
    M.back[w.address] = w.workspace and w.workspace.addressable_name or nil
    hl.dispatch(hl.dsp.window.move({ workspace = PLACE, follow = false, window = w }))
end

-- how many windows every app of the list has: "applock windows zen=2 org.x.Y=1"
function M.report(gone)
    local n, text = {}, "windows"
    for _, w in ipairs(hl.get_windows()) do
        if w.address ~= gone then
            local id = M.owner(w)
            if id then n[id] = (n[id] or 0) + 1 end
        end
    end
    local ids = {}
    for id in pairs(n) do ids[#ids + 1] = id end
    table.sort(ids)
    for _, id in ipairs(ids) do text = text .. " " .. id .. "=" .. n[id] end
    say(text)
end

function M.set(apps, classes)
    M.apps, M.classes = apps, classes
    for _, w in ipairs(hl.get_windows()) do
        local id = M.owner(w)
        if id and M.apps[id] then hide(w) end
    end
    M.report()
end

-- the windows of an app come back; the last one gets the keyboard
function M.show(id)
    local last
    for _, w in ipairs(hl.get_windows()) do
        if away(w) and (id == nil or M.owner(w) == id) then
            local to = M.back[w.address]
            if not to then
                local here = hl.get_active_workspace()
                to = here and here.addressable_name or "1"
            end
            M.back[w.address] = nil
            hl.dispatch(hl.dsp.window.move({ workspace = to, follow = false, window = w }))
            last = w
        end
    end
    if last then hl.dispatch(hl.dsp.focus({ window = last })) end
end

local function look(w)
    local id = M.owner(w)
    if not id then return end
    if M.apps[id] then hide(w); say("ask " .. id) end
    M.report()
end
hl.on("window.open", look)
hl.on("window.class", function(w) if not away(w) then look(w) end end)
hl.on("window.close", function(w) if M.owner(w) then M.back[w.address] = nil; M.report(w.address) end end)

-- who else moves a hidden window, or opens the hidden workspace: it goes back at once
hl.on("window.move_to_workspace", function(w, ws)
    local id = M.owner(w)
    if id and M.apps[id] and ws and ws.name ~= PLACE then hide(w); say("ask " .. id) end
end)
hl.on("workspace.special_active", function(ws)
    if ws and ws.name == PLACE then
        hl.dispatch(hl.dsp.workspace.toggle_special("privoslock"))
        say("ask")
    end
end)

-- which app of the list is used at the moment ("-": none)
local using = "-"
hl.on("window.active", function(w)
    local id = w and M.owner(w) or "-"
    if id ~= using then using = id; say("use " .. id) end
end)
