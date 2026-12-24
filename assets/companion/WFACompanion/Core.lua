-- WFACompanion: Kern. Datenbank, Sitzungen, Anfragen, Login-Hinweis, Kommandos.
-- Regel: nichts hier darf je einen Fehler werfen; alles Unsichere laeuft ueber pcall.
local ADDON, ns = ...
ns.addon = ADDON
local L = ns.L

local floor, max, min = math.floor, math.max, math.min
local tinsert, tremove = table.insert, table.remove

local DAY = 86400
local MAX_SESSIONS = 30
local MAX_REQUESTS = 20
local STALE_DATA = 7 * DAY

ns.DEFAULTS = { loginHint = true, recordErrors = true, recordPerf = true, memoryMinutes = 15,
    requestPlayed = false, autoPortrait = false }
ns.dps = debugprofilestop or function() return (GetTime and GetTime() or 0) * 1000 end
ns.t0 = ns.dps()
ns.curN = 1
ns.stats = nil -- wird in Perf.lua angelegt

----------------------------------------------------------------------
-- Hilfsfunktionen
----------------------------------------------------------------------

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

function ns.round(v, d)
    if type(v) ~= "number" then return nil end
    -- Secret-Werte duerfen nicht verglichen werden: erst pruefen.
    if ns.isSecret(v) then return nil end
    if v ~= v or v == math.huge or v == -math.huge then return nil end
    local m = 10 ^ (d or 2)
    return floor(v * m + 0.5) / m
end

-- Text sicher und gekuerzt holen; Secret-Werte werden nie gespeichert.
function ns.str(v, limit)
    if v == nil or ns.isSecret(v) then return nil end
    local ok, s = pcall(tostring, v)
    if not ok or type(s) ~= "string" then return nil end
    return ns.cut(s, limit or 1000)
end

-- Kuerzt auf hoechstens `limit` Bytes, ohne ein UTF-8-Zeichen zu zerschneiden.
function ns.cut(s, limit)
    if #s <= limit then return s end
    s = s:sub(1, limit)
    local i = #s
    while i > 1 and s:byte(i) >= 0x80 and s:byte(i) <= 0xBF do i = i - 1 end
    local lead = s:byte(i)
    local need = lead >= 0xF0 and 4 or lead >= 0xE0 and 3 or lead >= 0xC0 and 2 or 1
    if #s - i + 1 < need then s = s:sub(1, i - 1) end
    return s
end

-- Text von aussen (Manager, Addon-Titel) entschaerfen: Farb-/Link-Codes raus, "|" verdoppeln.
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
    pcall(print, "|cff4fc3f7" .. L["Addon manager:"] .. "|r " .. tostring(text))
end

function ns.isBlizzard(name)
    return type(name) ~= "string" or name:find("^Blizzard_") ~= nil
end

-- Geladene Nicht-Blizzard-Addons: Liste aus {name=, title=, index=}.
function ns.loadedAddons()
    local out = {}
    local C = C_AddOns
    if not (C and C.GetNumAddOns and C.IsAddOnLoaded and C.GetAddOnInfo) then return out end
    local okN, n = pcall(C.GetNumAddOns)
    if not okN or type(n) ~= "number" then return out end
    for i = 1, n do
        local okL, loaded = pcall(C.IsAddOnLoaded, i)
        if okL and loaded then
            local okI, name, title = pcall(C.GetAddOnInfo, i)
            if okI and type(name) == "string" and not ns.isBlizzard(name) then
                tinsert(out, { name = name, title = ns.plain(ns.str(title, 120)) or name, index = i })
            end
        end
    end
    return out
end

----------------------------------------------------------------------
-- Ereignisse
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

----------------------------------------------------------------------
-- Daten vom Manager (Data.lua), streng geprueft
----------------------------------------------------------------------

local function cleanList(src, limit, fields)
    local out = {}
    if type(src) ~= "table" then return out end
    for i = 1, #src do
        if #out >= limit then break end
        local row = src[i]
        if type(row) == "table" then
            local r = {}
            for _, f in ipairs(fields) do
                local v = row[f]
                if type(v) == "number" then r[f] = v
                elseif type(v) == "string" then r[f] = ns.plain(ns.cut(v, 200)) end
            end
            tinsert(out, r)
        end
    end
    return out
end

