-- ForeverPeril: Kampfmodell. Reines Lua ohne WoW-API, damit es sich ohne das Spiel pruefen laesst.
-- Das Ergebnis ist eine Schaetzung in vier Stufen, keine Wahrscheinlichkeit: es ist nicht an echten Kaempfen geeicht.
-- wfa_peril.py im Addon-Manager rechnet genauso; aendert sich hier etwas, muss es dort mitgehen.
local _, ns = ...
local M = {}
ns.Model = M

local floor, min, max, log = math.floor, math.min, math.max, math.log

M.STUN, M.FEAR, M.SLEEP, M.SNARE, M.SILENCE, M.HEAL = 1, 2, 4, 8, 16, 32
M.SUMMON, M.FLEE, M.ENRAGE, M.CASTER, M.DOT, M.CHARM = 64, 128, 256, 512, 1024, 2048
M.UNKNOWN = 4096                 -- Boss mit Skriptfaehigkeiten, die in den Daten fehlen
-- ab so vielen aufgezeichneten Toden ist ein Gegner nie "gering"; dieselbe Zahl, ab der die Tode genannt werden
M.MANY_DEATHS = 150

-- Klassennummern wie im Spiel; dps = Anteil am Schaden eines Durchschnitts, taken = wie viel Schaden trotz
-- Begleiter, Kontrolle und Ausweichmoeglichkeiten ankommt, heal = zusaetzliche Lebenspunkte durch eigene Heilung,
-- armor = Ruestung je Stufe
M.CLASS = {
    [1]  = { dps = 0.95, taken = 1.00, heal = 0.00, armor = 55, weapon = 1.7 },
    [2]  = { dps = 0.80, taken = 0.90, heal = 0.50, armor = 55, weapon = 1.7 },
    [3]  = { dps = 1.15, taken = 0.60, heal = 0.10, armor = 30, weapon = 1.8 },
    [4]  = { dps = 1.15, taken = 0.90, heal = 0.15, armor = 28, weapon = 1.7 },
    [5]  = { dps = 0.80, taken = 0.90, heal = 0.60, armor = 14 },
    [7]  = { dps = 0.95, taken = 0.95, heal = 0.35, armor = 35, weapon = 1.7 },
    [8]  = { dps = 1.20, taken = 0.80, heal = 0.10, armor = 13 },
    [9]  = { dps = 1.10, taken = 0.70, heal = 0.20, armor = 13 },
    [11] = { dps = 0.85, taken = 0.90, heal = 0.45, armor = 28 },
}
local DEFAULT_CLASS = M.CLASS[1]
local KILL_SECONDS = 13          -- so lange braucht ein durchschnittlicher Charakter fuer einen normalen Gegner
M.LIMITS = { 0.35, 0.65, 0.95 }  -- Grenzen zwischen gering, mittel, hoch, toedlich

local function clamp(v, lo, hi) return max(lo, min(hi, v)) end

