-- WFACompanion: Arsenal. Haelt je Charakter Beruf, Ausruestung und Eckdaten in WFACompanionDB.characters aktuell.
-- Regel wie im Kern: nichts hier wirft je einen Fehler; jede API wird vorher geprueft und per pcall gerufen.
local ADDON, ns = ...
local A = {}
ns.Arsenal = A

local tinsert = table.insert
local MAX_GEAR = 19
local MAX_PROFS = 8

-- Verzoegerung je Gruppe: Geld aendert sich staendig, alles andere selten.
local DELAY = { all = 4, prof = 3, gear = 3, guild = 3, basic = 3, money = 20, bags = 4, bank = 1 }
A.pending = {}   -- Gruppe -> true, solange etwas nachzuholen ist
local scheduled = {}
local gearRetries = 0

-- Aufruf mit Schutz; liefert nil bei Fehler, fehlender Funktion oder Secret-Rueckgabe.
local function call(fn, ...)
    if type(fn) ~= "function" then return nil end
    local r = { pcall(fn, ...) }
    if not r[1] then return nil end
    for i = 2, #r do
        if ns.isSecret(r[i]) then r[i] = nil end
    end
    return unpack(r, 2, #r)
end

local function text(v, limit)
    if type(v) ~= "string" then return nil end
    local s = ns.str(v, limit or 80)
    if s == nil or s == "" then return nil end
    return ns.plain(s)
end

local function number(v)
    if type(v) ~= "number" or ns.isSecret(v) then return nil end
    if v ~= v or v == math.huge or v == -math.huge then return nil end
    return v
end

-- Fuer Stats.lua: gleiche geschuetzte Zugriffe und derselbe Charaktereintrag.
A.call, A.text, A.number = call, text, number

-- Trenner zwischen Vor- und Nachname laut Spielquelltext (Constants.CharacterNameSeparatorConsts).
local function surnameSeparator()
    local c = rawget(_G, "Constants")
    local sep = type(c) == "table" and type(c.CharacterNameSeparatorConsts) == "table"
        and c.CharacterNameSeparatorConsts.CHARACTERNAME_SURNAME_SEPARATOR
    if type(sep) == "string" and sep ~= "" then return sep end
    return "-"
end

-- Vor- und Nachname des Spielers. Forever liefert den Nachnamen als zweiten Rueckgabewert von
-- UnitName (NameUtil.FormatUnitNameForDisplay); bei "regionalen eindeutigen Namen" steckt er
-- stattdessen im Namen selbst (NameUtil.GetUnitFirstName teilt ihn dort am Trenner ab).
function A.Names()
    if not UnitName then return nil end
    local name, second = call(UnitName, "player")
    name = text(name, 60)
    if not name then return nil end
    local surname = text(second, 60)
    local sep = surnameSeparator()
    if not surname and RegionalUniqueNamesEnabled then
        local on = call(RegionalUniqueNamesEnabled)
        if on then
            local a, b = name:match("^([^%-]+)%-(.+)$")
            if sep ~= "-" then
                local i, j = name:find(sep, 1, true)
                if i and i > 1 then a, b = name:sub(1, i - 1), name:sub(j + 1) end
            end
            if a and b and b ~= "" then name, surname = a, b end
        end
    end
    local full = name
    if surname then full = name .. sep .. surname end
    return name, surname, full
end

----------------------------------------------------------------------
-- Gruppen einlesen
----------------------------------------------------------------------

local function readBasic(c)
    local _, surname, full = A.Names()
    if full then c.fullName = full end
    c.surname = surname
    local _, classFile = call(UnitClass, "player")
    classFile = text(classFile, 20)
    if classFile then c.classFile = classFile end
    local race, raceFile = call(UnitRace, "player")
    race = text(race, 40)
    if race then c.race = race end
    raceFile = text(raceFile, 30)
    if raceFile then c.raceFile = raceFile end
    local faction = call(UnitFactionGroup, "player")
    faction = text(faction, 20)
    if faction then c.faction = faction end
    local lv = number(call(UnitLevel, "player"))
    -- Direkt nach einem Aufstieg kann noch die alte Stufe kommen; zuruecksetzen darf nur der Sitzungsbeginn (Core).
    if lv and lv > (number(c.level) or 0) then c.level = lv end
    local zone = text(call(GetRealZoneText), 80) or text(call(GetZoneText), 80)
    if zone then c.zone = zone end
    local pts = number(call(GetTotalAchievementPoints))
    if pts then c.achievementPoints = pts end
    local avg, equipped = call(GetAverageItemLevel)
    avg, equipped = number(avg), number(equipped)
    if equipped then c.ilvl = ns.round(equipped, 1) end
    if avg then c.ilvlMax = ns.round(avg, 1) end
end

local function readGuild(c)
    if not GetGuildInfo then return end
    local ok, name, rank = pcall(GetGuildInfo, "player")
    if not ok then return end
    name = text(name, 60)
    if name then
        c.guild = name
        c.guildRank = text(rank, 60) or ""
        return
    end
    -- Gildendaten laden nach dem Login spaeter nach: nur loeschen, wenn sicher keine Gilde da ist.
    local inGuild = call(IsInGuild)
    if inGuild == false or inGuild == 0 then
        c.guild, c.guildRank = "", ""
    elseif inGuild then
        A.Mark("guild", 10)
    end
end

local function readMoney(c)
    local m = number(call(GetMoney))
    if m and m >= 0 then c.money = math.floor(m) end
end

local function readProfessions(c)
    if not (GetProfessions and GetProfessionInfo) then return end
    -- prim1, prim2, sec1..sec5 wie im Berufefenster.
    local ok, a, b, c3, d, e, f, g = pcall(GetProfessions)
    if not ok then return end
    local idx = { a, b, c3, d, e, f, g }
    local out = {}
    -- GetProfessions kann Luecken (nil) liefern, daher feste Positionen 1..7 statt ipairs.
    for pos = 1, 7 do
        local i = idx[pos]
        if type(i) == "number" and not ns.isSecret(i) and #out < MAX_PROFS then
            local ok2, name, icon, rank, maxRank, _, _, skillLine = pcall(GetProfessionInfo, i)
            name = ok2 and text(name, 60) or nil
            if name then
                rank, maxRank = number(rank) or 0, number(maxRank) or 0
                -- Wie das Berufebuch: bei 0/0 die Stufe ueber die Berufszeile nachfragen.
                if rank == 0 and maxRank == 0 and number(skillLine) and C_TradeSkillUI
                    and C_TradeSkillUI.GetProfessionInfoBySkillLineID then
                    local okI, info = pcall(C_TradeSkillUI.GetProfessionInfoBySkillLineID, skillLine)
                    if okI and type(info) == "table" then
                        rank = number(info.skillLevel) or 0
                        maxRank = number(info.maxSkillLevel) or 0
                    end
                end
                local p = {
                    name = name,
                    skillLine = number(skillLine) or 0,
                    rank = rank,
                    max = maxRank,
                    kind = pos <= 2 and "primary" or "secondary",
                }
                if type(icon) == "number" and not ns.isSecret(icon) then p.icon = icon
                elseif type(icon) == "string" then p.icon = text(icon, 120) end
                tinsert(out, p)
            end
        end
    end
    c.professions = out
end

local function itemLevelAndQuality(link, id)
    local ilvl, quality
    if C_Item and C_Item.GetDetailedItemLevelInfo then
        ilvl = number((call(C_Item.GetDetailedItemLevelInfo, link)))
    end
    if C_Item and C_Item.GetItemQualityByID then
        quality = number((call(C_Item.GetItemQualityByID, link)))
    end
    if (not ilvl or not quality) and GetItemInfo then
        local _, _, q, lv = call(GetItemInfo, link)
        quality = quality or number(q)
        ilvl = ilvl or number(lv)
    end
    return ilvl, quality
end

-- Verzauberung und Bonusnummern aus einem Gegenstandslink; damit zeigt der Manager die echten Werte
-- (z. B. „des Tigers“). Aufbau: item:id:enchant:gem1-4:suffix:unique:level:spec:mask:context:numBonus:b1:b2...
function A.LinkExtras(link)
    local body = link:match("item:([%-%d:]+)")
    if not body then return nil end
    local f = {}
    for v in (body .. ":"):gmatch("([^:]*):") do f[#f + 1] = v end
    local ench = tonumber(f[2])
    if ench == 0 then ench = nil end
    local n = math.min(tonumber(f[13]) or 0, 16)
    local out = {}
    for i = 1, n do
        local b = tonumber(f[13 + i])
        if b then out[#out + 1] = tostring(b) end
    end
    return ench, #out > 0 and table.concat(out, ":") or nil
end

local function readGear(c)
    if not GetInventoryItemLink then return end
    local first = type(INVSLOT_FIRST_EQUIPPED) == "number" and INVSLOT_FIRST_EQUIPPED or 1
    local last = type(INVSLOT_LAST_EQUIPPED) == "number" and INVSLOT_LAST_EQUIPPED or 19
    local out, missing = {}, false
    for slot = first, last do
        if #out >= MAX_GEAR then break end
        local link = call(GetInventoryItemLink, "player", slot)
        if type(link) == "string" and link ~= "" then
            local id = tonumber(link:match("item:(%d+)"))
            local name = link:match("%[(.-)%]")
            if id then
                local ilvl, quality = itemLevelAndQuality(link, id)
                local ench, bonus = A.LinkExtras(link)
                if not ilvl then missing = true end
                tinsert(out, {
                    slot = slot, id = id,
                    name = text(name, 80) or "",
                    ilvl = ilvl, quality = quality,
                    ench = ench, bonus = bonus,
                    icon = number(call(GetInventoryItemTexture, "player", slot)),
                })
            end
        end
    end
    c.gear = out
    return missing
end

-- Werte, wie das Charakterfenster sie zeigt. Der Manager rechnet daraus, was Talente beisteuern (Trefferwertung)
-- und wie sich die Werte mit anderer Ausruestung aendern. Unbekanntes bleibt weg.
local function readStats(c)
    local out = {}
    local function put(key, v)
        v = number(v)
        if v and v >= 0 then out[key] = ns.round(v, 2) end
    end
    for i, key in ipairs({ "str", "agi", "sta", "int", "spi" }) do
        local base, effective = call(UnitStat, "player", i)
        put(key, effective or base)
    end
    local _, armor = call(UnitArmor, "player")
    put("armor", armor)
    -- Treffer: aus Talenten/Effekten und aus der Wertung der Ausruestung (CR 6 Nahkampf, 8 Zauber).
    local function hit(modifier, rating)
        local a = number(call(modifier))
        local b = number(call(GetCombatRatingBonus, rating))
        if a or b then return (a or 0) + (b or 0) end
    end
    put("hit", hit(GetHitModifier, 6))
    put("sphit", hit(GetSpellHitModifier, 8))
    if next(out) then c.base = out end
end

-- Punkte je Talentbaum; daraus folgt die Spielweise. Der Forever-Client fuehrt die drei Baeume als Knotengruppen
-- eines Trait-Baums (wie die Kopfzeilen im Talentfenster).
local function readTalents(c)
    local S, T = C_SpecializationInfo, C_Traits
    if not (S and S.GetActiveSpecGroup and S.GetCombatConfigIDForSpecGroup and T and T.GetConfigInfo
        and T.GetGroupDisplayInfoByTreeID and T.GetGroupCurrencyInfo) then return end
    local group = number(call(S.GetActiveSpecGroup))
    local config = group and number(call(S.GetCombatConfigIDForSpecGroup, group))
    local info = config and call(T.GetConfigInfo, config)
    local tree = type(info) == "table" and type(info.treeIDs) == "table" and number(info.treeIDs[1])
    local shown = tree and call(T.GetGroupDisplayInfoByTreeID, tree)
    if type(shown) ~= "table" or #shown ~= 3 then return end
    local trees, ids = {}, {}
    for i = 1, 3 do
        local d = shown[i]
        local id, order = type(d) == "table" and number(d.groupID), type(d) == "table" and number(d.orderIndex)
        if not (id and order) then return end
        trees[i], ids[i] = { id = id, order = order }, id
    end
    table.sort(trees, function(a, b) return a.order < b.order end)
    local currencies = call(T.GetGroupCurrencyInfo, config, ids)
    if type(currencies) ~= "table" then return end
    local spent = {}
    for _, g in ipairs(currencies) do
        local first = type(g) == "table" and type(g.currencyInfos) == "table" and g.currencyInfos[1]
        if type(first) == "table" and number(g.traitNodeGroupID) then spent[g.traitNodeGroupID] = number(first.spent) end
    end
    local out, total = {}, 0
    for i = 1, 3 do
        local v = spent[trees[i].id] or 0      -- Baeume ohne Punkte fehlen in der Antwort (Talentfenster zeigt dann 0)
        out[i], total = v, total + v
    end
    c.talents = total > 0 and out or nil
end

----------------------------------------------------------------------
-- Eintrag und Planung
----------------------------------------------------------------------

local function entry()
    local db = ns.db
    if not db then return nil end
    local name, realm
    if ns.session and ns.session.char ~= "" then
        name, realm = ns.session.char, ns.session.realm
    else
        name = text(call(UnitName, "player"), 60)
        realm = text(call(GetRealmName), 60)
    end
    if not name or not realm then return nil end
    local key = realm .. "-" .. name
    local c = db.characters[key]
    if type(c) ~= "table" then
        c = { name = name, realm = realm, last = ns.now() }
        db.characters[key] = c
    end
    return c
end

A.Entry = entry
A.Readers = {}   -- weitere Gruppen (Inventory.lua): Gruppe -> function(Charaktereintrag)

local function collect(group)
    local c = entry()
    if not c then return end
    local all = group == "all"
    if all or group == "basic" then readBasic(c) end
    if all or group == "guild" then readGuild(c) end
    if all or group == "money" then readMoney(c) end
    if all or group == "prof" then readProfessions(c) end
    if all or group == "gear" then
        readBasic(c) -- Gegenstandsstufe haengt an der Ausruestung
        local missing = readGear(c)
        readStats(c)
        readTalents(c)
        local dual = call(CanDualWield)
        if dual ~= nil then c.dualWield = dual and true or false end
        -- Daten kommen direkt nach dem Login manchmal erst spaeter: hoechstens zweimal nachfassen.
        if missing and gearRetries < 2 then
            gearRetries = gearRetries + 1
            A.Mark("gear", 10)
        end
    end
    for name, fn in pairs(A.Readers) do
        if all or group == name then pcall(fn, c) end
    end
    c.arsenalAt = ns.now()
end

local function run(group)
    scheduled[group] = nil
    if not A.pending[group] then return end
    if ns.inCombat() then return end -- bleibt vorgemerkt, PLAYER_REGEN_ENABLED holt es nach
    A.pending[group] = nil
    collect(group)
end

-- Merkt eine Gruppe vor und plant das Einlesen; mehrere Ereignisse ergeben einen Lauf.
function A.Mark(group, delay)
    A.pending[group] = true
    if scheduled[group] then return end
    if ns.inCombat() then return end
    if not (C_Timer and C_Timer.After) then return end
    scheduled[group] = true
    local ok = pcall(C_Timer.After, delay or DELAY[group] or 3, function() pcall(run, group) end)
    if not ok then scheduled[group] = nil end
end

function A.Flush()
    for group in pairs(A.pending) do A.Mark(group) end
end

----------------------------------------------------------------------
-- Ereignisse
----------------------------------------------------------------------

ns.On("PLAYER_ENTERING_WORLD", function(_, isInitial, isReload)
    if isInitial or isReload then
        gearRetries = 0
        A.Mark("all")
    end
end)
ns.On("SKILL_LINES_CHANGED", function() A.Mark("prof") end)
ns.On("PLAYER_EQUIPMENT_CHANGED", function() A.Mark("gear") end)
ns.On("CHARACTER_POINTS_CHANGED", function() A.Mark("gear") end)
ns.On("PLAYER_TALENT_UPDATE", function() A.Mark("gear") end)
ns.On("TRAIT_CONFIG_UPDATED", function() A.Mark("gear") end)
ns.On("PLAYER_AVG_ITEM_LEVEL_UPDATE", function() A.Mark("gear") end)
ns.On("PLAYER_GUILD_UPDATE", function() A.Mark("guild") end)
ns.On("PLAYER_LEVEL_UP", function() A.Mark("basic") end)
ns.On("PLAYER_MONEY", function() A.Mark("money") end)
ns.On("ZONE_CHANGED_NEW_AREA", function() A.Mark("basic", 8) end)
ns.On("PLAYER_REGEN_ENABLED", function() A.Flush() end)

-- Beim Abmelden noch einmal Geld und Ort sichern (kleine, billige Lesungen).
ns.On("PLAYER_LOGOUT", function()
    local c = entry()
    if not c then return end
    readMoney(c)
    local zone = text(call(GetRealZoneText), 80) or text(call(GetZoneText), 80)
    if zone then c.zone = zone end
end)