function ns.LoadData()
    local raw = rawget(_G, "WFACompanionData")
    ns.data = nil
    if type(raw) ~= "table" or raw.format ~= 1 then return nil end
    local d = {
        generated = type(raw.generated) == "number" and raw.generated or 0,
        seen = type(raw.seen) == "number" and raw.seen or 0,
        manager = ns.str(raw.manager, 20) or "",
        lang = ns.str(raw.lang, 8) or "",
        updates = cleanList(raw.updates, 60, { "name", "folder", "installed", "available" }),
        held = cleanList(raw.held, 60, { "name", "version" }),
        suspects = cleanList(raw.suspects, 20, { "key", "name", "folder", "count", "old", "new" }),
        hints = {},
        handled = {},
        defaults = {},
    }
    if type(raw.hints) == "table" then
        for i = 1, #raw.hints do
            if #d.hints >= 10 then break end
            if type(raw.hints[i]) == "string" then tinsert(d.hints, ns.plain(ns.cut(raw.hints[i], 200))) end
        end
    end
    if type(raw.handled) == "table" then
        for k, v in pairs(raw.handled) do
            if type(k) == "string" and v then d.handled[k] = true end
        end
    end
    if type(raw.defaults) == "table" then
        for k in pairs(ns.DEFAULTS) do
            local v = raw.defaults[k]
            if type(v) == type(ns.DEFAULTS[k]) then d.defaults[k] = v end
        end
    end
    ns.data = d
    return d
end

----------------------------------------------------------------------
-- Datenbank
----------------------------------------------------------------------

local function applySettings(db)
    if type(db.settings) ~= "table" then db.settings = {} end
    local s = db.settings
    local dflt = ns.data and ns.data.defaults or {}
    for k, base in pairs(ns.DEFAULTS) do
        if type(s[k]) ~= type(base) then
            if type(dflt[k]) == type(base) then s[k] = dflt[k] else s[k] = base end
        end
    end
    s.memoryMinutes = max(0, min(240, floor(s.memoryMinutes)))
end

function ns.InitDB()
    ns.LoadData()
    local db = rawget(_G, "WFACompanionDB")
    local cdb = rawget(_G, "WFACompanionCharDB")
    if type(db) ~= "table" then db = {} end
    if type(cdb) ~= "table" then cdb = {} end
    _G.WFACompanionDB = db
    _G.WFACompanionCharDB = cdb

    -- Kanarienvogel: kam die Tabelle leer zurueck, obwohl es sie schon gab?
    local lost = false
    if type(db.canary) ~= "number" then
        local seen = (type(cdb.canary) == "number" and cdb.canary > 0)
            or (ns.data and ns.data.seen and ns.data.seen > 0)
            or type(db.lostSV) == "number"
        if seen then lost = true end
        db.canary = 0
    end
    db.canary = db.canary + 1
    if lost then db.lostSV = (type(db.lostSV) == "number" and db.lostSV or 0) + 1 end
    if type(db.lostSV) ~= "number" then db.lostSV = 0 end
    cdb.canary = db.canary
    db.schema = 1
    db.build = ns.buildString()

    if type(db.sessions) ~= "table" then db.sessions = {} end
    if type(db.usage) ~= "table" then db.usage = {} end
    if type(db.characters) ~= "table" then db.characters = {} end
    if type(db.errors) ~= "table" then db.errors = {} end
    if type(db.requests) ~= "table" then db.requests = {} end
    if type(db.seq) ~= "number" then db.seq = #db.sessions end
    if type(db.reqSeq) ~= "number" then db.reqSeq = 0 end
    applySettings(db)

    while #db.sessions > MAX_SESSIONS do tremove(db.sessions, 1) end
    ns.curN = db.seq + 1
    ns.db = db
    ns.cdb = cdb
    ns.PurgeHandled()
    return db
end

function ns.buildString()
    if not GetBuildInfo then return "" end
    local ok, version, build = pcall(GetBuildInfo)
    if not ok then return "" end
    return tostring(version or "") .. "." .. tostring(build or "")
end

-- Erledigte Anfragen verschwinden, damit die Liste nicht waechst.
function ns.PurgeHandled()
    local db, d = ns.db, ns.data
    if not (db and d) then return end
    for i = #db.requests, 1, -1 do
        local r = db.requests[i]
        if type(r) ~= "table" or (type(r.id) == "string" and d.handled[r.id]) then
            tremove(db.requests, i)
        end
    end
end

----------------------------------------------------------------------
-- Anfragen an den Manager
----------------------------------------------------------------------

local REQ_TYPES = { update_all = true, rollback = true, skip = true, install = true, load_outdated = true }

