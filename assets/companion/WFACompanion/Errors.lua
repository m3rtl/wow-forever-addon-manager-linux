-- WFACompanion: Fehler und Taint-Meldungen mitschreiben.
-- Ist !BugGrabber da, setzen wir keinen eigenen Handler: zwei Faenger stoeren sich.
local ADDON, ns = ...
local tinsert, tremove = table.insert, table.remove

local MAX_ERRORS = 200
local MAX_WARNINGS = 50
local MAX_NEW = 100          -- neue Eintraege je Sitzung; danach nur noch Zaehler

local E = {}
ns.Errors = E

local index = {}            -- Schluessel -> Eintrag (nur laufende Sitzung)
local keyOf = setmetatable({}, { __mode = "k" })
local warnings = 0
local installed = false
local prevHandler

local function settingOn()
    return ns.db and ns.db.settings and ns.db.settings.recordErrors
end

local function dropOldest(db)
    local old = tremove(db.errors, 1)
    if old and keyOf[old] then index[keyOf[old]] = nil end
end

-- Zeichnet einen Eintrag auf; Duplikate in derselben Sitzung zaehlen nur hoch.
function E.Record(kind, message, stack, addon)
    local db = ns.db
    if not db or not settingOn() then return nil end
    message = ns.str(message, 1000) or "?"
    stack = ns.str(stack, 1500) or ""
    local key = kind .. "\1" .. message .. "\1" .. stack
    local now = date and date("%Y/%m/%d %H:%M:%S") or ""
    local e = index[key]
    if e then
        e.counter = (e.counter or 1) + 1
        e.time = now
        return e
    end
    if (ns.newErrors or 0) >= MAX_NEW then
        ns.dropped = (ns.dropped or 0) + 1
        if ns.session then ns.session.dropped = ns.dropped end
        return nil
    end
    ns.newErrors = (ns.newErrors or 0) + 1
    e = {
        message = message, stack = stack, locals = "", time = now,
        counter = 1, session = ns.curN, kind = kind,
    }
    if addon then e.addon = addon end
    tinsert(db.errors, e)
    index[key] = e
    keyOf[e] = key
    while #db.errors > MAX_ERRORS do dropOldest(db) end
    return e
end

local function bugGrabberPresent()
    if rawget(_G, "BugGrabber") then return true end
    local C = C_AddOns
    if not C then return false end
    local ok, loaded = pcall(C.IsAddOnLoaded, "!BugGrabber")
    if ok and loaded then return true end
    local okE, exists = pcall(C.DoesAddOnExist, "!BugGrabber")
    if okE and exists and C.GetAddOnEnableState then
        local guid = UnitGUID and UnitGUID("player") or nil
        if not guid then return false end
        local okS, st = pcall(C.GetAddOnEnableState, "!BugGrabber", guid)
        if okS and type(st) == "number" and st > 0 then return true end
    end
    return false
end

function E.Install()
    if installed or not settingOn() then return false end
    if not (seterrorhandler and geterrorhandler) then return false end
    if bugGrabberPresent() then return false end
    local okG, prev = pcall(geterrorhandler)
    prevHandler = okG and prev or nil
    local function handler(msg, ...)
        -- Aufzeichnen darf nie schiefgehen und den Vorgaenger nie aussperren.
        pcall(function()
            local stack
            if debugstack then
                local ok, s = pcall(debugstack, 3)
                if ok then stack = s end
            end
            E.Record("error", msg, stack)
        end)
        if prevHandler then return prevHandler(msg, ...) end
    end
    local ok = pcall(seterrorhandler, handler)
    installed = ok
    return ok
end

function E.IsInstalled() return installed end

-- Taint: erstes Argument ist der Addon-Name (String) oder nur ein Wahrheitswert.
local function onBlocked(kind)
    return function(_, first, func)
        local addon = type(first) == "string" and ns.str(first, 60) or nil
        local what = ns.str(func, 200) or "?"
        local text
        if addon then text = addon .. ": " .. what else text = what end
        E.Record(kind, text, nil, addon)
    end
end

local function onMacro(_, func)
    E.Record("macro", ns.str(func, 200) or "?")
end

function E.LastSession(limit)
    local out = {}
    local db = ns.db
    if not db then return out, 0 end
    local total = 0
    for i = #db.errors, 1, -1 do
        local e = db.errors[i]
        if e.session == ns.curN then
            total = total + (e.counter or 1)
            if #out < limit then tinsert(out, e) end
        end
    end
    return out, total
end

-- Erst bei PLAYER_LOGIN entscheiden: dann ist die GUID da und BugGrabber sicher geladen.
ns.On("PLAYER_LOGIN", function() E.Install() end)
ns.On("ADDON_ACTION_BLOCKED", onBlocked("blocked"))
ns.On("ADDON_ACTION_FORBIDDEN", onBlocked("forbidden"))
ns.On("MACRO_ACTION_BLOCKED", onMacro)
ns.On("MACRO_ACTION_FORBIDDEN", onMacro)
ns.On("LUA_WARNING", function(_, text)
    if warnings >= MAX_WARNINGS then return end
    warnings = warnings + 1
    E.Record("warning", text)
end)
