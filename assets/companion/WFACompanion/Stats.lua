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
local CAPTURE_WAIT = 0.1  -- Pause zwischen Oberflaeche ausblenden und Aufnahme: so kurz wie moeglich
local CAPTURE_LIMIT = 3   -- Sekunden bis zur Rueckkehr der Oberflaeche, falls kein Ereignis kommt
local LATE_LIMIT = 10     -- so lange gilt ein spaetes Erfolgsereignis noch
local MAX_STEP = 120      -- groesster Zeitschritt, der als Spielzeit zaehlt (Luecken nach /reload zaehlen nicht)

local call, text, number = A.call, A.text, A.number
local c, cur, st          -- Charaktereintrag, laufende Sitzung, Summen
local lastMoney, ticker, lastTouch
local reloading = false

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

-- Eine Stufe sinkt nie. UnitLevel liefert nach einem Aufstieg teils noch die alte Stufe (oder einen geheimen Wert);
-- deshalb zaehlen auch die Aufstiege selbst (cur.ups), und ein kleinerer Wert ueberschreibt nichts.
local function raiseLevel(lv)
    local from, to = number(cur.levelFrom) or 0, number(cur.levelTo) or 0
    if from > 0 then to = max(to, from + (number(cur.ups) or 0)) end
    cur.levelTo = max(to, lv or 0)
    if c and cur.levelTo > (number(c.level) or 0) then c.level = cur.levelTo end
end

-- Sitzungsdauer, Stufe und Gegenstandsstufe nachfuehren.
local function touch()
    if not (cur and st) then return end
    local now = ns.now()
    -- Nur kleine Schritte zaehlen: eine Luecke (Neuladen, Absturz) ist keine Spielzeit.
    local delta = math.min(max(0, now - (lastTouch or now)), MAX_STEP)
    lastTouch = now
    cur.seconds = (cur.seconds or 0) + delta
    st.seconds = st.seconds + delta
    cur.touched = now
    raiseLevel(playerLevel())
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
    lastTouch = now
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

-- Ob /reload oder Abmelden, merkt man erst bei ADDONS_UNLOADING; die Reihenfolge zu PLAYER_LOGOUT ist egal.
ns.On("PLAYER_LOGOUT", function()
    if not cur then return end
    touch()
    cur.open = reloading
end)

-- /reload: die Sitzung bleibt offen, damit der naechste Start sie fortsetzt.
ns.On("ADDONS_UNLOADING", function(_, closing)
    if closing == false then
        reloading = true
        if cur then cur.open = true end
    end
end)

----------------------------------------------------------------------
-- Zaehler
----------------------------------------------------------------------

ns.On("PLAYER_LEVEL_UP", function(_, level)
    if not cur then return end
    st.levels = st.levels + 1
    cur.ups = (number(cur.ups) or 0) + 1
    raiseLevel(number(level))
    touch()
    if ns.db and ns.db.settings.autoPortrait then S.AutoSoon() end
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
    if not cur or ns.isSecret(id) or ns.isSecret(already) or already then return end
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

-- Nur die eigenen Erhalt-Zeilen zaehlen (nicht Wuerfel- oder Fremdzeilen). Die Muster stammen aus den
-- Spieltexten, damit es in jeder Sprache stimmt; fehlt eines, wird nichts erfasst.
local lootPatterns
local function buildPatterns()
    lootPatterns = {}
    for _, name in ipairs({ "LOOT_ITEM_SELF", "LOOT_ITEM_SELF_MULTIPLE", "LOOT_ITEM_PUSHED_SELF",
        "LOOT_ITEM_PUSHED_SELF_MULTIPLE", "LOOT_ITEM_CREATED_SELF", "LOOT_ITEM_CREATED_SELF_MULTIPLE" }) do
        local fmt = rawget(_G, name)
        if type(fmt) == "string" and fmt ~= "" then
            local pat = fmt:gsub("[%^%$%(%)%%%.%[%]%*%+%-%?]", "%%%0")
            pat = pat:gsub("%%%%s", "(.+)"):gsub("%%%%d", "%%d+")
            tinsert(lootPatterns, "^" .. pat .. "$")
        end
    end
end

local function ownLootLink(msg)
    if not lootPatterns then buildPatterns() end
    for _, pat in ipairs(lootPatterns) do
        local link = msg:match(pat)
        if link and link:find("|Hitem:", 1, true) then return link end
    end
    return nil
end

local function onLoot(msg, guid)
    if not cur then return end
    if type(msg) ~= "string" or ns.isSecret(msg) or ns.isSecret(guid) then return end
    local me = call(UnitGUID, "player")
    if type(me) ~= "string" or ns.isSecret(me) or guid ~= me then return end
    local link = ownLootLink(msg)
    if not link then return end
    link = link:match("|c.-|Hitem:%d+.-|h%[.-%]|h|r") or link:match("|Hitem:%d+.-|h%[.-%]|h")
    if not link then return end
    local id = tonumber(link:match("item:(%d+)"))
    local name = link:match("%[(.-)%]")
    if not id or not name then return end
    local q = lootQuality(link, id)
    if not q or q < 3 then return end
    if q == 4 or q == 5 then st.epicLoot = st.epicLoot + 1 end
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
-- bei Videos und im Vollbild-Fenster aus). Im Kampf ist UIParent geschuetzt: beginnt ein Kampf, waehrend die
-- Oberflaeche weg ist, kann sie erst danach zurueck. Darum ist das Fenster winzig (Aufnahme schon nach 0,1 s),
-- es wird nie im Kampf begonnen, und der Nutzer bekommt sofort einen Hinweis.

