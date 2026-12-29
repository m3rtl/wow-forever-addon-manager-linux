-- Zusatz zu wowmock.lua fuer ForeverPeril: Einheiten, geheime Werte, Charakterwerte. Erst nach wowmock laden.
local peril = {}
peril.units = {}          -- unit -> { id, level, name, class, hostile, dead, player, guid, threat }
peril.secretStats = false
-- Wie im Spiel: Rechnen, Ordnen, Verketten und Indizieren mit einem geheimen Wert ist ein Fehler. Vergleiche mit
-- nil oder anderen Typen lassen sich in Lua nicht abfangen; die prueft ein Test am Quelltext.
local function forbidden() error("geheimer Wert verwendet", 2) end
peril.secret = setmetatable({}, { __tostring = forbidden, __add = forbidden, __sub = forbidden, __mul = forbidden,
    __div = forbidden, __mod = forbidden, __pow = forbidden, __unm = forbidden, __lt = forbidden,
    __le = forbidden, __concat = forbidden, __len = forbidden, __index = forbidden, __newindex = forbidden,
    __call = forbidden })
-- type() eines geheimen Werts meldet im Spiel den echten Typ
local rawtype = type
function type(v) if rawequal(v, peril.secret) then return "number" end return rawtype(v) end
peril.stats = { hp = 1200, armor = 900, dmgMin = 40, dmgMax = 60, speed = 2.4, dodge = 6, parry = 5, block = 0,
    spell = 0 }
peril.items = {}          -- itemID -> Anzahl
peril.quests = {}         -- { questID, title }
peril.tooltipCall = nil

function strsplit(sep, s)
    local out = {}
    for part in (s .. sep):gmatch("(.-)%" .. sep) do out[#out + 1] = part end
    return unpack(out)
end
function issecretvalue(v) return rawequal(v, peril.secret) end
C_Secrets = { ShouldUnitStatsBeSecret = function() return peril.secretStats end }

local function u(unit) return peril.units[unit] end
local function stat(v) if peril.secretStats then return peril.secret end return v end
function UnitExists(unit) return unit == "player" or u(unit) ~= nil end
function UnitIsDead(unit) return u(unit) and u(unit).dead or false end
function UnitIsPlayer(unit) return unit == "player" or (u(unit) and u(unit).player) or false end
function UnitIsVisible(unit) return u(unit) ~= nil end
function UnitCanAttack(_, unit)
    if u(unit) and issecretvalue(u(unit).hostile) then return peril.secret end
    return u(unit) and u(unit).hostile ~= false or false
end
function UnitAffectingCombat() return mock.combat end
function UnitThreatSituation(who, unit)
    if who == "player" then return u(unit) and u(unit).threat end
    return u(who) and u(who).fights and u(who).fights[unit] and 1 or nil
end
function UnitClassification(unit) return u(unit) and u(unit).class or "normal" end
function UnitGUID(unit)
    if unit == "player" then return mock.player.guid end
    local e = u(unit)
    if not e then return nil end
    return e.guid or ("Creature-0-1-0-1-" .. tostring(e.id) .. "-" .. tostring(e.spawn or unit))
end
function UnitLevel(unit) if unit == "player" then return mock.player.level end return u(unit) and u(unit).level end
function UnitName(unit)
    if unit == "player" or unit == nil then return mock.player.name end
    return u(unit) and u(unit).name
end
function UnitClass() return mock.player.classLocal, mock.player.class, peril.classId or 1 end
function UnitHealthMax(unit) if unit ~= "player" then return peril.secret end return stat(peril.stats.hp) end
function UnitArmor() return stat(peril.stats.armor), stat(peril.stats.armor) end
function UnitDamage() return stat(peril.stats.dmgMin), stat(peril.stats.dmgMax) end
function UnitAttackSpeed() return stat(peril.stats.speed) end
function GetDodgeChance() return stat(peril.stats.dodge) end
function GetParryChance() return stat(peril.stats.parry) end
function GetBlockChance() return stat(peril.stats.block) end
function GetSpellBonusDamage() return stat(peril.stats.spell) end
C_Item = C_Item or {}
C_Item.GetItemCount = function(id) return peril.items[id] or 0 end
C_NamePlate = { GetNamePlates = function()
    local out = {}
    for unit in pairs(peril.units) do
        if unit:match("^nameplate") then out[#out + 1] = { namePlateUnitToken = unit } end
    end
    return out
end }
C_QuestLog = {
    GetNumQuestLogEntries = function() return #peril.quests end,
    GetInfo = function(i) return peril.quests[i] end,
}
Enum.TooltipDataType = { Unit = 2 }
TooltipDataProcessor = { AddTooltipPostCall = function(_, fn) peril.tooltipCall = fn end }

function peril.load(dir)
    local ns = {}
    for line in io.lines(dir .. "/ForeverPeril.toc") do
        if not line:match("^%s*#") and line:match("%.lua%s*$") then
            local fn = assert(loadfile(dir .. "/" .. (line:gsub("%s+$", ""))))
            fn("ForeverPeril", ns)
        end
    end
    mock.fire("ADDON_LOADED", "ForeverPeril")
    mock.fire("PLAYER_LOGIN")
    mock.fire("PLAYER_ENTERING_WORLD", true, false)
    return ns
end

return peril
