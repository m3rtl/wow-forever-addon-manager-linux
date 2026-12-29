-- Fehler, Warnungen und gesperrte Aktionen aufzeichnen und dem Verursacher zuordnen.
-- Genau ein verketteter Fehler-Handler. Ist !BugGrabber da, lesen wir dort mit statt selbst zu haengen.
local ADDON, ns = ...
local tinsert, tremove = table.insert, table.remove

local E = {}
ns.Errors = E

local MAX_ENTRIES = 150
local MAX_NEW = 100          -- neue Eintraege je Sitzung; danach nur noch bekannte zaehlen
local MAX_PENDING = 50

local seen = {}              -- Meldung -> Eintrag (laufende Sitzung)
local pending = {}           -- Fehler vor dem Laden der gespeicherten Daten
local newCount = 0
local installed = false
local prevHandler

local function updatedSince()
    local out = {}
    for name, v in pairs(ns.db.versions) do
        if v.changed then out[name] = v.changed end
    end
    return out
end

local function store(kind, message, stack, addon, count)
    local db = ns.db
    local r
    if addon then
        r = { addon = ns.Index().lower[addon:lower()] or addon, confidence = ns.Blame.LIKELY, reason = "taint" }
    else
        r = ns.Blame.Analyze(message, stack, {
            installed = ns.Index().lower, updated = updatedSince(), now = ns.now(), depends = ns.depends,
        })
    end
    local version = r.addon and ns.version(r.addon) or ""
    -- Gleiche Meldung nach einem Update ist ein neuer Eintrag: so ist "seit dem Update" zaehlbar.
    local key = kind .. "\1" .. message .. "\1" .. (r.addon or "") .. "\1" .. version
    local now = ns.now()
    for _, e in ipairs(db.errors) do
        if e.key == key then
            e.count = e.count + count
            e.last = now
            return e
        end
    end
    if newCount >= MAX_NEW then return nil end
    newCount = newCount + 1
    local e = {
        key = key, kind = kind, message = message, stack = stack, count = count, first = now, last = now,
        addon = r.addon, confidence = r.confidence, reason = r.reason, lib = r.lib, libHost = r.libHost,
        version = version,
    }
    tinsert(db.errors, e)
    while #db.errors > MAX_ENTRIES do tremove(db.errors, 1) end
    return e
end

-- Zaehlt einen Vorfall; wiederholte Meldungen kosten nur eine Tabellenabfrage.
function E.Record(kind, message, stack, addon, count)
    count = count or 1
    local key = kind .. "\1" .. message
    local e = seen[key]
    if e then
        e.count = e.count + count
        e.last = ns.now()
        return e
    end
    message = ns.str(message, 600) or "?"
    stack = ns.str(stack, 1500) or ""
    if not ns.db then
        if #pending < MAX_PENDING then tinsert(pending, { kind, message, stack, addon, count }) end
        return nil
    end
    if not ns.db.settings.record then return nil end
    e = store(kind, message, stack, addon, count)
    if e then
        seen[key] = e
        if ns.OnNewError then ns.OnNewError(e) end
    end
    return e
end

function E.Forget()
    seen, newCount = {}, 0
end

function E.Flush()
    local list = pending
    pending = {}
    for _, p in ipairs(list) do E.Record(p[1], p[2], p[3], p[4], p[5]) end
end

-- Stapel an der Fehlerstelle, ohne die Ebenen der Fehler-Handler (wie Blizzards eigene Anzeige).
local function errorStack()
    if not debugstack then return "" end
    if GetCallstackHeight and GetErrorCallstackHeight then
        local err = GetErrorCallstackHeight()
        if err then
            local ok, s = pcall(debugstack, GetCallstackHeight() - (err - 1))
            if ok and s and s ~= "" then return s end
        end
    end
    local ok, s = pcall(debugstack, 4)
    return ok and s or ""
end

local busy = false
local function capture(msg)
    if busy or ns.isSecret(msg) or type(msg) ~= "string" then return end
    busy = true
    pcall(function()
        if seen["error\1" .. msg] then
            E.Record("error", msg)
        else
            E.Record("error", msg, errorStack())
        end
    end)
    busy = false
end

----------------------------------------------------------------------
-- BugGrabber mitlesen
----------------------------------------------------------------------

local grabbed = setmetatable({}, { __mode = "k" })   -- Fehlerobjekt -> schon gezaehlt

local function fromGrabber(obj)
    if type(obj) ~= "table" or type(obj.message) ~= "string" then return end
    local total = type(obj.counter) == "number" and obj.counter or 1
    local delta = total - (grabbed[obj] or 0)
    if delta <= 0 then return end
    grabbed[obj] = total
    E.Record("error", obj.message, type(obj.stack) == "string" and obj.stack or "", nil, delta)
end

function E.PollBugGrabber()
    local bg = rawget(_G, "BugGrabber")
    if not (bg and bg.GetDB and ns.db) then return end
    local ok, list = pcall(bg.GetDB, bg)
    if not ok or type(list) ~= "table" then return end
    local session
    if bg.GetSessionId then
        local okS, id = pcall(bg.GetSessionId, bg)
        session = okS and id or nil
    end
    if not session then
        for _, obj in ipairs(list) do
            if type(obj.session) == "number" and obj.session > (session or -1) then session = obj.session end
        end
    end
    for _, obj in ipairs(list) do
        if obj.session == session then fromGrabber(obj) end
    end
end

----------------------------------------------------------------------
-- Einhaengen
----------------------------------------------------------------------

function E.Install()
    if installed or rawget(_G, "BugGrabber") then return false end
    if not (seterrorhandler and geterrorhandler) then return false end
    local okG, prev = pcall(geterrorhandler)
    prevHandler = okG and prev or nil
    local function handler(msg, ...)
        -- Aufzeichnen darf den Vorgaenger nie aussperren.
        pcall(capture, msg)
        if prevHandler then return prevHandler(msg, ...) end
    end
    installed = pcall(seterrorhandler, handler)
    return installed
end

function E.IsInstalled() return installed end

local function onBlocked(kind)
    return function(_, first, func)
        local addon = type(first) == "string" and ns.str(first, 60) or nil
        if not addon or addon == ADDON then return end
        E.Record(kind, addon .. ": " .. (ns.str(func, 200) or "?"), "", addon)
    end
end

ns.On("ADDON_ACTION_BLOCKED", onBlocked("blocked"))
ns.On("ADDON_ACTION_FORBIDDEN", onBlocked("forbidden"))
local warnings = 0
ns.On("LUA_WARNING", function(_, a, b)
    local text = type(b) == "string" and b or a
    if warnings >= 30 or type(text) ~= "string" then return end
    -- Nur Warnungen mit Dateiangabe lassen sich zuordnen.
    if not text:find("%.[lx][um][al]") then return end
    warnings = warnings + 1
    E.Record("warning", text, "")
end)

ns.On("PLAYER_LOGIN", function()
    if rawget(_G, "BugGrabber") then
        if C_Timer and C_Timer.NewTicker then C_Timer.NewTicker(10, function() pcall(E.PollBugGrabber) end) end
        E.PollBugGrabber()
    end
end)
ns.On("PLAYER_LOGOUT", function() E.PollBugGrabber() end)

-- Sofort beim Laden: der Ordnername "!Culprit" laedt vor den anderen Addons.
E.Install()
