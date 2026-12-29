-- ForeverPeril: liest die eigenen Werte und den Gegner und fragt das Modell.
-- Forever haelt Werte zeitweise geheim; geheime Werte werden nie verrechnet, sondern durch den letzten
-- ausserhalb des Kampfs gelesenen Stand oder durch "unbekannt" ersetzt.
local ADDON, ns = ...
local M, L = ns.Model, ns.L
local C = {}
ns.Core = C

local function safe(v)
    if v == nil then return nil end
    if issecretvalue and issecretvalue(v) then return nil end
    return v
end
C.safe = safe

local function statsSecret()
    return C_Secrets and C_Secrets.ShouldUnitStatsBeSecret and C_Secrets.ShouldUnitStatsBeSecret() and true or false
end

local function db()
    if type(ForeverPerilCharDB) ~= "table" then ForeverPerilCharDB = {} end
    return ForeverPerilCharDB
end
C.db = db

local function number(fn, ...)
    if not fn then return nil end
    local ok, v = pcall(fn, ...)
    if ok and type(safe(v)) == "number" then return v end
    return nil
end

local function values(fn, ...)
    if not fn then return {} end
    local r = { pcall(fn, ...) }
    if not r[1] then return {} end
    local out = {}
    for i = 2, 12 do
        if type(safe(r[i])) == "number" then out[i - 1] = r[i] end
    end
    return out
end

local function potionHeal(level)
    local potion, stone = 0, 0
    local count = C_Item and C_Item.GetItemCount or GetItemCount
    if not count then return 0, 0 end
    for id, p in pairs(ns.potions) do
        if p[2] <= level and (number(count, id) or 0) > 0 then
            -- Gesundheitssteine teilen sich die Abklingzeit nicht mit Traenken
            if id == 5509 or id == 5510 or id == 5511 or id == 5512 or id == 9421 or id >= 19004 and id <= 19013 then
                stone = math.max(stone, p[1])
            else
                potion = math.max(potion, p[1])
            end
        end
    end
    return potion, stone
end

-- Liest die Werte, soweit erlaubt, und merkt sie sich. -> Werte, true wenn sie frisch sind
function C.readStats()
    local d = db()
    local level = number(UnitLevel, "player")
    local class = safe(select(3, UnitClass("player")))
    local s = {}
    for k, v in pairs(d.stats or {}) do s[k] = v end
    if s.level ~= level then s.hp, s.armor = nil, nil end
    s.level, s.class = level or s.level, class or s.class
    local fresh = false
    if not statsSecret() and not (InCombatLockdown and InCombatLockdown()) then
        local hp = number(UnitHealthMax, "player")
        if hp and hp > 0 then
            fresh = true
            s.hp = hp
            s.armor = values(UnitArmor, "player")[2]
            local dmg = values(UnitDamage, "player")
            s.dmgMin, s.dmgMax = dmg[1], dmg[2]
            s.speed = values(UnitAttackSpeed, "player")[1]
            s.dodge, s.parry, s.block = number(GetDodgeChance), number(GetParryChance), number(GetBlockChance)
            local spell
            for school = 2, 7 do
                local v = number(GetSpellBonusDamage, school)
                if v and (not spell or v > spell) then spell = v end
            end
            s.spell = spell
        end
    end
    if s.level then s.potion, s.stone = potionHeal(s.level) end
    s.factor, s.fights = d.factor, d.fights
    if fresh then
        s.time = time()
        d.stats = s
        C.remember(s)
    end
    return s, fresh
end

-- Fuer die Ansicht im Addon-Manager: die eigenen Charaktere samt Werten, nur lokal in SavedVariables.
function C.remember(s)
    if type(ForeverPerilDB) ~= "table" then ForeverPerilDB = {} end
    ForeverPerilDB.format = 1
    ForeverPerilDB.chars = ForeverPerilDB.chars or {}
    local name, realm = safe((UnitName("player"))), safe(GetRealmName())
    if not name or not realm then return end
    local out = {}
    for k, v in pairs(s) do out[k] = v end
    out.name, out.realm = name, realm
    ForeverPerilDB.chars[name .. "-" .. realm] = out
end

function C.character()
    local s, fresh = C.readStats()
    if not s.level then return nil end
    return M.player(ns, s), s, fresh
end

-- -> { kind = "mob"|"unknown"|"skull"|"player"|"secret", mob, level, name } oder nil (kein Gegner)
function C.enemy(unit)
    if not safe(UnitExists(unit)) or safe(UnitIsDead(unit)) or not safe(UnitCanAttack("player", unit)) then
        return nil
    end
    local name = safe((UnitName(unit)))
    if safe(UnitIsPlayer(unit)) then return { kind = "player", name = name } end
    local level = safe(UnitLevel(unit))
    if level and level < 0 then return { kind = "skull", name = name } end
    local guid = safe(UnitGUID(unit))
    if not guid or not level then return { kind = "secret", name = name } end
    local kind, _, _, _, _, id = strsplit("-", guid)
    id = (kind == "Creature" or kind == "Vehicle") and tonumber(id)
    local row = id and ns.mobs[id]
    if not row then return { kind = "unknown", name = name, level = level } end
    local mob = M.mob(ns, row, level)
    local class = safe(UnitClassification(unit))
    -- Aus einem gewoehnlichen Gegner ist in Forever ein Elite geworden (oder umgekehrt): Tabelle passt nicht.
    local elite = class == "elite" or class == "rareelite" or class == "worldboss"
    local known = mob.rank == 1 or mob.rank == 2 or mob.rank == 3
    if class and elite ~= known then return { kind = "unknown", name = name, level = level } end
    return { kind = "mob", name = name, level = level, id = id, mob = mob, guid = guid }
