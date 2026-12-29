-- Ruckler: Blizzards Profiler zaehlt je Addon die Bilder, in denen es laenger als 50 ms rechnete.
-- Wir fragen den Zaehler nur alle zehn Sekunden ab; es gibt keine Arbeit je Bild.
local ADDON, ns = ...
local tinsert, tremove = table.insert, table.remove

local S = {}
ns.Stutter = S

local INTERVAL = 10
local TOP = 8
local MAX_DAYS = 40

local last = {}            -- Addon -> zuletzt gesehener Zaehlerstand
local loading = false

local function metricId(name)
    local E = Enum and Enum.AddOnProfilerMetric
    return E and E[name]
end

function S.Available()
    local P = C_AddOnProfiler
    if not (P and (P.GetTopKAddOnsForMetric or P.GetAddOnMetric) and metricId("CountTimeOver50Ms")) then return false end
    if P.IsEnabled then
        local ok, on = pcall(P.IsEnabled)
        if ok and not on then return false end
    end
    return true
end

local function counts()
    local P, id = C_AddOnProfiler, metricId("CountTimeOver50Ms")
    local out = {}
    if P.GetTopKAddOnsForMetric then
        local ok, list = pcall(P.GetTopKAddOnsForMetric, id, TOP)
        if ok and type(list) == "table" then
            for _, r in ipairs(list) do
                if type(r.addOnName) == "string" and not ns.isSecret(r.metricValue) then out[r.addOnName] = r.metricValue end
            end
            return out
        end
    end
    for _, name in ipairs(ns.Index().names) do
        local ok, v = pcall(P.GetAddOnMetric, name, id)
        if ok and type(v) == "number" and not ns.isSecret(v) and v > 0 then out[name] = v end
    end
    return out
end

-- hitches: Liste { addon, day, count, version, last }
local function add(name, n)
    local now = ns.now()
    local day = math.floor(now / 86400)
    local version = ns.version(name)
    local list = ns.db.hitches
    for _, h in ipairs(list) do
        if h.addon == name and h.day == day and h.version == version then
            h.count, h.last = h.count + n, now
            return
        end
    end
    tinsert(list, { addon = name, day = day, version = version, count = n, last = now })
    while #list > 0 and (day - list[1].day > MAX_DAYS or #list > 300) do tremove(list, 1) end
end

-- record = false: nur den Stand merken (nach Ladebildschirmen zaehlt das Laden nicht als Ruckler).
function S.Poll(record)
    if not (ns.db and ns.db.settings.record and S.Available()) then return end
    local found
    for name, v in pairs(counts()) do
        local before = last[name]
        -- Neu in den Top-Werten ohne Vorstand: erst ab dem naechsten Zuwachs zaehlen.
        if record and before and v > before and name ~= ADDON and not name:find("^Blizzard_") then
            add(name, v - before)
            found = name
        end
        last[name] = v
    end
    if found and ns.OnHitch then ns.OnHitch(found) end
end

local function reset()
    -- Alle Staende holen, damit auch ein spaeter auffaelliges Addon einen Vorstand hat.
    local P, id = C_AddOnProfiler, metricId("CountTimeOver50Ms")
    for _, name in ipairs(ns.Index().names) do
        local ok, v = pcall(P.GetAddOnMetric, name, id)
        if ok and type(v) == "number" and not ns.isSecret(v) then last[name] = v end
    end
end

ns.On("LOADING_SCREEN_ENABLED", function() loading = true end)
ns.On("LOADING_SCREEN_DISABLED", function()
    loading = false
    if C_Timer and C_Timer.After then
        C_Timer.After(5, function() if S.Available() and C_AddOnProfiler.GetAddOnMetric then pcall(reset) end end)
    end
    S.settledAt = (GetTime and GetTime() or 0) + 5
end)
ns.On("PLAYER_LOGIN", function()
    if C_Timer and C_Timer.NewTicker then
        C_Timer.NewTicker(INTERVAL, function()
            if loading then return end
            pcall(S.Poll, not (S.settledAt and GetTime and GetTime() < S.settledAt + INTERVAL))
        end)
    end
end)
