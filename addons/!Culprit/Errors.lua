-- Fehler, Warnungen und gesperrte Aktionen aufzeichnen und dem Verursacher zuordnen.
-- Genau ein verketteter Fehler-Handler. Ist !BugGrabber da, lesen wir dort mit statt selbst zu haengen.
local ADDON, ns = ...
local tinsert, tremove = table.insert, table.remove

local E = {}
ns.Errors = E

local MAX_ENTRIES = 150
local MAX_NEW = 100          -- neue Eintraege je Sitzung; danach nur noch bekannte zaehlen
local MAX_PENDING = 50
-- Flutbremse: neue Meldungen je Sekunde mit Stapel und Analyse.
local PER_SECOND = 20        -- frei fuer alle
local PER_ADDON = 5          -- darueber hinaus je Addon garantiert ...
local CEILING = 40           -- ... bis zu dieser Gesamtzahl

local seen = {}              -- Art + Meldung -> Eintrag (laufende Sitzung)
local pending = {}           -- Fehler vor dem Laden der gespeicherten Daten
local newCount = 0
local installed = false
local prevHandler
local second, used, perAddon = 0, 0, {}
local heard = {}             -- Addons, von denen in dieser Sitzung schon ein Fehler aufgenommen wurde
local missedEarly = false
E.skipped = 0

local function updatedSince()
    local out = {}
    for name, v in pairs(ns.db.versions) do
        if v.changed then out[name] = v.changed end
    end
    return out
end

-- Zahlen und Adressen aus dem Meldungstext nehmen, damit sie nicht je Vorfall neu aussieht.
-- Die Fundstelle "datei.lua:12:" bleibt stehen.
function E.Normalize(message)
    local head, body = message:match("^(.-%.[lx][um][al][\"%]]*:%d+[\"%]]*:)(.*)$")
    if not head then head, body = "", message end
    body = body:gsub("0x%x+", "#"):gsub("(%a+): %x%x%x%x%x%x%x%x+", "%1: #")
    -- "argument #2" ist ein anderer Fehler als "#1": Nummern hinter "#" bleiben.
    body = body:gsub("()%f[%w]%d+%f[%W]", function(pos)
        if body:sub(pos - 1, pos - 1) ~= "#" then return "#" end
    end)
    return head .. body
end

-- Ein Vorfall wurde nicht aufgezeichnet: dann ist "gab es vorher nicht" nicht mehr belegbar.
local function missed()
    if ns.db then ns.db.missed = ns.now() else missedEarly = true end
end

-- Installiertes Addon, das die Meldung zuerst nennt, sonst "". Erfundene Namen bekommen kein Kontingent.
local function owner(message, addon)
    local name = addon or message:match("[Aa]dd[Oo]ns[/\\]([^/\\]+)[/\\]")
    name = name and name:lower()
    return name and ns.Index().lower[name] and name or ""
end

-- Liefert, ob der Vorfall aufgenommen wird, und ob es der erste dieses Addons ist (der geht nie verloren).
local function allow(message, addon)
    local ok, t = pcall(GetTime)
    local s = math.floor(ok and type(t) == "number" and t or ns.now())
    if s ~= second then second, used, perAddon = s, 0, {} end
    local name = owner(message, addon)
    local first = name ~= "" and not heard[name]
    local mine = perAddon[name] or 0
    if not (first or used < PER_SECOND or (mine < PER_ADDON and used < CEILING)) then return false end
    used, perAddon[name], heard[name] = used + 1, mine + 1, true
    return true, first
end

local function skip(count)
    E.skipped = E.skipped + count
    missed()
end

local function store(kind, message, norm, stack, addon, count, first)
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
    local key = kind .. "\1" .. norm .. "\1" .. (r.addon or "") .. "\1" .. version
    local now = ns.now()
    for _, e in ipairs(db.errors) do
        if e.key == key then
            e.count = e.count + count
            e.last = now
            return e
        end
    end
    if newCount >= MAX_NEW and not first then
        missed()
        return nil
    end
    newCount = newCount + 1
    local e = {
        key = key, kind = kind, message = message, norm = norm, stack = stack, count = count, first = now,
        last = now, addon = r.addon, confidence = r.confidence, reason = r.reason, lib = r.lib,
        libHost = r.libHost, version = version,
    }
    tinsert(db.errors, e)
    while #db.errors > MAX_ENTRIES do
        tremove(db.errors, 1)
        db.lost = now
    end
    return e
end

local function bump(e, count)
    e.count = e.count + count
    e.last = ns.now()
    return e
end

-- Bekannte Meldung zaehlen (billig). Liefert den Eintrag oder nil und die Vergleichsform.
local function known(kind, message, count)
    local e = seen[kind .. "\1" .. message]
    if e then return bump(e, count) end
    local norm = E.Normalize(ns.str(message, 600) or "?")
    e = seen[kind .. "\1" .. norm]
    if e then return bump(e, count) end
    return nil, norm
end