end

function C.groupSize()
    local n = 1
    for i = 1, 4 do
        local u = "party" .. i
        if safe(UnitExists(u)) and safe(UnitIsVisible(u)) and not safe(UnitIsDead(u)) then n = n + 1 end
    end
    return n
end

-- Ziel plus alle Gegner mit Namensplakette, die den Charakter auf ihrer Bedrohungsliste haben.
function C.attackers(target)
    local mobs, seen = {}, {}
    if target then
        mobs[1], seen[target.guid] = target.mob, true
    end
    if C_NamePlate and C_NamePlate.GetNamePlates and safe(UnitAffectingCombat("player")) then
        for _, plate in ipairs(C_NamePlate.GetNamePlates() or {}) do
            local unit = safe(plate.namePlateUnitToken or plate.unitToken)
            if unit and safe(UnitThreatSituation("player", unit)) then
                local e = C.enemy(unit)
                if e and e.kind == "mob" and not seen[e.guid] then
                    mobs[#mobs + 1], seen[e.guid] = e.mob, true
                end
            end
        end
    end
    return mobs
end

-- -> Ergebnis fuer die Anzeige oder nil, wenn es nichts zu sagen gibt.
function C.evaluate(unit)
    local e = C.enemy(unit or "target")
    if not e then return nil end
    if e.kind ~= "mob" then
        return { kind = e.kind, name = e.name, level = e.kind == "skull" and 4 or nil }
    end
    local p, stats, fresh = C.character()
    if not p then return nil end
    local group = C.groupSize()
    local mobs = C.attackers(e)
    local res = M.assess(p, mobs, group)
    local out = { kind = "mob", name = e.name, level = res.level, result = res, count = #mobs, group = group,
        reasons = M.reasons(p, mobs, res, group), stats = stats, fresh = fresh }
    if #mobs == 1 then out.two = M.assess(p, { e.mob, e.mob }, group).level end
    return out
end

-- Gefahr einer Gegnerliste (Kennungen) fuer den Charakter bei Stufe level (nil = heutige Werte).
function C.questDanger(ids, level)
    local p, stats = C.character()
    if not p then return nil end
    if level and level ~= p.level then
        p = M.player(ns, { class = stats.class, level = level, factor = stats.factor,
            potion = stats.potion, stone = stats.stone })
    end
    local worst
    for i = 3, #ids do
        local row = ns.mobs[ids[i]]
        if row then
            local r = M.assess(p, { M.mob(ns, row) }, 1)
            if not worst or r.level > worst then worst = r.level end
        end
    end
    return worst
end

-- -> Liste { title, level (jetzt), safeFrom (Stufe oder nil) } fuer die Quests im Logbuch.
function C.quests()
    local out = {}
    if not (C_QuestLog and C_QuestLog.GetNumQuestLogEntries) then return out end
    local own = number(UnitLevel, "player")
    for i = 1, number(C_QuestLog.GetNumQuestLogEntries) or 0 do
        local info = C_QuestLog.GetInfo(i)
        local id = info and not info.isHeader and safe(info.questID)
        local row = id and ns.quests[id]
        local now = row and C.questDanger(row)
        if now then
            local safeFrom
            if now > 2 and own then
                for lv = own + 1, 60 do
                    if (C.questDanger(row, lv) or 4) <= 2 then
                        safeFrom = lv
                        break
                    end
                end
            end
            out[#out + 1] = { title = safe(info.title) or ("#" .. id), level = now, safeFrom = safeFrom }
        end
    end
    return out
end

-- Aus eigenen Kaempfen lernen: Lebenspunkte des besiegten Gegners durch die Kampfdauer ergeben den echten
-- Schaden je Sekunde. Nur allein gegen genau einen bekannten Gegner.
local fight
function C.fightStart()
    local e = C.enemy("target")
    local p = C.character()
    if e and e.kind == "mob" and p and C.groupSize() == 1 then
        fight = { start = GetTime(), guid = e.guid, hp = e.mob.hp, dps = p.dps / (db().factor or 1) }
    else
        fight = nil
    end
end

function C.targetChanged()
    if fight and safe(UnitExists("target")) and safe(UnitGUID("target")) ~= fight.guid then fight = nil end
end

function C.fightEnd()
    local f = fight
    fight = nil
    if not f or safe(UnitGUID("target")) ~= f.guid or not safe(UnitIsDead("target")) then return end
    local dur = GetTime() - f.start
    if dur < 3 or dur > 120 then return end
    local d = db()
    local ratio = math.max(0.4, math.min(2.5, f.hp / dur / f.dps))
    d.fights = (d.fights or 0) + 1
    -- die ersten Kaempfe zaehlen stark, danach gleitender Mittelwert ueber etwa zwanzig
    local w = 1 / math.min(d.fights + 2, 20)
    d.factor = (d.factor or 1) * (1 - w) + ratio * w
end
