-- Aus den Aufzeichnungen je Addon eine Aussage bilden.
local ADDON, ns = ...
local L = ns.L
local tinsert = table.insert

local R = {}
ns.Report = R

local DAY = 86400
local WINDOW = 7 * DAY       -- ohne Update zaehlt die letzte Woche
local SINCE = 14 * DAY       -- so lange gilt "seit dem Update"

-- "heute", "gestern", "vor 3 Tagen" nach Kalendertagen.
function R.when(t)
    local now = ns.now()
    local function day(x) return date("%Y%m%d", x) end
    if day(t) == day(now) then return L.TODAY end
    if day(t) == day(now - DAY) then return L.YESTERDAY end
    return L.DAYS_AGO:format(math.max(2, math.floor((now - t) / DAY + 0.5)))
end

local function norm(e) return e.norm or ns.Errors.Normalize(e.message) end

-- Nur behaupten, wenn die alte Version mit Aufzeichnung lief und seither nichts verloren ging.
local function newSinceUpdate(db, r)
    local u = r.update
    if not (u and u.old and u.oldRan and (db.lost or 0) < u.oldRan) then return false end
    local text = norm(r.sample)
    for _, e in ipairs(db.errors) do
        if (e.first < u.changed or (e.addon == r.addon and e.version ~= u.v)) and norm(e) == text then
            return false
        end
    end
    return true
end

-- Liefert Zeilen je Addon, die auffaelligsten zuerst.
function R.Rows()
    local db = ns.db
    if not db then return {} end
    local now = ns.now()
    local rows, byName = {}, {}
    local function row(name)
        local key = name or "?"
        local r = byName[key]
        if not r then
            local v = name and db.versions[name]
            local since = v and v.changed and now - v.changed <= SINCE and v or nil
            r = { addon = name, errors = 0, hitches = 0, confidence = "unclear", update = since }
            byName[key] = r
            tinsert(rows, r)
        end
        return r
    end

    for _, e in ipairs(db.errors) do
        local r = row(e.addon)
        local u = r.update
        if (u and e.version == u.v and e.last >= u.changed) or (not u and now - e.last <= WINDOW) then
            r.errors = r.errors + e.count
            if not r.sample or e.count > r.sample.count then r.sample = e end
            r.lastAt = math.max(r.lastAt or 0, e.last)
        end
    end
    -- Die Stufe gehoert zu dem Fehler, der genannt wird, nicht zum besten der Zeile.
    for _, r in ipairs(rows) do
        if r.sample then r.confidence = r.sample.confidence end
    end
    for _, h in ipairs(db.hitches) do
        local r = row(h.addon)
        local u = r.update
        if (u and h.version == u.v) or (not u and now - h.last <= WINDOW) then
            r.hitches = r.hitches + h.count
            -- Die Zeit misst der Client selbst: daran gibt es nichts zu raten.
            if r.errors == 0 then r.confidence = "certain" end
            r.lastAt = math.max(r.lastAt or 0, h.last)
        end
    end

    local out = {}
    for _, r in ipairs(rows) do
        if r.errors > 0 or r.hitches > 0 then
            -- "Neu seit dem Update": eine Meldung, die es mit der alten Version nicht gab.
            if r.sample and newSinceUpdate(db, r) then r.isNew = true end
            tinsert(out, r)
        end
    end
    table.sort(out, function(a, b)
        if (a.addon ~= nil) ~= (b.addon ~= nil) then return a.addon ~= nil end
        if (a.update ~= nil) ~= (b.update ~= nil) then return a.update ~= nil end
        local x, y = a.errors + a.hitches, b.errors + b.hitches
        if x ~= y then return x > y end
        return tostring(a.addon) < tostring(b.addon)
    end)
    return out
end

-- Der Satz ueber der Zeile.
function R.Headline(r)
    local name = r.addon and ns.title(r.addon)
    if not name then return L.NOBODY:format(r.errors) end
    local u = r.update
    if r.errors > 0 then
        local one = r.errors == 1
        if u and u.added then
            local form = one and L.NEW_ADDON_ONE or L.NEW_ADDON
            local line = form:format(R.when(u.changed), name, r.errors)
            -- Steht die Zeitangabe am Satzanfang, gross schreiben.
            if form:sub(1, 2) == "%s" then line = line:gsub("^%l", string.upper) end
            return line
        end
        if u then return (one and L.SINCE_UPDATE_ONE or L.SINCE_UPDATE):format(R.when(u.changed), name, r.errors) end
        return (one and L.ERRORS_ONE or L.ERRORS):format(name, r.errors)
    end
    if u and not u.added then return L.SINCE_UPDATE_STUTTER:format(R.when(u.changed), name, r.hitches) end
    return L.STUTTER:format(name, r.hitches)
end

local CONF = { certain = "CONF_CERTAIN", likely = "CONF_LIKELY", unclear = "CONF_UNCLEAR" }

-- Erklaerende Zeilen unter dem Satz.
function R.Details(r)
    local out = { L[CONF[r.confidence] or "CONF_UNCLEAR"] }
    local e = r.sample
    if e then
        if e.reason == "taint" then
            tinsert(out, L.WHY_TAINT)
        elseif e.lib and e.libHost and r.addon and e.libHost ~= r.addon then
            tinsert(out, L.WHY_LIB_OTHER:format(e.lib, ns.title(e.libHost)))
        elseif e.lib then
            tinsert(out, L.WHY_LIB:format(e.lib, ns.title(e.libHost or r.addon or "?")))
        elseif e.reason == "updated" then
            tinsert(out, L.WHY_UPDATED)
        elseif e.reason == "caller" then
            tinsert(out, L.WHY_CALLER)
        end
        if r.isNew then tinsert(out, L.WHY_NEW) end
        if r.hitches > 0 then tinsert(out, L.ALSO_STUTTER:format(r.hitches)) end
    end
    return table.concat(out, " ")
end

----------------------------------------------------------------------
-- Hinweis im Chat: hoechstens einmal je Addon und Sitzung, nie im Kampf.
----------------------------------------------------------------------

local told, queued = {}, false

local function announce()
    queued = false
    if not (ns.db and ns.db.settings.chat) then return end
    if ns.inCombat() then return end
    for _, r in ipairs(R.Rows()) do
        -- Ein einzelner Ruckler ist noch keine Meldung wert.
        if r.addon and not told[r.addon] and (r.errors > 0 or r.hitches >= 5) then
            told[r.addon] = true
            ns.say(R.Headline(r) .. " " .. L.OPEN_HINT)
            return
        end
    end
end

local function queue()
    if queued or not (C_Timer and C_Timer.After) then return end
    queued = true
    C_Timer.After(3, function() pcall(announce) end)
end

ns.OnNewError = function() queue(); if ns.UI then ns.UI.Dirty() end end
ns.OnHitch = function() queue(); if ns.UI then ns.UI.Dirty() end end
ns.On("PLAYER_REGEN_ENABLED", queue)
