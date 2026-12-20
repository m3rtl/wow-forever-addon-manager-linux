-- WFACompanion: Statistiken je Charakter (Summen und Sitzungen mit Highlights), Spielzeit, Heldenbild.
-- Regel wie im Kern: nichts hier wirft je einen Fehler; jede API wird geprueft und per pcall gerufen.
local ADDON, ns = ...
local L = ns.L
local A = ns.Arsenal
local S = {}
ns.Stats = S

local tinsert, tremove = table.insert, table.remove
local max = math.max

local MAX_SESSIONS = 20   -- je Charakter; die Summen in `stats` bleiben
local MAX_LIST = 10       -- Erfolge, Beute, Zonen je Sitzung
local GAP = 600           -- so kurz nach einem /reload wird dieselbe Sitzung fortgesetzt
local TICK = 60           -- Sekunden: haelt Dauer und Gegenstandsstufe fuer Abstuerze aktuell
local CAPTURE_WAIT = 0.5  -- Pause zwischen Oberflaeche ausblenden und Aufnahme
local CAPTURE_LIMIT = 3   -- Sekunden bis zur Rueckkehr der Oberflaeche, falls kein Ereignis kommt

local call, text, number = A.call, A.text, A.number
local c, cur, st          -- Charaktereintrag, laufende Sitzung, Summen
local lastMoney, ticker

----------------------------------------------------------------------
-- Datenstruktur
----------------------------------------------------------------------

local COUNTERS = { "sessions", "seconds", "levels", "quests", "deaths", "achievements", "moneyGained", "epicLoot" }

local function ensureStats(ch)
    if type(ch.stats) ~= "table" then ch.stats = {} end
    local s = ch.stats
    for _, k in ipairs(COUNTERS) do
        if type(s[k]) ~= "number" then s[k] = 0 end
    end
    if type(s.bestIlvl) ~= "number" then s.bestIlvl = 0 end
    if type(s.firstSeen) ~= "number" or s.firstSeen <= 0 then s.firstSeen = ns.now() end
    if type(ch.sessions) ~= "table" then ch.sessions = {} end
    return s
end

local function equippedIlvl()
    local avg, equipped = call(GetAverageItemLevel)
    avg, equipped = number(avg), number(equipped)
    local v = equipped or avg
    if v and v > 0 then return ns.round(v, 1) end
    return nil
end

local function playerLevel()
    local lv = number(call(UnitLevel, "player"))
    if lv and lv > 0 then return lv end
    return nil
end

-- Sitzungsdauer, Stufe und Gegenstandsstufe nachfuehren.
local function touch()
    if not (cur and st) then return end
    local now = ns.now()
    local secs = max(0, now - (cur.start or now))
    local delta = secs - (cur.seconds or 0)
    if delta > 0 then st.seconds = st.seconds + delta end
    cur.seconds = secs
    cur.touched = now
    local lv = playerLevel()
    if lv then cur.levelTo = lv end
    if not ns.inCombat() then
        local il = equippedIlvl()
        if il then
            if not cur.ilvlFrom or cur.ilvlFrom <= 0 then cur.ilvlFrom = il end
            cur.ilvlTo = il
            if il > st.bestIlvl then st.bestIlvl = il end
        end
    end
end

local function addUnique(list, value)
    if #list >= MAX_LIST then return false end
    for i = 1, #list do
        if list[i] == value then return false end
    end
    tinsert(list, value)
    return true
end

local function addZone()
    if not cur then return end
    local zone = text(call(GetRealZoneText), 80) or text(call(GetZoneText), 80)
    if zone then addUnique(cur.zones, zone) end
end

----------------------------------------------------------------------
-- Sitzung beginnen / fortsetzen / beenden
----------------------------------------------------------------------

function S.Start()
    if cur then return end
    local ch = A.Entry and A.Entry()
    if not ch then return end
    c, st = ch, ensureStats(ch)
    local now = ns.now()
    local list = c.sessions
    -- Nach /reload (oder Absturz) bleibt die Sitzung offen: kurz danach wird sie fortgesetzt statt doppelt gezaehlt.
    local prev = list[1]
    if type(prev) == "table" and prev.open then
        local last = type(prev.touched) == "number" and prev.touched or ((prev.start or 0) + (prev.seconds or 0))
        if now >= last and now - last < GAP then
            cur = prev
        else
            prev.open = false
        end
    end
    if not cur then
        cur = { start = now, seconds = 0, open = true, moneyDelta = 0, quests = 0, deaths = 0,
            achievements = {}, loot = {}, zones = {}, levelFrom = playerLevel() or 0, ilvlFrom = equippedIlvl() or 0 }
        cur.levelTo = cur.levelFrom
        cur.ilvlTo = cur.ilvlFrom
        cur.moneyStart = number(call(GetMoney)) or 0
        tinsert(list, 1, cur)
        while #list > MAX_SESSIONS do tremove(list) end
        st.sessions = st.sessions + 1
    end
    cur.open = true
    for _, k in ipairs({ "achievements", "loot", "zones" }) do
        if type(cur[k]) ~= "table" then cur[k] = {} end
    end
    if type(cur.moneyDelta) ~= "number" then cur.moneyDelta = 0 end
    lastMoney = number(call(GetMoney))
    touch()
    if C_Timer and C_Timer.After then
        pcall(C_Timer.After, 5, function() pcall(addZone) end)
    end
    if not ticker and C_Timer and C_Timer.NewTicker then
        local ok, t = pcall(C_Timer.NewTicker, TICK, function() pcall(touch) end)
        if ok then ticker = t end
    end