-- Gibt (Anfrage, neu?) zurueck oder nil, Grund.
function ns.AddRequest(rtype, fields)
    local db = ns.db
    if not db then return nil, "nodb" end
    if not REQ_TYPES[rtype] then return nil, "type" end
    fields = fields or {}
    fields.query = fields.query or ""
    for _, r in ipairs(db.requests) do
        local done = ns.data and ns.data.handled[r.id]
        if not done and r.type == rtype and r.key == fields.key and r.folder == fields.folder
            and r.query == fields.query then
            r.value = fields.value
            r.ts = ns.now()
            return r, false
        end
    end
    if #db.requests >= MAX_REQUESTS then return nil, "full" end
    db.reqSeq = db.reqSeq + 1
    local r = {
        id = tostring(ns.now()) .. "-" .. tostring(db.reqSeq),
        type = rtype,
        key = fields.key, folder = fields.folder, name = fields.name,
        query = fields.query,
        value = fields.value,
        ts = ns.now(),
    }
    tinsert(db.requests, r)
    return r, true
end

----------------------------------------------------------------------
-- Sitzung
----------------------------------------------------------------------

function ns.GetSpec()
    local C = C_SpecializationInfo
    if not (C and C.GetSpecialization and C.GetSpecializationInfo) then return "", "" end
    local ok, idx = pcall(C.GetSpecialization)
    if not ok or type(idx) ~= "number" or idx <= 0 then return "", "" end
    local ok2, _, name, _, _, role = pcall(C.GetSpecializationInfo, idx)
    if not ok2 then return "", "" end
    name = ns.str(name, 40) or ""
    if role ~= "TANK" and role ~= "HEALER" and role ~= "DAMAGER" then role = "" end
    return name, role
end

local function charInfo()
    local name = UnitName and ns.str(select(1, UnitName("player")), 60) or ""
    local realm = GetRealmName and ns.str(GetRealmName(), 60) or ""
    local class = ""
    if UnitClass then
        local ok, _, token = pcall(UnitClass, "player")
        if ok then class = ns.str(token, 20) or "" end
    end
    local level = 0
    if UnitLevel then
        local ok, lv = pcall(UnitLevel, "player")
        if ok and type(lv) == "number" and not ns.isSecret(lv) then level = lv end
    end
    return name, realm, class, level
end

local function countEnabled()
    local C = C_AddOns
    if not (C and C.GetNumAddOns and C.GetAddOnEnableState and C.GetAddOnInfo) then return nil end
    local guid = UnitGUID and UnitGUID("player") or nil
    local n = 0
    local okN, total = pcall(C.GetNumAddOns)
    if not okN then return nil end
    for i = 1, total do
        local ok, st = pcall(C.GetAddOnEnableState, i, guid)
        if ok and type(st) == "number" and st > 0 then
            local _, name = pcall(C.GetAddOnInfo, i)
            if not ns.isBlizzard(name) then n = n + 1 end
        end
    end
    return n
end

function ns.TouchUsage(name)
    local db, s = ns.db, ns.session
    if not (db and s) or ns.isBlizzard(name) then return end
    local u = db.usage[name]
    if type(u) ~= "table" then u = { last = 0, sessions = 0 }; db.usage[name] = u end
    u.last = ns.now()
    if not ns.usageSeen[name] then
        ns.usageSeen[name] = true
        u.sessions = (u.sessions or 0) + 1
    end
end

function ns.AddonEntry(name)
    local s = ns.session
    if not s or ns.isBlizzard(name) then return nil end
    local e = s.addons[name]
    if not e then e = {}; s.addons[name] = e end
    return e
end

function ns.UpdateCharacter(starting)
    local db, s = ns.db, ns.session
    if not (db and s) or s.char == "" then return end
    local key = s.realm .. "-" .. s.char
    local c = db.characters[key]
    if type(c) ~= "table" then c = {}; db.characters[key] = c end
    c.name, c.realm, c.class = s.char, s.realm, s.class
    -- s.level ist die Stufe vom Login: nur beim Sitzungsbeginn uebernehmen, sonst ginge ein Aufstieg wieder verloren.
    if starting or type(c.level) ~= "number" or c.level < s.level then c.level = s.level end
    c.spec, c.role = s.spec, s.role
    c.last = ns.now()
    if ns.enabledCount then c.enabled = ns.enabledCount end
end

-- usage und characters wachsen sonst ohne Ende (ausgebaute Addons, geloeschte Charaktere).
local MAX_USAGE, MAX_CHARS, USAGE_DAYS = 400, 60, 180

