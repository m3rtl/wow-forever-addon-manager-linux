-- Kern: Ereignisse, gespeicherte Daten, Liste der Addons, An- und Abschalten.
-- Regel: nichts hier darf einen Fehler werfen; alles Unsichere laeuft ueber pcall.
local ADDON, ns = ...
local L = ns.L
local tinsert = table.insert

ns.addon = ADDON
ns.DEFAULTS = { chat = true, record = true }

function ns.isSecret(v)
    if issecretvalue then
        local ok, r = pcall(issecretvalue, v)
        if ok and r then return true end
    end
    if canaccessvalue then
        local ok, r = pcall(canaccessvalue, v)
        if ok and not r then return true end
    end
    return false
end

-- Gekuerzter Text ohne zerschnittene UTF-8-Zeichen; Secret-Werte werden nie gespeichert.
function ns.str(v, limit)
    if v == nil or ns.isSecret(v) then return nil end
    local ok, s = pcall(tostring, v)
    if not ok or type(s) ~= "string" then return nil end
    limit = limit or 1000
    if #s <= limit then return s end
    s = s:sub(1, limit)
    local i = #s
    while i > 1 and s:byte(i) >= 0x80 and s:byte(i) <= 0xBF do i = i - 1 end
    local lead = s:byte(i)
    local need = lead >= 0xF0 and 4 or lead >= 0xE0 and 3 or lead >= 0xC0 and 2 or 1
    if #s - i + 1 < need then s = s:sub(1, i - 1) end
    return s
end

-- Farb- und Linkcodes entfernen, "|" entschaerfen.
function ns.plain(s)
    if type(s) ~= "string" then return s end
    s = s:gsub("|c%x%x%x%x%x%x%x%x", ""):gsub("|r", ""):gsub("|T.-|t", ""):gsub("|H.-|h", ""):gsub("|h", "")
    return (s:gsub("|", "||"))
end

function ns.now()
    local ok, t = pcall(time)
    if ok and type(t) == "number" then return t end
    return 0
end

function ns.inCombat()
    if InCombatLockdown then
        local ok, r = pcall(InCombatLockdown)
        if ok and r then return true end
    end
    return ns.combatFlag == true
end

function ns.say(text)
    pcall(print, "|cffffb300Culprit:|r " .. tostring(text))
end

----------------------------------------------------------------------
-- Addons
----------------------------------------------------------------------

local function call(name, ...)
    local f = C_AddOns and C_AddOns[name]
    if not f then return nil end
    local r = { pcall(f, ...) }
    if not r[1] then return nil end
    return unpack(r, 2, 12)
end
ns.addOns = call

local function meta(name, key)
    local v = call("GetAddOnMetadata", name, key)
    if type(v) == "string" and v ~= "" then return v end
    return nil
end

function ns.version(name)
    return meta(name, "Version") or meta(name, "X-Curse-Packaged-Version") or ""
end

-- Einmal gelesene Addon-Liste: names, lower (klein -> Name), title.
local index
function ns.Index()
    if index then return index end
    local t = { names = {}, lower = {}, title = {} }
    local n = call("GetNumAddOns") or 0
    for i = 1, n do
        local name, title = call("GetAddOnInfo", i)
        if type(name) == "string" and not name:find("^Blizzard_") then
            tinsert(t.names, name)
            t.lower[name:lower()] = name
            t.title[name] = ns.plain(ns.str(title, 80)) or name
        end
    end
    if #t.names > 0 then index = t end
    return t
end

function ns.title(name)
    return ns.Index().title[name] or ns.plain(name)
end

local function depList(name, fn)
    local f = C_AddOns and C_AddOns[fn]
    if not f then return {} end
    local r = { pcall(f, name) }
    if not r[1] then return {} end
    table.remove(r, 1)
    return r
end

-- Braucht Addon a das Addon b?
function ns.depends(a, b)
    for _, fn in ipairs({ "GetAddOnDependencies", "GetAddOnOptionalDependencies" }) do
        for _, d in ipairs(depList(a, fn)) do
            if type(d) == "string" and d:lower() == b:lower() then return true end
        end
    end
    return false
end

-- Geladene Addons, die ohne `name` nicht mehr starten.
function ns.dependents(name)
    local out = {}
    for _, other in ipairs(ns.Index().names) do
        if other ~= name then
            for _, d in ipairs(depList(other, "GetAddOnDependencies")) do
                if type(d) == "string" and d:lower() == name:lower() then
                    tinsert(out, other)
                    break
                end
            end
        end
    end
    return out
end

local function character()
    local ok, guid = pcall(UnitGUID, "player")
    if ok then return guid end
    return nil
end

-- Abgeschaltet wird je Charakter, also auch je Charakter gemerkt.
function ns.disabled()
    local all, key = ns.db.disabledBy, character() or "?"
    if type(all[key]) ~= "table" then all[key] = {} end
    return all[key]
end