end

-- Spielzeit: die Zeilen im Chat sind Sache von Blizzard; wir lesen das Ereignis nur mit.
ns.On("TIME_PLAYED_MSG", function(_, total, level)
    local ch = c or (A.Entry and A.Entry())
    if not ch then return end
    total, level = number(total), number(level)
    if total and total >= 0 then ch.playedTotal = math.floor(total) end
    if level and level >= 0 then ch.playedLevel = math.floor(level) end
end)

-- Abfragen nur, wenn der Nutzer es eingeschaltet hat: Das Spiel schreibt dann zwei Zeilen in den Chat; sie
-- ohne Eingriff in Blizzards Chatfenster (und damit ohne Taint-Risiko) zu unterdruecken, geht nicht.
local function requestPlayed()
    if not (ns.db and ns.db.settings.requestPlayed) then return end
    if ns.inCombat() or not RequestTimePlayed then return end
    pcall(RequestTimePlayed)
end

ns.On("PLAYER_ENTERING_WORLD", function(_, isInitial, isReload)
    if isInitial or isReload then
        S.Start()
        if isInitial and C_Timer and C_Timer.After then pcall(C_Timer.After, 8, function() pcall(requestPlayed) end) end
    else
        touch()
    end
end)

ns.On("PLAYER_LOGOUT", function()
    if not cur then return end
    touch()
    cur.open = false
end)

-- /reload: die Sitzung bleibt offen, damit der naechste Start sie fortsetzt.
ns.On("ADDONS_UNLOADING", function(_, closing)
    if cur and closing == false then cur.open = true end
end)

----------------------------------------------------------------------
-- Zaehler
----------------------------------------------------------------------

ns.On("PLAYER_LEVEL_UP", function(_, level)
    if not cur then return end
    st.levels = st.levels + 1
    local lv = number(level)
    if lv and lv > 0 then cur.levelTo = lv end
    touch()
    if ns.db and ns.db.settings.autoPortrait and C_Timer and C_Timer.After then
        pcall(C_Timer.After, 4, function() pcall(S.TakePortrait, true) end)
    end
end)

ns.On("QUEST_TURNED_IN", function()
    if not cur then return end
    cur.quests = (cur.quests or 0) + 1
    st.quests = st.quests + 1
end)

ns.On("PLAYER_DEAD", function()
    if not cur then return end
    cur.deaths = (cur.deaths or 0) + 1
    st.deaths = st.deaths + 1
end)

ns.On("ACHIEVEMENT_EARNED", function(_, id, already)
    if not cur or already or ns.isSecret(id) then return end
    st.achievements = st.achievements + 1
    local _, name = call(GetAchievementInfo, id)
    name = text(name, 80)
    if name then addUnique(cur.achievements, name) end
end)

-- Geld: nur der Unterschied zum zuletzt gesehenen Stand; Kupfer.
ns.On("PLAYER_MONEY", function()
    if not cur then return end
    local now = number(call(GetMoney))
    if not now then return end
    if lastMoney then
        local d = now - lastMoney
        cur.moneyDelta = cur.moneyDelta + d
        if d > 0 then st.moneyGained = st.moneyGained + d end
    end
    lastMoney = now
end)

ns.On("ZONE_CHANGED_NEW_AREA", function()
    if cur then addZone() end
end)

-- Beute: CHAT_MSG_LOOT ist die einzige Quelle fuer alle eigenen Funde. Der Text kann in Einschraenkungen
-- (Kampf, Begegnungen) ein geheimer Wert sein; dann wird er nie angefasst und die Beute einfach nicht erfasst.
local COLOR_QUALITY = { ["9d9d9d"] = 0, ["ffffff"] = 1, ["1eff00"] = 2, ["0070dd"] = 3, ["a335ee"] = 4, ["ff8000"] = 5,
    ["e6cc80"] = 6, ["00ccff"] = 7 }

