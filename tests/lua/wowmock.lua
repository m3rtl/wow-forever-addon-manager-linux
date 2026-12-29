-- Nachgebildete WoW-API, gerade genug, um WFACompanion ohne das Spiel laufen zu lassen.
-- Alles lebt in den Globalen der Lua-Laufzeit; jeder Test nimmt eine frische Laufzeit.
-- Erwartet das Global WFA_TEST_DIR (Ordner dieser Datei).
local mock = {}
mock.serialize = dofile(WFA_TEST_DIR .. "/serialize.lua")

local real_date = os.date
local real_time = os.time

----------------------------------------------------------------------
-- Zeit
----------------------------------------------------------------------
mock.now = 1797000000      -- Unix-Zeit
mock.uptime = 1000         -- GetTime
mock.ms = 50000            -- debugprofilestop
mock.timers = {}
local timerSeq = 0

function mock.elapse(ms)   -- nur die Uhr, ohne Zeitgeber (z. B. Ladezeit eines Addons)
    mock.ms = mock.ms + ms
end

local function runTimersUntil(target)
    while true do
        local best
        for _, t in ipairs(mock.timers) do
            if not t.cancelled and t.due <= target and (not best or t.due < best.due) then best = t end
        end
        if not best then break end
        local dt = best.due - mock.uptime
        if dt > 0 then
            mock.uptime = mock.uptime + dt
            mock.now = mock.now + dt
            mock.ms = mock.ms + dt * 1000
        end
        if best.every then best.due = best.due + best.every
            if best.left then
                best.left = best.left - 1
                if best.left <= 0 then best.cancelled = true end
            end
        else
            best.cancelled = true
        end
        best.fn(best.handle)
    end
    local dt = target - mock.uptime
    if dt > 0 then
        mock.uptime = target
        mock.now = mock.now + dt
        mock.ms = mock.ms + dt * 1000
    end
    local live = {}
    for _, t in ipairs(mock.timers) do if not t.cancelled then live[#live + 1] = t end end
    mock.timers = live
end

function mock.advance(seconds)
    runTimersUntil(mock.uptime + seconds)
end

local function addTimer(delay, fn, every, count)
    timerSeq = timerSeq + 1
    local t = { due = mock.uptime + delay, fn = fn, every = every, left = count }
    t.handle = { Cancel = function() t.cancelled = true end, IsCancelled = function() return t.cancelled end }
    mock.timers[#mock.timers + 1] = t
    return t.handle
end

C_Timer = {
    After = function(delay, fn) addTimer(delay, fn) end,
    NewTicker = function(interval, fn, count) return addTimer(interval, fn, interval, count) end,
}
function GetTime() return mock.uptime end
function debugprofilestop() return mock.ms end
function time(t)
    if t then return real_time(t) end
    return math.floor(mock.now)
end
function date(fmt, t) return real_date(fmt, t or math.floor(mock.now)) end
function GetServerTime() return math.floor(mock.now) end

----------------------------------------------------------------------
-- Frames und Ereignisse
----------------------------------------------------------------------
mock.frames = {}
local frameMethods = {}
local frameMT = {}
frameMT.__index = function(t, k)
    local m = frameMethods[k]
    if m then return m end
    -- Unbekannte Methoden (Grossbuchstabe vorn) sind harmlos; Felder bleiben nil wie im Spiel.
    if type(k) == "string" and k:match("^%u") then
        return function(self) return self end
    end
    return nil
end

local function newFrame(kind, name, parent, template)
    local f = setmetatable({ _kind = kind, _events = {}, _scripts = {}, _shown = false, _text = "", _checked = false,
        _template = template }, frameMT)
    mock.frames[#mock.frames + 1] = f
    if name then _G[name] = f end
    return f
end

function frameMethods.RegisterEvent(self, e) self._events[e] = true end
function frameMethods.UnregisterEvent(self, e) self._events[e] = nil end
function frameMethods.IsEventRegistered(self, e) return self._events[e] == true end
function frameMethods.SetScript(self, name, fn) self._scripts[name] = fn end
function frameMethods.GetScript(self, name) return self._scripts[name] end
function frameMethods.SetText(self, t) self._text = t end
function frameMethods.GetText(self) return self._text end
function frameMethods.SetChecked(self, v) self._checked = v and true or false end
function frameMethods.GetChecked(self) return self._checked end
function frameMethods.IsShown(self) return self._shown end
function frameMethods.Hide(self) self._shown = false end
function frameMethods.Show(self)
    local was = self._shown
    self._shown = true
    if self._scripts.OnShow and not was then self._scripts.OnShow(self) end
end
function frameMethods.SetShown(self, v) if v then self:Show() else self:Hide() end end
function frameMethods.CreateFontString(self) return newFrame("FontString") end
function frameMethods.CreateTexture(self) return newFrame("Texture") end
function frameMethods.GetWidth() return 100 end
function frameMethods.GetHeight() return 20 end
function frameMethods.Click(self) if self._scripts.OnClick then self._scripts.OnClick(self, "LeftButton") end end
function frameMethods.AddLine(self, text) self._lines = self._lines or {}; self._lines[#self._lines + 1] = text end
function frameMethods.SetOwner(self) self._lines = {}; self._shown = true end

function CreateFrame(kind, name, parent, template)
    return newFrame(kind, name, parent, template)
end

function mock.fire(event, ...)
    for _, f in ipairs(mock.frames) do
        if f._events[event] and f._scripts.OnEvent then
            f._scripts.OnEvent(f, event, ...)
        end
    end
end

GameTooltip = newFrame("GameTooltip", nil)
UIParent = newFrame("Frame", nil)
UIParent._shown = true

----------------------------------------------------------------------
-- Ausgabe, Kommandos, Fehlerbehandlung
----------------------------------------------------------------------
mock.printed = {}
function print(...)
    local parts = {}
    for i = 1, select("#", ...) do parts[i] = tostring((select(i, ...))) end
    mock.printed[#mock.printed + 1] = table.concat(parts, " ")
end
function mock.printedText() return table.concat(mock.printed, "\n") end

SlashCmdList = {}
function mock.slash(msg) return SlashCmdList["WFACOMPANION"](msg) end

mock.handlerCalls = {}
mock.errorHandler = function(msg) mock.handlerCalls[#mock.handlerCalls + 1] = msg end
mock.originalHandler = mock.errorHandler
mock.handlerSets = 0
function seterrorhandler(fn) mock.errorHandler = fn; mock.handlerSets = mock.handlerSets + 1 end
function geterrorhandler() return mock.errorHandler end
function mock.raise(msg, ...) return geterrorhandler()(msg, ...) end
function debugstack() return "stack: Interface\\AddOns\\Fake\\Fake.lua:12" end

----------------------------------------------------------------------
-- Spieler, Client
----------------------------------------------------------------------
mock.player = { name = "Testa", realm = "Testrealm", class = "MAGE", classLocal = "Magier", level = 60, guid = "Player-1-0001" }
mock.spec = { index = 1, name = "Frost", role = "DAMAGER" }
mock.locale = "enUS"
mock.fps = 60
mock.home, mock.world = 40, 55
mock.combat = false

function GetLocale() return mock.locale end
function GetBuildInfo() return "1.60.1", "71542", "Dec 1 2026", 16001 end
function GetFramerate() return mock.fps end
function GetNetStats() return 0, 0, mock.home, mock.world end
function InCombatLockdown() return mock.combat end
function UnitName() return mock.player.name, mock.player.surname end
function GetRealmName() return mock.player.realm end
function UnitClass() return mock.player.classLocal, mock.player.class, 8 end
function UnitLevel() return mock.player.level end
function UnitGUID() return mock.player.guid end

----------------------------------------------------------------------
-- Arsenal: Rasse, Gilde, Berufe, Ausruestung (Namen und Rueckgaben wie im Forever-Quelltext)
----------------------------------------------------------------------
mock.char = {
    race = "Mensch", raceFile = "Human", faction = "Alliance",
    guild = "Die Testgilde", guildRank = "Mitglied", money = 1234567, zone = "Sturmwind",
    achievementPoints = 215, avgIlvl = 41.5, equippedIlvl = 38.25,
    -- Reihenfolge wie GetProfessions: prof1, prof2, faid, fish, cook (nil = nicht gelernt)
    professions = { 1, 2, nil, 4, 5 },
    profInfo = {
        [1] = { "Kräuterkunde", 136065, 150, 225, 0, 0, 182 },
        [2] = { "Alchemie", 136240, 75, 150, 0, 0, 171 },
        [4] = { "Angeln", 136245, 60, 75, 0, 0, 356 },
        [5] = { "Kochen", 133971, 40, 75, 0, 0, 185 },
    },
    gear = {
        [1] = { id = 1001, name = "Helm der Probe", ilvl = 40, quality = 3 },
        [5] = { id = 1002, name = "Brustplatte der Probe", ilvl = 42, quality = 4 },
        [16] = { id = 1003, name = "Stab der Probe", ilvl = 35, quality = 2 },
    },
}
mock.sepConst = "-"
Constants = { CharacterNameSeparatorConsts = { CHARACTERNAME_SURNAME_SEPARATOR = "-", CHARACTERNAME_REALMNAME_SEPARATOR = "-" } }
function RegionalUniqueNamesEnabled() return false end
INVSLOT_FIRST_EQUIPPED = 1
INVSLOT_LAST_EQUIPPED = 19
function UnitRace() return mock.char.race, mock.char.raceFile, 1 end
function UnitFactionGroup() return mock.char.faction, mock.char.faction end
function GetGuildInfo()
    if not mock.char.guild or mock.char.guildLoading then return nil end
    return mock.char.guild, mock.char.guildRank, 3
end
mock.char.inGuild = true
function IsInGuild() return mock.char.inGuild end
mock.char.skillLineInfo = {}
C_TradeSkillUI = { GetProfessionInfoBySkillLineID = function(id) return mock.char.skillLineInfo[id] end }
function GetMoney() return mock.char.money end
function GetRealZoneText() return mock.char.zone end
function GetZoneText() return mock.char.zone end
function GetTotalAchievementPoints() return mock.char.achievementPoints end
function GetAverageItemLevel() return mock.char.avgIlvl, mock.char.equippedIlvl, 0 end
function GetProfessions()
    local p = mock.char.professions
    return p[1], p[2], p[3], p[4], p[5], p[6], p[7]
end
function GetProfessionInfo(i)
    local r = mock.char.profInfo[i]
    if not r then return nil end
    return r[1], r[2], r[3], r[4], r[5], r[6], r[7], 0, 0, 0, r[1]
end
function GetInventoryItemLink(unit, slot)
    local g = mock.char.gear[slot]
    if not g then return nil end
    return string.format("|cffa335ee|Hitem:%d::::::::60:::::|h[%s]|h|r", g.id, g.name)
end
local function gearById(link)
    local id = type(link) == "string" and tonumber(link:match("item:(%d+)"))
    for _, g in pairs(mock.char.gear) do if g.id == id then return g end end
end
mock.itemCached = true
C_Item = {
    GetDetailedItemLevelInfo = function(link)
        local g = gearById(link)
        if g and mock.itemCached then return g.ilvl, false, g.ilvl end
    end,
    GetItemQualityByID = function(link)
        local g = gearById(link)
        if g then return g.quality end
        local id = type(link) == "string" and tonumber(link:match("item:(%d+)"))
        return id and mock.itemQuality[id] or nil
    end,
}

-- Taschen und Bank wie im Forever-Client (C_Container, C_Bank; Faecher sind Taschennummern)
mock.bags = { [0] = { size = 16, items = {
    [1] = { id = 6948, name = "Ruhestein", count = 1, quality = 1, icon = 134414 },
    [3] = { id = 2589, name = "Leinenstoff", count = 20, quality = 1, icon = 132889 },
    [4] = { id = 2589, name = "Leinenstoff", count = 7, quality = 1, icon = 132889 } } } }
mock.bankTabs = { [0] = {}, [2] = {} }   -- Enum.BankType -> gekaufte Fachnummern
mock.bankMoney = 0
mock.bankLoaded = false                  -- Bankfaecher sind nur am Bankfenster lesbar
C_Container = {
    GetContainerNumSlots = function(b)
        if b >= 6 and not mock.bankLoaded then return 0 end
        return mock.bags[b] and mock.bags[b].size or 0
    end,
    GetContainerItemInfo = function(b, s)
        local it = mock.bags[b] and mock.bags[b].items[s]
        if not it then return nil end
        return { itemID = it.id, itemName = it.name, stackCount = it.count, quality = it.quality, iconFileID = it.icon,
            isBound = it.bound, hyperlink = it.link or string.format("|cffffffff|Hitem:%d::::::::60:::::|h[%s]|h|r", it.id, it.name) }
    end,
}
C_Bank = {
    CanViewBank = function() return true end,
    FetchPurchasedBankTabIDs = function(t) return mock.bankTabs[t] end,
    FetchDepositedMoney = function() return mock.bankMoney end,
}
function mock.openBank() mock.bankLoaded = true; mock.fire("BANKFRAME_OPENED") end
function mock.closeBank() mock.bankLoaded = false; mock.fire("BANKFRAME_CLOSED") end

-- Spielzeit, Erfolge, Bildschirmfoto
mock.playedRequests = 0
function RequestTimePlayed() mock.playedRequests = mock.playedRequests + 1 end
mock.achievements = { [6] = "Stufe 10", [7] = "Stufe 20", [8] = "Stufe 30" }
function GetAchievementInfo(id) return id, mock.achievements[id] or ("Erfolg " .. tostring(id)), 10 end
mock.shots = 0
mock.shotFails = false   -- Screenshot() meldet SCREENSHOT_FAILED
mock.shotSilent = false  -- Screenshot() meldet gar nichts (Zeitlimit)
mock.uiShownAtShot = {}
function Screenshot()
    mock.shots = mock.shots + 1
    mock.uiShownAtShot[#mock.uiShownAtShot + 1] = UIParent:IsShown()
    if mock.shotSilent then return end
    C_Timer.After(0.2, function() mock.fire(mock.shotFails and "SCREENSHOT_FAILED" or "SCREENSHOT_SUCCEEDED") end)
end
LOOT_ITEM_SELF = "You receive loot: %s."
LOOT_ITEM_SELF_MULTIPLE = "You receive loot: %sx%d."
LOOT_ITEM_PUSHED_SELF = "You receive item: %s."
LOOT_ITEM_CREATED_SELF = "You create: %s."
function mock.lootMsg(link, n) return n and LOOT_ITEM_SELF_MULTIPLE:format(link, n) or LOOT_ITEM_SELF:format(link) end
mock.itemQuality = {}   -- Gegenstandskennung -> Qualitaet (fuer Beute)
function mock.link(id, name, hex)
    return string.format("|cff%s|Hitem:%d::::::::60:::::|h[%s]|h|r", hex or "a335ee", id, name)
end

C_SpecializationInfo = {
    GetSpecialization = function() return mock.spec and mock.spec.index or nil end,
    GetSpecializationInfo = function(i)
        if not mock.spec then return nil end
        return 262, mock.spec.name, "desc", 1, mock.spec.role, mock.player.class
    end,
}

-- Talente wie im Forever-Client: ein Trait-Baum mit drei Gruppen. mock.talents = Punkte je Gruppe (nil = nicht geladen)
mock.talents = nil
C_SpecializationInfo.GetActiveSpecGroup = function() return 1 end
C_SpecializationInfo.GetCombatConfigIDForSpecGroup = function() return mock.talents and 7 or nil end
C_Traits = {
    GetConfigInfo = function() return { treeIDs = { 90 } } end,
    GetGroupDisplayInfoByTreeID = function()
        return { { groupID = 33, orderIndex = 3 }, { groupID = 31, orderIndex = 1 }, { groupID = 32, orderIndex = 2 } }
    end,
    GetGroupCurrencyInfo = function()
        local out = {}
        for i = 1, 3 do out[i] = { traitNodeGroupID = 30 + i, currencyInfos = { { spent = mock.talents[i] } } } end
        return out
    end,
}

Enum = {
    AddOnProfilerMetric = {
        SessionAverageTime = 0, RecentAverageTime = 1, EncounterAverageTime = 2, LastTime = 3, PeakTime = 4,
        CountTimeOver1Ms = 5, CountTimeOver5Ms = 6, CountTimeOver10Ms = 7, CountTimeOver50Ms = 8,
        CountTimeOver100Ms = 9, CountTimeOver500Ms = 10, CountTimeOver1000Ms = 11,
    },
    BagIndex = { Keyring = -1, Backpack = 0, ReagentBag = 5, CharacterBankTab_1 = 6, AccountBankTab_1 = 15 },
    BankType = { Character = 0, Guild = 1, Account = 2 },
    AddOnEnableState = { None = 0, Some = 1, All = 2 },
}

----------------------------------------------------------------------
-- Addons, Profiler, Speicher
----------------------------------------------------------------------
-- Eintraege: name, title, loaded, enabled (0/1/2), exists
mock.addons = {
    { name = "Blizzard_Foo", title = "Blizzard Foo", loaded = true, enabled = 2 },
    { name = "WFACompanion", title = "WFA Companion", loaded = true, enabled = 2 },
    { name = "Details", title = "Details!", loaded = true, enabled = 2 },
    { name = "DBM-Core", title = "Deadly Boss Mods", loaded = true, enabled = 2 },
    { name = "Idle", title = "Idle Addon", loaded = false, enabled = 2 },
}
mock.versionCheck = true

local function findAddon(ref)
    if type(ref) == "number" then return mock.addons[ref] end
    for _, a in ipairs(mock.addons) do if a.name == ref then return a end end
end

C_AddOns = {
    GetNumAddOns = function() return #mock.addons end,
    GetAddOnInfo = function(ref)
        local a = findAddon(ref)
        if not a then return nil end
        return a.name, a.title or a.name, "", a.enabled and a.enabled > 0, nil, "INSECURE"
    end,
    IsAddOnLoaded = function(ref)
        local a = findAddon(ref)
        local v = a and a.loaded or false
        return v, v
    end,
    DoesAddOnExist = function(ref) return findAddon(ref) ~= nil end,
    GetAddOnEnableState = function(ref, who)
        local a = findAddon(ref)
        return a and a.enabled or 0
    end,
    IsAddonVersionCheckEnabled = function() return mock.versionCheck end,
    SetAddonVersionCheck = function(v) mock.versionCheck = v and true or false end,
}

mock.cpu = {}
C_AddOnProfiler = {
    IsEnabled = function() return true end,
    GetAddOnMetric = function(name, metric)
        local c = mock.cpu[name]
        return c and c[metric] or 0
    end,
}

mock.mem = {}
mock.memUpdates = 0
function UpdateAddOnMemoryUsage() mock.memUpdates = mock.memUpdates + 1 end
function GetAddOnMemoryUsage(ref)
    local a = findAddon(ref)
    return a and mock.mem[a.name] or 0
end

----------------------------------------------------------------------
-- Einstellungen (Blizzard)
----------------------------------------------------------------------
mock.settings = { categories = {}, registered = {}, opened = {} }
Settings = {
    RegisterCanvasLayoutCategory = function(frame, name)
        local cat = { frame = frame, name = name, id = 100 + #mock.settings.categories, GetID = function(self) return self.id end }
        mock.settings.categories[#mock.settings.categories + 1] = cat
        return cat
    end,
    RegisterAddOnCategory = function(cat) mock.settings.registered[#mock.settings.registered + 1] = cat end,
    OpenToCategory = function(id) mock.settings.opened[#mock.settings.opened + 1] = id end,
}

----------------------------------------------------------------------
-- Addon laden und Spielablauf
----------------------------------------------------------------------
-- Laedt die Dateien in TOC-Reihenfolge. opts.data: Text fuer Data.lua (nil = Datei aus dem Ordner);
-- opts.noData: Data.lua weglassen.
function mock.loadAddon(dir, opts)
    opts = opts or {}
    local ns = {}
    mock.ns = ns
    local files = {}
    for line in io.lines(dir .. "/WFACompanion.toc") do
        if not line:match("^%s*#") and line:match("%.lua%s*$") then files[#files + 1] = (line:gsub("%s+$", "")) end
    end
    mock.files = files
    for _, f in ipairs(files) do
        local fn, err
        if f == "Data.lua" and opts.noData then
            fn = nil
        elseif f == "Data.lua" and opts.data then
            fn, err = loadstring(opts.data, "=Data.lua")
        else
            fn, err = loadfile(dir .. "/" .. f)
        end
        if fn then
            fn("WFACompanion", ns)
        elseif f ~= "Data.lua" or not opts.noData then
            -- Wie der Client: eine nicht ladbare Datei wird uebersprungen.
            mock.loadErrors = mock.loadErrors or {}
            mock.loadErrors[#mock.loadErrors + 1] = f .. ": " .. tostring(err)
        end
    end
    return ns
end

-- Anmeldung: eigenes ADDON_LOADED, dann die uebrigen Addons (je mit etwas Ladezeit).
function mock.login(opts)
    opts = opts or {}
    mock.fire("ADDON_LOADED", "WFACompanion")
    for _, name in ipairs(opts.others or { "Details", "DBM-Core" }) do
        mock.elapse((opts.loadMs and opts.loadMs[name]) or 100)
        mock.fire("ADDON_LOADED", name)
    end
    mock.fire("PLAYER_LOGIN")
    mock.fire("LOADING_SCREEN_ENABLED")
    mock.elapse(opts.loadingMs or 800)
    mock.fire("PLAYER_ENTERING_WORLD", not opts.reload, opts.reload and true or false)
    mock.fire("LOADING_SCREEN_DISABLED")
end

function mock.logout(reload)
    mock.fire("PLAYER_LOGOUT")
    mock.fire("ADDONS_UNLOADING", not reload)
end

-- Text der SavedVariables-Dateien, wie der Client sie schreiben wuerde.
function mock.persist()
    local out = {}
    if WFACompanionDB ~= nil then out[#out + 1] = mock.serialize("WFACompanionDB", WFACompanionDB) end
    return table.concat(out)
end
function mock.persistChar()
    if WFACompanionCharDB ~= nil then return mock.serialize("WFACompanionCharDB", WFACompanionCharDB) end
    return ""
end

return mock