-- Aufzaehlung der Addons, die ohne `name` nicht mehr starten, oder nil.
function ns.dependentNames(name)
    local deps = ns.dependents(name)
    if #deps == 0 then return nil end
    local names = {}
    for i = 1, math.min(#deps, 3) do names[i] = ns.title(deps[i]) end
    return table.concat(names, ", ") .. (#deps > 3 and " ..." or "")
end

function ns.isEnabled(name)
    local state = call("GetAddOnEnableState", name, character())
    return type(state) ~= "number" or state > 0
end

function ns.canSwitch(name)
    if type(name) ~= "string" or name == ADDON or name:find("^Blizzard_") then return false end
    return ns.Index().lower[name:lower()] ~= nil and C_AddOns.DisableAddOn ~= nil
end

-- Abschalten oder Einschalten fuer diesen Charakter; wirkt nach dem Neuladen.
function ns.Switch(name, on)
    if ns.inCombat() then return false, "combat" end
    if not ns.canSwitch(name) then return false, "unknown" end
    local f = on and C_AddOns.EnableAddOn or C_AddOns.DisableAddOn
    if not f or not pcall(f, name, character()) then return false, "failed" end
    if C_AddOns.SaveAddOns then pcall(C_AddOns.SaveAddOns) end
    if ns.db then
        ns.disabled()[name] = (not on) and ns.now() or nil
    end
    ns.needsReload = true
    return true
end

function ns.Reload()
    if ns.inCombat() then return false end
    local f = ReloadUI or (C_UI and C_UI.Reload)
    if f then pcall(f) end
    return true
end

----------------------------------------------------------------------
-- Ereignisse und Daten
----------------------------------------------------------------------

local frame = CreateFrame("Frame")
ns.frame = frame
local handlers = {}
ns.internalFailures = 0

function ns.On(event, fn)
    local list = handlers[event]
    if not list then
        list = {}
        handlers[event] = list
        pcall(frame.RegisterEvent, frame, event)
    end
    tinsert(list, fn)
end

frame:SetScript("OnEvent", function(_, event, ...)
    local list = handlers[event]
    if not list then return end
    for i = 1, #list do
        local ok = pcall(list[i], event, ...)
        if not ok then ns.internalFailures = ns.internalFailures + 1 end
    end
end)

local function initDB()
    if type(CulpritDB) ~= "table" or CulpritDB.format ~= 1 then CulpritDB = { format = 1 } end
    local db = CulpritDB
    for _, k in ipairs({ "settings", "versions", "errors", "hitches", "disabled", "disabledBy" }) do
        if type(db[k]) ~= "table" then db[k] = {} end
    end
    for k, v in pairs(ns.DEFAULTS) do
        if type(db.settings[k]) ~= type(v) then db.settings[k] = v end
    end
    ns.db = db
end

ns.On("ADDON_LOADED", function(_, name)
    if name == ADDON and not ns.db then
        initDB()
        if ns.OnDatabase then ns.OnDatabase() end
    end
end)
ns.On("PLAYER_REGEN_DISABLED", function() ns.combatFlag = true; if ns.UI then ns.UI.Refresh() end end)
ns.On("PLAYER_REGEN_ENABLED", function() ns.combatFlag = false; if ns.UI then ns.UI.Refresh() end end)

SLASH_CULPRIT1 = "/culprit"
SlashCmdList["CULPRIT"] = function(msg)
    msg = (msg or ""):gsub("^%s+", ""):gsub("%s+$", "")
    local verb, arg = msg:match("^(%S*)%s*(.-)$")
    verb = (verb or ""):lower()
    if verb == "disable" or verb == "enable" then
        local name = ns.Index().lower[arg:lower()]
        local ok, why
        if name then ok, why = ns.Switch(name, verb == "enable") end
        if ok then
            local stops = verb == "disable" and ns.dependentNames(name)
            if stops then ns.say(L.ALSO_STOPS:format(stops)) end
            ns.say((verb == "enable" and L.ENABLED or L.DISABLED):format(ns.title(name)) .. " " .. L.TYPE_RELOAD)
        else
            ns.say(why == "combat" and L.IN_COMBAT or L.NOT_FOUND)
        end
    elseif verb == "clear" then
        ns.db.errors, ns.db.hitches = {}, {}
        ns.db.lost = ns.now()
        if ns.Errors then ns.Errors.Forget() end
        if ns.UI then ns.UI.Refresh() end
        ns.say(L.CLEARED)
    elseif verb == "chat" then
        ns.db.settings.chat = not ns.db.settings.chat
        ns.say(ns.db.settings.chat and L.CHAT_ON or L.CHAT_OFF)
    elseif verb == "help" or verb == "?" then
        ns.say(L.HELP)
    elseif ns.UI then
        ns.UI.Toggle()
    end
end

function Culprit_OnCompartmentClick()
    if ns.UI then ns.UI.Toggle() end
end
