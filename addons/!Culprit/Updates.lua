-- Versionswechsel zwischen zwei Anmeldungen bemerken.
local ADDON, ns = ...

local U = {}
ns.Updates = U

-- versions[name] = { v = Version, changed = Zeitpunkt oder nil, old = vorige Version, added = true }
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
            known.old, known.v, known.changed, known.added = known.v, v, now, nil
        end
    end
    if next(present) then
        for name in pairs(db.versions) do
            if not present[name] then db.versions[name] = nil end
        end
        db.scanned = now
    end
end

-- Wieder eingeschaltete Addons aus der Merkliste nehmen (z. B. ueber die Addon-Liste des Spiels).
local function syncDisabled()
    for name in pairs(ns.db.disabled) do
        if ns.Index().lower[name:lower()] == nil or ns.isEnabled(name) then ns.db.disabled[name] = nil end
    end
end

ns.On("PLAYER_LOGIN", function()
    U.Scan()
    syncDisabled()
    if ns.Errors then ns.Errors.Flush() end
end)