local shot            -- laufende Aufnahme: { taken = bool, hid = bool }
local late            -- Aufnahme nach Zeitlimit: ein spaeter Erfolg zaehlt noch
local restorePending = false
local autoPending = false

local function showUI()
    if not UIParent then return end
    if ns.inCombat() then restorePending = true; return end
    restorePending = false
    pcall(UIParent.Show, UIParent)
end

local function success()
    local ch = c or (A.Entry and A.Entry())
    if ch then ch.portraitShot = ns.now() end
    ns.say(L["Hero picture taken. The manager picks it up after you play."])
end

local function failure()
    ns.say(L["The hero picture could not be taken."])
end

-- soft: Zeitlimit ohne Ereignis; Erfolg darf noch folgen, die Fehlermeldung kommt erst spaeter.
local function finishShot(token, ok, soft)
    if shot ~= token then return end
    shot = nil
    if token.hid then
        showUI()
        if restorePending then ns.say(L["The interface returns after combat (or press Alt+Z)."]) end
    end
    if ok then
        success()
    elseif soft then
        late = token
        if C_Timer and C_Timer.After then
            pcall(C_Timer.After, LATE_LIMIT - CAPTURE_LIMIT, function()
                if late == token then late = nil; failure() end
            end)
        end
    else
        failure()
    end
end

function S.TakePortrait(auto)
    if shot then
        if not auto then ns.say(L["A picture is already being taken."]) end
        return false
    end
    if ns.inCombat() then
        if not auto then ns.say(L["Not available during combat."]) end
        return false
    end
    if type(Screenshot) ~= "function" or not UIParent then
        if not auto then failure() end
        return false
    end
    late = nil
    local token = { taken = false, hid = false }
    shot = token
    -- War die Oberflaeche schon aus (z. B. Alt+Z), bleibt sie nachher auch aus.
    local shown = true
    if UIParent.IsShown then
        local ok, v = pcall(UIParent.IsShown, UIParent)
        if ok and not ns.isSecret(v) then shown = v and true or false end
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
        pcall(C_Timer.After, CAPTURE_LIMIT, function() finishShot(token, false, true) end)
    end)
    return true
end

-- Automatisch nach einem Stufenaufstieg: nie im Kampf, sondern nach dem Kampf.
function S.AutoSoon()
    if ns.inCombat() then autoPending = true; return end
    if C_Timer and C_Timer.After then pcall(C_Timer.After, 4, function() pcall(S.TakePortrait, true) end) end
end

ns.On("SCREENSHOT_SUCCEEDED", function()
    if shot and shot.taken then finishShot(shot, true)
    elseif late then late = nil; success() end
end)
ns.On("SCREENSHOT_FAILED", function()
    if shot and shot.taken then finishShot(shot, false)
    elseif late then late = nil; failure() end
end)
ns.On("PLAYER_REGEN_DISABLED", function()
    if shot then finishShot(shot, false) end
end)
ns.On("PLAYER_REGEN_ENABLED", function()
    if restorePending and not shot then showUI() end
    if autoPending then
        autoPending = false
        if C_Timer and C_Timer.After then pcall(C_Timer.After, 2, function() pcall(S.TakePortrait, true) end) end
    end
end)

ns.Commands["portrait"] = function() S.TakePortrait(false) end
ns.Commands["bild"] = ns.Commands["portrait"]
