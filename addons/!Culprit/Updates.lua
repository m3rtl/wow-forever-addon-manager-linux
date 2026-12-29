-- Versionswechsel zwischen zwei Anmeldungen bemerken.
local ADDON, ns = ...

local U = {}
ns.Updates = U

-- versions[name] = { v = Version, changed = Zeitpunkt oder nil, old = vorige Version, added = true,
--   ran = seit wann diese Version mit Aufzeichnung lief, oldRan = dasselbe fuer die vorige, wenn lueckenlos }
function U.Scan()
    local db = ns.db
    local first = not db.scanned
    local now = ns.now()
    local present = {}
    for _, name in ipairs(ns.Index().names) do
        local v = ns.version(name)
        present[name] = true
        local known = db.versions[name]
        if not known then
            -- Beim allerersten Lauf ist nichts "neu": wir wissen nur nicht, seit wann es da ist.
            db.versions[name] = { v = v, changed = (not first) and now or nil, added = (not first) or nil }
        elseif known.v ~= v then
            known.oldRan = known.ran and (db.missed or 0) < known.ran and known.ran or nil
            known.old, known.v, known.changed, known.added, known.ran = known.v, v, now, nil, nil
        end
    end
    if next(present) then
        for name in pairs(db.versions) do
            if not present[name] then db.versions[name] = nil end
        end
        db.scanned = now
    end
end

-- Nur fuer geladene Addons ist belegt, dass Fehler dieser Version aufgefallen waeren.
local function markRan()
    if not ns.db.settings.record then return end
    local now = ns.now()
    for name, v in pairs(ns.db.versions) do
        if not v.ran and ns.addOns("IsAddOnLoaded", name) then v.ran = now end
    end
end

-- Merkliste je Charakter pflegen. db.disabled ist die alte kontoweite Liste: der erste Charakter,
-- bei dem das Addon wirklich aus ist, uebernimmt den Eintrag.
local function syncDisabled()
    local mine, lower = ns.disabled(), ns.Index().lower
    for name, when in pairs(ns.db.disabled) do
        if lower[name:lower()] == nil then
            ns.db.disabled[name] = nil
        elseif not ns.isEnabled(name) then
            mine[name], ns.db.disabled[name] = when, nil
        end
    end
    -- Wieder eingeschaltete Addons (z. B. ueber die Addon-Liste des Spiels) austragen.
    for name in pairs(mine) do
        if lower[name:lower()] == nil or ns.isEnabled(name) then mine[name] = nil end
    end
end

-- Schon beim eigenen ADDON_LOADED vergleichen: Culprit laedt zuerst, und Fehler beim Laden der
-- anderen Addons muessen bereits zum neuen Stand gehoeren.
ns.OnDatabase = function()
    U.Scan()
    if ns.Errors then
        ns.Errors.Baseline()
        ns.Errors.Flush()
    end
end

ns.On("PLAYER_LOGIN", function()
    U.Scan()
    syncDisabled()
    markRan()
end)
ns.On("PLAYER_LOGOUT", markRan)