local function lootQuality(link, id)
    local q
    if C_Item and C_Item.GetItemQualityByID then q = number((call(C_Item.GetItemQualityByID, link))) end
    if not q and C_Item and C_Item.GetItemInfo then
        local _, _, q2 = call(C_Item.GetItemInfo, link)
        q = number(q2)
    end
    if not q and GetItemInfo then
        local _, _, q2 = call(GetItemInfo, link)
        q = number(q2)
    end
    if not q then
        local n = link:match("|cnIQ(%d):")
        if n then q = tonumber(n) end
    end
    if not q then
        local hex = link:match("|cff(%x%x%x%x%x%x)|Hitem")
        if hex then q = COLOR_QUALITY[hex:lower()] end
    end
    return q
end

local function onLoot(msg, guid)
    if not cur then return end
    if type(msg) ~= "string" or ns.isSecret(msg) or ns.isSecret(guid) then return end
    local me = call(UnitGUID, "player")
    if type(me) ~= "string" or ns.isSecret(me) or guid ~= me then return end
    local link = msg:match("|c.-|Hitem:%d+.-|h%[.-%]|h|r") or msg:match("|Hitem:%d+.-|h%[.-%]|h")
    if not link then return end
    local id = tonumber(link:match("item:(%d+)"))
    local name = link:match("%[(.-)%]")
    if not id or not name then return end
    local q = lootQuality(link, id)
    if not q or q < 3 then return end
    if q >= 4 then st.epicLoot = st.epicLoot + 1 end
    if #cur.loot >= MAX_LIST then return end
    for i = 1, #cur.loot do
        if cur.loot[i].id == id then return end
    end
    name = text(name, 80)
    if name then tinsert(cur.loot, { name = name, quality = q, id = id }) end
end

ns.On("CHAT_MSG_LOOT", function(_, msg, _, _, _, _, _, _, _, _, _, _, guid)
    onLoot(msg, guid)
end)

----------------------------------------------------------------------
-- Heldenbild
----------------------------------------------------------------------
-- UIParent:Hide() ist ausserhalb des Kampfs fuer Addons erlaubt (auch Blizzard blendet so im Bildschirmfoto-Modus,
-- im Vollbild-Fenster und bei Videos aus; im Kampf ist UIParent geschuetzt). Deshalb nie im Kampf und die
-- Rueckkehr der Oberflaeche haengt nicht an einem einzelnen Ereignis, sondern hat ein Zeitlimit.

local shot            -- laufende Aufnahme: { taken = bool, hid = bool }
local restorePending = false

local function showUI()
    if not UIParent then return end
    if ns.inCombat() then restorePending = true; return end
    restorePending = false
    pcall(UIParent.Show, UIParent)
end

local function finishShot(token, success)
    if shot ~= token then return end
    shot = nil
    if token.hid then showUI() end
    if success then
        local ch = c or (A.Entry and A.Entry())
        if ch then ch.portraitShot = ns.now() end
        ns.say(L["Hero picture taken. The manager picks it up after you play."])
    else
        ns.say(L["The hero picture could not be taken."])
    end
end

function S.TakePortrait(auto)
    if shot then return false end
    if ns.inCombat() then
        if not auto then ns.say(L["Not available during combat."]) end
        return false
    end
    if type(Screenshot) ~= "function" or not UIParent then
        if not auto then ns.say(L["The hero picture could not be taken."]) end
        return false
    end
    local token = { taken = false, hid = false }
    shot = token
    -- War die Oberflaeche schon aus (z. B. Alt+Z), bleibt sie nachher auch aus.
    local shown = true
    if UIParent.IsShown then
        local ok, v = pcall(UIParent.IsShown, UIParent)
        shown = not ok or v and true or false
    end
    if shown then token.hid = pcall(UIParent.Hide, UIParent) end
    if not (C_Timer and C_Timer.After) then
        finishShot(token, false)
        return false
    end
    pcall(C_Timer.After, CAPTURE_WAIT, function()
        if shot ~= token then return end
        if ns.inCombat() then finishShot(token, false); return end
        token.taken = true
        local ok = pcall(Screenshot)
        if not ok then finishShot(token, false); return end
        pcall(C_Timer.After, CAPTURE_LIMIT, function() finishShot(token, false) end)
    end)
    return true
end

ns.On("SCREENSHOT_SUCCEEDED", function()
    if shot and shot.taken then finishShot(shot, true) end
end)
ns.On("SCREENSHOT_FAILED", function()
    if shot and shot.taken then finishShot(shot, false) end
end)
-- Beginnt waehrenddessen ein Kampf, geht die Oberflaeche sofort zurueck, wenn das noch erlaubt ist,
-- sonst gleich nach dem Kampf.
ns.On("PLAYER_REGEN_DISABLED", function()
    if shot then finishShot(shot, false) end
end)
ns.On("PLAYER_REGEN_ENABLED", function()
    if restorePending and not shot then showUI() end
end)

ns.Commands["portrait"] = function() S.TakePortrait(false) end
ns.Commands["bild"] = ns.Commands["portrait"]
