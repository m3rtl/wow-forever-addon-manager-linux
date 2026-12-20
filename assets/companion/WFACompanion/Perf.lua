-- WFACompanion: Leistung messen (FPS, Latenz, CPU, Speicher, Kampfzeit, Ladebildschirme).
-- Speicher wird selten und nie im Kampf gemessen, CPU nur alle fuenf Minuten und beim Beenden:
-- so steht auch bei einem /reload der letzte Stand in der Sitzung. (Geschrieben wird die Datei nur bei Abmelden und /reload.)
local ADDON, ns = ...
local L = ns.L
local tinsert, floor, min, max = table.insert, math.floor, math.min, math.max

local P = {}
ns.Perf = P

local TICK = 5                 -- Sekunden
local FPS_WINDOW = 12          -- Ticks je 60-s-Fenster
local CPU_EVERY = 60           -- Ticks = 5 Minuten

local st
local function reset()
    st = {
        ticks = 0,
        fpsSum = 0, fpsN = 0, winSum = 0, winN = 0, winMin = nil,
        latHome = 0, latWorld = 0, latN = 0,
        combatStart = nil, combatSec = 0, encounters = 0,
        loadStart = nil, loadCount = 0, loadTotal = 0, loadMax = 0,
        cpuDue = false, memTicks = 0,
    }
    ns.stats = st
end
reset()

local function metricEnum()
    local E = Enum and Enum.AddOnProfilerMetric
    return E
end

local function profilerOK()
    local C = C_AddOnProfiler
    return C and C.GetAddOnMetric and metricEnum() ~= nil
end

local function metric(name, which)
    local E = metricEnum()
    if not (E and E[which]) then return nil end
    local ok, v = pcall(C_AddOnProfiler.GetAddOnMetric, name, E[which])
    if ok then return ns.round(v) end
    return nil
end

----------------------------------------------------------------------
-- In die Sitzung schreiben
----------------------------------------------------------------------

local function writeBasics(s)
    if st.fpsN > 0 then
        local mn = st.winMin
        -- Ein angefangenes Fenster zaehlt erst ab 3 Messungen.
        if st.winN >= 3 then
            local avg = st.winSum / st.winN
            mn = mn and min(mn, avg) or avg
        end
        s.fps = {
            avg = ns.round(st.fpsSum / st.fpsN) or 0,
            min = ns.round(mn or (st.fpsSum / st.fpsN)) or 0,
            samples = st.fpsN,
        }
    end
    if st.latN > 0 then
        s.latency = {
            home = ns.round(st.latHome / st.latN, 0) or 0,
            world = ns.round(st.latWorld / st.latN, 0) or 0,
        }
    end
    local combat = st.combatSec
    if st.combatStart and GetTime then combat = combat + max(0, GetTime() - st.combatStart) end
    s.combatSec = ns.round(combat, 0) or 0
    s.encounters = st.encounters
    s.loading = { count = st.loadCount, totalMs = ns.round(st.loadTotal, 0) or 0, maxMs = ns.round(st.loadMax, 0) or 0 }
end

function P.WriteCpu()
    local s = ns.session
    if not s or not profilerOK() then return false end
    for _, a in ipairs(ns.loadedAddons()) do
        local e = ns.AddonEntry(a.name)
        if e then
            e.cpuAvg = metric(a.name, "SessionAverageTime") or e.cpuAvg
            e.cpuPeak = metric(a.name, "PeakTime") or e.cpuPeak
            e.cpuEnc = metric(a.name, "EncounterAverageTime") or e.cpuEnc
            e.over100 = metric(a.name, "CountTimeOver100Ms") or e.over100
            e.over500 = metric(a.name, "CountTimeOver500Ms") or e.over500
        end
    end
    return true
end

-- Misst den Speicher aller geladenen Addons (teuer: nie im Kampf, nie je Bild).
function P.MeasureMemory()
    if ns.inCombat() then return false, "combat" end
    if not (UpdateAddOnMemoryUsage and GetAddOnMemoryUsage) then return false, "missing" end
    if not pcall(UpdateAddOnMemoryUsage) then return false, "failed" end
    local s = ns.session
    for _, a in ipairs(ns.loadedAddons()) do
        local ok, kb = pcall(GetAddOnMemoryUsage, a.index)
        kb = ok and ns.round(kb) or nil
        if kb then
            a.memKB = kb
            local e = s and ns.AddonEntry(a.name)
            if e then
                e.memKB = ns.round(kb, 0)
                e.memPeakKB = max(e.memPeakKB or 0, e.memKB)
            end
        end
    end
    P.lastMemoryAt = ns.now()
    return true
end

----------------------------------------------------------------------
-- Takt
----------------------------------------------------------------------