local function pruneOldest(map, limit)
    local keys = {}
    for k in pairs(map) do keys[#keys + 1] = k end
    if #keys <= limit then return end
    table.sort(keys, function(a, b)
        local la = type(map[a]) == "table" and tonumber(map[a].last) or 0
        local lb = type(map[b]) == "table" and tonumber(map[b].last) or 0
        if la ~= lb then return la < lb end
        return tostring(a) < tostring(b)
    end)
    for i = 1, #keys - limit do map[keys[i]] = nil end
end

function ns.Prune()
    local db = ns.db
    if not db then return end
    local cutoff = ns.now() - USAGE_DAYS * DAY
    for k, u in pairs(db.usage) do
        if type(u) ~= "table" or (tonumber(u.last) or 0) < cutoff then db.usage[k] = nil end
    end
    pruneOldest(db.usage, MAX_USAGE)
    pruneOldest(db.characters, MAX_CHARS)
end

function ns.StartSession(isInitial, isReload)
    local db = ns.db
    if not db or ns.session then return end
    local prev = db.sessions[#db.sessions]
    -- Der Beginn der naechsten Sitzung ist der sicherste Beleg dafuer, wie die letzte endete.
    if prev and prev.stop then
        if isReload then prev.reload = true elseif isInitial then prev.reload = false end
    end

    db.seq = ns.curN
    local name, realm, class, level = charInfo()
    local spec, role = ns.GetSpec()
    local now = ns.now()
    local s = {
        id = tostring(now) .. "-" .. tostring(db.seq),
        start = now,
        reload = false,
        char = name, realm = realm, class = class, level = level,
        spec = spec, role = role,
        loginMs = ns.round(ns.dps() - ns.t0, 0) or 0,
        addons = {},
    }
    tinsert(db.sessions, s)
    while #db.sessions > MAX_SESSIONS do tremove(db.sessions, 1) end
    ns.session = s
    ns.usageSeen = {}
    ns.enabledCount = countEnabled()
    if ns.dropped and ns.dropped > 0 then s.dropped = ns.dropped end

    -- Namen der Ladezeiten und Nutzungsdaten uebernehmen.
    for _, a in ipairs(ns.loadedAddons()) do
        local e = ns.AddonEntry(a.name)
        if e and ns.loadMs and ns.loadMs[a.name] then e.loadMs = ns.loadMs[a.name] end
        ns.TouchUsage(a.name)
    end
    ns.UpdateCharacter(true)
    ns.Prune()
    if ns.Perf and ns.Perf.OnSessionStart then ns.Perf.OnSessionStart() end
    if isInitial then
        local delay = 4
        if C_Timer and C_Timer.After then pcall(C_Timer.After, delay, function() pcall(ns.ShowLoginHint) end) end
    end
end

function ns.StopSession()
    local s = ns.session
    if not s then return end
    if ns.Perf and ns.Perf.OnSessionStop then pcall(ns.Perf.OnSessionStop) end
    s.stop = ns.now()
    ns.UpdateCharacter()
    ns.lastSession = s
    ns.session = nil
end

----------------------------------------------------------------------
-- Login-Hinweis
----------------------------------------------------------------------

local function djb2(str)
    local h = 5381
    for i = 1, #str do h = (h * 33 + str:byte(i)) % 4294967296 end
    return string.format("%x", h)
end

local function names(list, limit)
    local out = {}
    for i = 1, min(#list, limit) do
        out[#out + 1] = tostring(list[i].name or list[i].folder or "?")
    end
    local s = table.concat(out, ", ")
    if #list > limit then s = s .. ", ..." end
    return s
end

-- Baut (Signatur, Zeilen) aus den Daten des Managers.
function ns.BuildHint()
    local d = ns.data
    if not d then return nil, {} end
    local now = ns.now()
    if d.generated > 0 and now - d.generated > STALE_DATA then
        return "stale", { L["The data from the manager is old. Open the addon manager to refresh it."] }
    end
    local lines, sig = {}, {}
    if #d.updates > 0 then
        lines[#lines + 1] = string.format(L["%d updates available (%s). Install them in the manager after playing. /wfa"],
            #d.updates, names(d.updates, 3))
        for _, u in ipairs(d.updates) do sig[#sig + 1] = tostring(u.folder or u.name) .. "=" .. tostring(u.available) end
    end
    if #d.suspects > 0 then
        lines[#lines + 1] = string.format(L["Problems since an update: %s. Details under /wfa."], names(d.suspects, 3))
        for _, u in ipairs(d.suspects) do sig[#sig + 1] = "s" .. tostring(u.key or u.folder) end
    end
    for i = 1, min(#d.hints, 3) do
        lines[#lines + 1] = d.hints[i]
        sig[#sig + 1] = "h" .. d.hints[i]
    end
    if #lines == 0 then return nil, {} end
    return djb2(table.concat(sig, "|")), lines
end

function ns.ShowLoginHint()
    local db, cdb = ns.db, ns.cdb
    if not (db and cdb and db.settings.loginHint) then return false end
    local sig, lines = ns.BuildHint()
    if not sig then return false end
    local now = ns.now()
    local last = cdb.lastHintAt
    if cdb.lastHint == sig and type(last) == "number" and now - last < DAY then return false end
    for _, line in ipairs(lines) do ns.say(line) end
    cdb.lastHint = sig
    cdb.lastHintAt = now
    return true
end

----------------------------------------------------------------------
-- Zusammenfassung (Tooltip, Kommando)
----------------------------------------------------------------------

function ns.Summary()
    local d = ns.data
    local out = {}
    if d then
        out[#out + 1] = string.format(L["Updates available: %d"], #d.updates)
        out[#out + 1] = string.format(L["Held back: %d"], #d.held)
        if #d.suspects > 0 then out[#out + 1] = string.format(L["Conspicuous after update: %d"], #d.suspects) end
    else
        out[#out + 1] = L["No data from the manager yet."]
    end
    local errs = 0
    if ns.db and ns.curN then
        for _, e in ipairs(ns.db.errors) do
            if e.session == ns.curN then errs = errs + (e.counter or 1) end
        end
    end
    out[#out + 1] = string.format(L["Errors this session: %d"], errs)
    return out
end

----------------------------------------------------------------------
-- Kommandos
----------------------------------------------------------------------

function ns.OpenSettings()
    if ns.inCombat() then
        ns.say(L["Not available during combat."])
        return false
    end
    if ns.UI and ns.UI.Open then return ns.UI.Open() end
    return false
end

-- Weitere Kommandos (Stats.lua) tragen sich hier ein: Wort -> Funktion.
ns.Commands = {}

local function slash(msg)
    msg = tostring(msg or ""):lower():gsub("^%s+", ""):gsub("%s+$", "")
    if ns.Commands[msg] then
        ns.Commands[msg]()
    elseif msg == "" then
        ns.OpenSettings()
    elseif msg == "perf" then
        if ns.Perf and ns.Perf.PrintTop then ns.Perf.PrintTop(false) end
    elseif msg == "mem" then
        if ns.Perf and ns.Perf.PrintTop then ns.Perf.PrintTop(true) end
    elseif msg == "update" then
        local r, isNew = ns.AddRequest("update_all", {})
        if r then
            ns.say(isNew and L["Noted: the manager updates everything after you play."]
                or L["This request is already noted."])
        else
            ns.say(L["Could not note the request."])
        end
    else
        ns.say(L["/wfa - open settings"])
        ns.say(L["/wfa perf - slowest addons (CPU)"])
        ns.say(L["/wfa mem - measure memory"])
        ns.say(L["/wfa update - update everything after playing"])
        ns.say(L["/wfa portrait - take a hero picture for the manager"])
    end
end

pcall(function()
    _G.SLASH_WFACOMPANION1 = "/wfa"
    if SlashCmdList then SlashCmdList["WFACOMPANION"] = function(m) pcall(slash, m) end end
end)

----------------------------------------------------------------------
-- Ereignis-Verdrahtung
----------------------------------------------------------------------

ns.usageSeen = {}
ns.loadMs = {}

ns.On("ADDON_LOADED", function(_, name)
    if name == ADDON then
        ns.InitDB()
        ns.lastLoadMs = ns.dps()
        return
    end
    if not ns.db or not ns.lastLoadMs then return end
    local now = ns.dps()
    local delta = ns.round(now - ns.lastLoadMs, 0)
    ns.lastLoadMs = now
    if type(name) ~= "string" or ns.isBlizzard(name) or not delta then return end
    ns.loadMs[name] = delta
    local e = ns.AddonEntry(name)
    if e then e.loadMs = delta; ns.TouchUsage(name) end
end)

ns.On("PLAYER_ENTERING_WORLD", function(_, isInitial, isReload)
    if isInitial or isReload then ns.StartSession(isInitial, isReload) end
end)

ns.On("ADDONS_UNLOADING", function(_, closing)
    -- Beim /reload (nicht beim Beenden) endet die Sitzung als Neuladen.
    if closing == false then
        local s = ns.session or ns.lastSession
        if s then s.reload = true end
    end
end)

ns.On("PLAYER_LOGOUT", function() ns.StopSession() end)

ns.On("PLAYER_SPECIALIZATION_CHANGED", function()
    local s = ns.session
    if not s then return end
    s.spec, s.role = ns.GetSpec()
    ns.UpdateCharacter()
end)