local function add(kind, message, norm, stack, addon, count, first)
    local key = kind .. "\1" .. norm
    message = ns.str(message, 600) or "?"
    stack = ns.str(stack, 1500) or ""
    if not ns.db then
        if first or #pending < MAX_PENDING then
            local p = { kind = kind, message = message, norm = norm, stack = stack, addon = addon, count = count,
                first = first }
            tinsert(pending, p)
            seen[key] = p
            p.last = ns.now()
        else
            skip(count)
        end
        return
    end
    if not ns.db.settings.record then return end
    local e = store(kind, message, norm, stack, addon, count, first)
    if e then
        seen[key] = e
        seen[kind .. "\1" .. message] = e
        if ns.OnNewError then ns.OnNewError(e) end
    end
end

-- Zaehlt einen Vorfall. quiet: bei voller Bremse nichts vermerken, der Aufrufer versucht es spaeter erneut.
-- Liefert false, wenn die Bremse den Vorfall abgewiesen hat.
function E.Record(kind, message, stack, addon, count, quiet)
    count = count or 1
    local e, norm = known(kind, message, count)
    if e then return true end
    local ok, first = allow(message, addon)
    if not ok then
        if not quiet then skip(count) end
        return false
    end
    add(kind, message, norm, stack, addon, count, first)
    return true
end

function E.Forget()
    seen, newCount, pending, heard, E.skipped = {}, 0, {}, {}, 0
end

function E.Flush()
    local list = pending
    pending, seen = {}, {}
    if missedEarly then missed(); missedEarly = false end
    for _, p in ipairs(list) do
        local e = seen[p.kind .. "\1" .. p.norm]
        if e then bump(e, p.count) else add(p.kind, p.message, p.norm, p.stack, p.addon, p.count, p.first) end
    end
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
        local e, norm = known("error", msg, 1)
        if e then return end
        -- Erst die Bremse, dann der teure Stapel.
        local ok, first = allow(msg)
        if not ok then skip(1) return end
        add("error", msg, norm, errorStack(), nil, 1, first)
    end)
    busy = false
end

----------------------------------------------------------------------
-- BugGrabber mitlesen
----------------------------------------------------------------------

-- Fehlerobjekt -> Zaehlerstand, der schon gezaehlt ist oder aus frueheren Sitzungen stammt.
local grabbed = setmetatable({}, { __mode = "k" })
-- Dasselbe je Sitzung und Meldung, falls GetDB die Eintraege neu baut.
local counted = {}
local baselined = false

local function grabber()
    local bg = rawget(_G, "BugGrabber")
    if not (bg and bg.GetDB) then return end
    local ok, list = pcall(bg.GetDB, bg)
    if not ok or type(list) ~= "table" then return end
    local session
    if bg.GetSessionId then
        local okS, id = pcall(bg.GetSessionId, bg)
        if okS and not ns.isSecret(id) then session = id end
    end
    return list, session
end

local function plain(v, kind)
    if ns.isSecret(v) or type(v) ~= kind then return nil end
    return v
end

-- Der Zaehler von BugGrabber laeuft ueber Sitzungen weiter: Stand zu Sitzungsbeginn merken.
function E.Baseline()
    if baselined then return end
    local list, current = grabber()
    if not list then return end
    baselined = true
    for _, obj in ipairs(list) do
        pcall(function()
            local total = plain(obj.counter, "number") or 1
            -- Schon in dieser Sitzung aufgetreten: nur dieses eine Mal ist belegt.
            local session = plain(obj.session, "number")
            if current and session == current then total = total - 1 end
            grabbed[obj] = total
            local message = plain(obj.message, "string")
            if message then counted[(session or "") .. "\1" .. message] = total end
        end)
    end
end

local function fromGrabber(obj)
    local message = plain(obj.message, "string")
    -- Gesperrte Aktionen zeichnen wir selbst ueber das Ereignis auf.
    if not message or message:find("^%[ADDON_ACTION_") then return end
    local total = plain(obj.counter, "number") or 1
    local key = (plain(obj.session, "number") or "") .. "\1" .. message
    local before = grabbed[obj] or (counted[key] and counted[key] <= total and counted[key]) or 0
    local delta = total - before
    if delta <= 0 then return end
    if E.Record("error", message, plain(obj.stack, "string") or "", nil, delta, true) then
        grabbed[obj], counted[key] = total, total
    end
end

function E.PollBugGrabber()
    if not ns.db then return end
    local list, session = grabber()
    if not list then return end
    if not session then
        for _, obj in ipairs(list) do
            pcall(function()
                local s = plain(obj.session, "number")
                if s and s > (session or -1) then session = s end
            end)
        end
    end
    -- Ein unlesbarer Eintrag darf die Abfrage nicht abbrechen.
    for _, obj in ipairs(list) do
        pcall(function()
            if plain(obj.session, "number") == session then fromGrabber(obj) end
        end)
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
    -- BugGrabber fuehrt Warnungen als Fehler; sonst zaehlten sie doppelt.
    if rawget(_G, "BugGrabber") then return end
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
        E.Baseline()
        E.PollBugGrabber()
    end
end)
ns.On("PLAYER_LOGOUT", function() E.PollBugGrabber() end)

-- Sofort beim Laden: der Ordnername "!Culprit" laedt vor den anderen Addons.
E.Install()