local function tick()
    local s, db = ns.session, ns.db
    if not (s and db and db.settings.recordPerf) then return end
    st.ticks = st.ticks + 1

    if GetFramerate then
        local ok, fps = pcall(GetFramerate)
        fps = ok and ns.round(fps) or nil
        if fps then
            st.fpsSum, st.fpsN = st.fpsSum + fps, st.fpsN + 1
            st.winSum, st.winN = st.winSum + fps, st.winN + 1
        end
    end
    if st.ticks % FPS_WINDOW == 0 then
        if st.winN > 0 then
            local avg = st.winSum / st.winN
            st.winMin = st.winMin and min(st.winMin, avg) or avg
        end
        st.winSum, st.winN = 0, 0
        if GetNetStats then
            local ok, _, _, home, world = pcall(GetNetStats)
            if ok and type(home) == "number" and type(world) == "number"
                and not ns.isSecret(home) and not ns.isSecret(world) then
                st.latHome, st.latWorld, st.latN = st.latHome + home, st.latWorld + world, st.latN + 1
            end
        end
    end
    if s.spec == "" and st.ticks % 6 == 0 then
        s.spec, s.role = ns.GetSpec()
        if s.spec ~= "" then ns.UpdateCharacter() end
    end

    local fight = ns.inCombat()
    if st.ticks % CPU_EVERY == 0 then st.cpuDue = true end
    if st.cpuDue and not fight then
        st.cpuDue = false
        P.WriteCpu()
    end
    local minutes = db.settings.memoryMinutes
    if minutes > 0 then
        st.memTicks = st.memTicks + 1
        if st.memTicks >= minutes * 60 / TICK and not fight then
            st.memTicks = 0
            P.MeasureMemory()
        end
    end
    writeBasics(s)
end

local ticker

-- Werte aus der Zeit vor der Sitzung (erster Ladebildschirm) bleiben bewusst erhalten.
function P.OnSessionStart()
    if ticker then pcall(ticker.Cancel, ticker) end
    if C_Timer and C_Timer.NewTicker then
        local ok, t = pcall(C_Timer.NewTicker, TICK, function() pcall(tick) end)
        ticker = ok and t or nil
    end
end

function P.OnSessionStop()
    local s = ns.session
    if not s then return end
    if ns.db.settings.recordPerf then
        writeBasics(s)
        P.WriteCpu()
    end
    if ticker then pcall(ticker.Cancel, ticker); ticker = nil end
    reset()
end

----------------------------------------------------------------------
-- Ereignisse (laufen auch vor der Sitzung, damit der erste Ladebildschirm zaehlt)
----------------------------------------------------------------------

local function perfOn() return not ns.db or ns.db.settings.recordPerf end

ns.On("PLAYER_REGEN_DISABLED", function()
    ns.combatFlag = true
    if perfOn() and GetTime then st.combatStart = GetTime() end
end)
ns.On("PLAYER_REGEN_ENABLED", function()
    ns.combatFlag = false
    if st.combatStart and GetTime then
        st.combatSec = st.combatSec + max(0, GetTime() - st.combatStart)
        st.combatStart = nil
    end
end)
ns.On("ENCOUNTER_START", function()
    if perfOn() then st.encounters = st.encounters + 1 end
end)
ns.On("LOADING_SCREEN_ENABLED", function()
    st.loadStart = ns.dps()
end)
ns.On("LOADING_SCREEN_DISABLED", function()
    if not st.loadStart then return end
    local dur = max(0, ns.dps() - st.loadStart)
    st.loadStart = nil
    st.loadCount = st.loadCount + 1
    st.loadTotal = st.loadTotal + dur
    st.loadMax = max(st.loadMax, dur)
    if ns.session and perfOn() then writeBasics(ns.session) end
end)

----------------------------------------------------------------------
-- Auswertung fuer Oberflaeche und Chat
----------------------------------------------------------------------

-- Liefert Zeilen {name,title,avg,recent,peak,mem} nach CPU (oder Speicher) sortiert, oder nil.
function P.Top(limit, byMemory)
    local list = ns.loadedAddons()
    local hasCpu = profilerOK()
    if not hasCpu and not byMemory then return nil end
    for _, a in ipairs(list) do
        if hasCpu then
            a.avg = metric(a.name, "SessionAverageTime") or 0
            a.recent = metric(a.name, "RecentAverageTime") or 0
            a.peak = metric(a.name, "PeakTime") or 0
        end
        local e = ns.session and ns.session.addons[a.name]
        a.mem = a.memKB or (e and e.memKB) or 0
    end
    table.sort(list, function(x, y)
        if byMemory then
            if x.mem ~= y.mem then return x.mem > y.mem end
        else
            if (x.avg or 0) ~= (y.avg or 0) then return (x.avg or 0) > (y.avg or 0) end
        end
        return x.name < y.name
    end)
    local out = {}
    for i = 1, min(limit, #list) do out[i] = list[i] end
    return out
end

function P.PrintTop(memory)
    if memory then
        local ok, why = P.MeasureMemory()
        if not ok then
            ns.say(why == "combat" and L["Not available during combat."] or L["Memory cannot be measured here."])
            return
        end
    end
    local rows = P.Top(10, memory)
    if not rows then
        ns.say(L["CPU values are not available in this game version."])
        return
    end
    ns.say(memory and L["Most memory (MB):"] or L["Slowest addons (ms per frame, on average):"])
    for i, r in ipairs(rows) do
        local v = memory and string.format("%.1f", (r.mem or 0) / 1024) or string.format("%.2f", r.avg or 0)
        pcall(print, string.format("  %d. %s  %s", i, r.title or r.name, v))
    end
end