local function at(list, level)
    return list and list[clamp(floor(level), 1, #list)]
end

function M.refHp(data, level) return at(data.refHp, level) or 100 end

-- Charakterwerte: was fehlt, wird durch den Durchschnitt fuer Klasse und Stufe ersetzt.
-- stats: class, level, hp, armor, dmgMin, dmgMax, speed, spell, dodge, parry, block, potion, stone
function M.player(data, stats)
    local cls = M.CLASS[stats.class] or DEFAULT_CLASS
    local level = clamp(stats.level or 1, 1, 60)
    local base = at(data.classHp and data.classHp[stats.class or 1], level) or (60 + level * 30)
    local hp = stats.hp or base * (1 + 0.25 * level / 60)
    local dps = M.refHp(data, level) / KILL_SECONDS * cls.dps
    if cls.weapon and stats.dmgMin and stats.dmgMax and stats.speed and stats.speed > 0 then
        -- halb Erfahrungswert, halb eigene Waffe: Faehigkeiten und Ruestung des Gegners kennt das Modell nicht
        local white = (stats.dmgMin + stats.dmgMax) / 2 / stats.speed
        dps = 0.5 * dps + 0.5 * clamp(white * cls.weapon, 0.4 * dps, 2.5 * dps)
    elseif not cls.weapon and stats.spell then
        dps = dps + stats.spell * 0.2
    end
    return {
        level = level, class = stats.class, hp = hp,
        dps = dps,
        armor = stats.armor or cls.armor * level,
        avoid = clamp(((stats.dodge or 5) + (stats.parry or 0) + (stats.block or 0) * 0.3) / 100, 0, 0.5),
        potion = stats.potion or 0, stone = stats.stone or 0,
        taken = cls.taken, heal = cls.heal, caster = not cls.weapon,
    }
end

-- Gegner aus der Tabellenzeile; level = im Spiel gelesene Stufe (nil = hoechste der Tabelle).
function M.mob(data, row, level)
    local lo, hi = row[1], row[2]
    level = level or hi
    local t = hi > lo and clamp((level - lo) / (hi - lo), 0, 1) or 1
    local hp = row[3] + (row[4] - row[3]) * t
    local hit = row[5] + (row[6] - row[5]) * t
    local scale = 1
    if level < lo or level > hi then
        -- Forever hat die Stufe geaendert: mit der Vergleichskurve mitziehen
        scale = M.refHp(data, level) / M.refHp(data, level < lo and lo or hi)
    end
    return {
        level = level, hp = hp * scale, hit = hit * scale, speed = max(0.5, row[7] / 10), armor = row[8],
        rank = row[9], type = row[10], spellDps = row[11] * scale, burst = row[12] * scale,
        flags = row[13], deaths = row[14], victims = row[15] or 0, adjusted = scale ~= 1,
    }
end

local function has(flags, bit)
    return floor(flags / bit) % 2 == 1
end
M.has = has

-- Schaden je Sekunde eines Gegners auf den Charakter und Sekunden, bis der Charakter ihn besiegt hat.
local function duel(p, e)
    local d = e.level - p.level
    local land
    if p.caster then
        land = d <= 2 and 0.96 - 0.01 * max(0, d) or 0.94 - 0.11 * (d - 2)
    else
        land = d <= 2 and 0.95 - 0.01 * max(0, d) or 0.93 - 0.06 * (d - 2)
    end
    land = clamp(land, 0.1, 0.99)
    local dr = 0
    if not p.caster then dr = min(0.75, e.armor / (e.armor + 400 + 85 * p.level)) * 0.6 end
    local ttk = e.hp / (p.dps * land * (1 - dr))
    local own = min(0.75, p.armor / (p.armor + 400 + 85 * e.level))
    local power = 1 + 0.04 * clamp(d, 0, 10)
    local melee = e.hit / e.speed * (1 - own) * (1 - p.avoid) * power
    local spell = e.spellDps * power
    local f = e.flags
    if has(f, M.STUN) or has(f, M.FEAR) or has(f, M.SLEEP) or has(f, M.CHARM) then ttk = ttk * 1.15 end
    if has(f, M.SILENCE) and p.caster then ttk = ttk * 1.15 end
    if has(f, M.HEAL) then ttk = ttk * 1.25 end
    local dps = melee + spell
    if has(f, M.ENRAGE) then dps = dps * 1.15 end
    if has(f, M.SUMMON) then dps = dps * 1.2 end
    if has(f, M.FLEE) then dps = dps * 1.1 end
    return dps, ttk
end

function M.levelOf(score)
    local l = M.LIMITS
    if score < l[1] then return 1 elseif score < l[2] then return 2 elseif score < l[3] then return 3 end
    return 4
end

-- Zuschlag aus echten Todeszahlen. Er verblasst, sobald der Charakter ueber den Stufen liegt, auf denen an dem
-- Gegner gestorben wurde; sonst gaelte jeder haeufige Anfaengergegner fuer immer als gefaehrlich.
-- LEVEL_WEIGHT verschiebt die angezeigte Stufe nur wenig, RANK_WEIGHT ordnet Gefahrenlisten.
M.LEVEL_WEIGHT, M.RANK_WEIGHT = 0.09, 0.4
function M.history(deaths, victims, level)
    if not deaths or deaths <= 0 then return 0 end
    local weight = clamp(1 - (level - (victims or 0) - 1) / 4, 0, 1)
    return weight * log(1 + deaths / 25)
end

local function elite(rank) return rank == 1 or rank == 2 or rank == 3 end

-- Untergrenzen der Stufe fuer einen Gegner. -> allein, und was auch in der Gruppe gilt
function M.floors(p, e)
    local d = e.level - p.level
    local solo, hard = 1, 1
    if has(e.flags, M.UNKNOWN) then hard = 3 end
    if e.deaths >= M.MANY_DEATHS and M.history(e.deaths, e.victims, p.level) > 0 then hard = max(hard, 2) end
    if d >= 5 then solo = 3 elseif d >= 3 then solo = 2 end
    if elite(e.rank) and d >= 0 then solo = 3 end
    return max(solo, hard), hard
end

local function fightOut(p, enemies, group)
    local list, total, burst, hist, deaths = {}, 0, 0, 0, 0
    for i, e in ipairs(enemies) do
        local dps, ttk = duel(p, e)
        ttk = ttk / (1 + 0.8 * (group - 1))
        list[i] = { dps = dps, ttk = ttk }
        burst = max(burst, e.burst)
        local h = M.history(e.deaths, e.victims, p.level)
        hist = max(hist, h)
        if h > 0 then deaths = max(deaths, e.deaths) end
    end
    -- zuerst den Gegner besiegen, der am schnellsten weg ist und am meisten Schaden macht
    table.sort(list, function(a, b) return a.dps / a.ttk > b.dps / b.ttk end)
    local elapsed = 0
    for _, x in ipairs(list) do
        elapsed = elapsed + x.ttk
        total = total + x.dps * elapsed
    end
    -- in der Gruppe trifft nur ein Teil den eigenen Charakter
    total = total * p.taken / (1 + 0.7 * (group - 1))
    local potions = p.potion + p.stone
    if elapsed > 120 then potions = potions + p.potion end
    local ehp = p.hp * (1 + p.heal) + potions
    local ratio = total / ehp
    ratio = max(ratio, burst / ehp * 0.8)
    local score = ratio + M.LEVEL_WEIGHT * hist
    return { ratio = ratio, score = score, rank = ratio + M.RANK_WEIGHT * hist, level = M.levelOf(score), seconds = elapsed, damage = total,
        health = ehp, deaths = deaths, potions = potions }
end

-- enemies: Liste aus M.mob; group: Spieler, die mit denselben Gegnern kaempfen (1 = allein).
-- Grundlage der Stufe ist immer die Rechnung allein; eine Gruppe senkt sie hoechstens um eine.
function M.assess(p, enemies, group)
    group = max(1, group or 1)
    local floorSolo, floorHard = 1, 1
    for _, e in ipairs(enemies) do
        local s, h = M.floors(p, e)
        floorSolo, floorHard = max(floorSolo, s), max(floorHard, h)
    end
    local res = fightOut(p, enemies, 1)
    local solo = max(res.level, floorSolo)
    res.level, res.lowered = solo, false
    if group > 1 then
        res = fightOut(p, enemies, group)
        res.level = max(floorHard, solo - 1, min(solo, res.level))
        res.lowered = res.level < solo
    end
    return res
end

-- Begruendung als Liste von {Schluessel, Zahl}; die Texte stehen in Locale.lua.
function M.reasons(p, enemies, res, group)
    local out, seen = {}, {}
    local function add(key, n)
        if not seen[key] then
            seen[key] = true
            out[#out + 1] = { key, n }
        end
    end
    for _, e in ipairs(enemies) do      -- zuerst, damit der Hinweis nie abgeschnitten wird
        if has(e.flags, M.UNKNOWN) then add("unknownskills") end
    end
    if #enemies > 1 then add("many", #enemies) end
    local elite, diff, flags, burst = false, -99, 0, 0
    for _, e in ipairs(enemies) do
        if e.rank == 1 or e.rank == 2 or e.rank == 3 then elite = true end
        diff = max(diff, e.level - p.level)
        burst = max(burst, e.burst)
        local f = e.flags
        for i = 0, 11 do
            local bit = 2 ^ i
            if has(f, bit) and not has(flags, bit) then flags = flags + bit end
        end
    end
    if elite then add("elite") end
    if diff >= 3 then add("higher", diff) end
    if res.deaths >= M.MANY_DEATHS then add("deadly", res.deaths) end
    if burst > p.hp * 0.25 then add("burst", floor(burst + 0.5)) end
    if has(flags, M.STUN) then add("stun") end
    if has(flags, M.FEAR) then add("fear") end
    if has(flags, M.SLEEP) or has(flags, M.CHARM) then add("sleep") end
    if has(flags, M.SUMMON) then add("summon") end
    if has(flags, M.FLEE) then add("flee") end
    if has(flags, M.HEAL) then add("heal") end
    if has(flags, M.ENRAGE) then add("enrage") end
    if has(flags, M.CASTER) then add("caster") end
    if res.potions == 0 and res.level >= 2 then add("nopotion") end
    if res.lowered then add("group", group) end
    return out
end
