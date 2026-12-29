-- Schuldzuordnung: aus Fehlermeldung und Aufrufstapel das verantwortliche Addon bestimmen.
-- Reine Funktionen ohne Spiel-API, damit sie auch ausserhalb des Spiels pruefbar sind.
local ADDON, ns = ...
local tinsert = table.insert

local B = {}
ns.Blame = B

-- Sicherheit der Aussage
B.CERTAIN, B.LIKELY, B.UNCLEAR = "certain", "likely", "unclear"

local RECENT = 7 * 86400

-- Fehlerfaenger stehen nur deshalb im Stapel, weil sie den Fehler weiterreichen.
local CATCHER_FILES = {
    ["!buggrabber"] = true, ["buggrabber"] = true, ["bugsack"] = true,
    ["swatter"] = true, ["!swatter"] = true,
}
local CATCHER_PATHS = { ["wfacompanion/errors.lua"] = true }

local LIB_DIRS = { libs = true, lib = true, libraries = true, externals = true, embeds = true, external = true }

local function isLibName(s)
    local l = s:lower()
    return l:find("^lib") ~= nil or l:find("^ace%a*%-%d") ~= nil or l:find("^callbackhandler") ~= nil
        or l == "libstub" or l == "chatthrottlelib" or l == "ace3" or l:find("^herebedragons") ~= nil
end

-- Eigene Dateien heissen oft Lib..., z. B. Anpassungen fuer eine Bibliothek: als Datei zaehlen nur die ueblichen.
local function isLibFile(s)
    local l = s:lower()
    return l:find("^ace%a*%-%d") ~= nil or l:find("^callbackhandler%-") ~= nil or l == "libstub"
        or l == "chatthrottlelib" or l:find("^lib[%w_]*%-%d") ~= nil
end

local function isBlizzard(folder)
    local l = folder:lower()
    return l:find("^blizzard_") ~= nil or l == "sharedxml" or l == "framexml" or l == "framexmlbase"
        or l == "framexmlutil" or l == "interface" or l == "glue" or l == "gluexml"
end

local function split(path)
    local out = {}
    for part in path:gmatch("[^/]+") do tinsert(out, part) end
    return out
end

-- Ordnername zu einem (vielleicht abgeschnittenen) ersten Pfadteil. installed: kleingeschrieben -> Name.
local function resolve(seg, installed, truncated)
    local low = seg:lower()
    if installed[low] then return installed[low] end
    if truncated and #low >= 3 then
        local hit
        for k, v in pairs(installed) do
            if k:sub(-#low) == low then
                if hit and hit ~= v then return nil end
                hit = v
            end
        end
        return hit
    end
    return nil
end

-- Beschreibt eine Datei: {addon=, lib=Name oder nil, path=}
local function describe(raw, installed)
    local path = raw:gsub("\\", "/"):gsub("//+", "/")
    local truncated = false
    local after = path:match("^.*[Aa]dd[Oo]ns/(.+)$")
    if after then
        path = after
    elseif path:sub(1, 3) == "..." then
        truncated = true
        path = path:sub(4)
        -- "...Ons/Name/datei.lua": Rest von "Interface/AddOns/" wegnehmen.
        local first = path:match("^([^/]*)/")
        if first and #first >= 2 and not installed[first:lower()]
            and ("addons"):sub(-#first) == first:lower() then
            path = path:sub(#first + 2)
            truncated = false
        end
    end
    local parts = split(path)
    if #parts < 2 then return nil end
    local folder = resolve(parts[1], installed, truncated)
    if not folder then
        if isBlizzard(parts[1]) or truncated then return nil end
        -- Unbekannt, aber mit vollem Addon-Pfad: trotzdem nennen.
        if not after then return nil end
        folder = parts[1]
    end
    if isBlizzard(folder) then return nil end
    local lib
    for i = 2, #parts do
        if LIB_DIRS[parts[i]:lower()] then
            local nxt = parts[i + 1]
            if nxt then lib = (nxt:gsub("%.[%a]+$", "")) end
            break
        end
        local base = parts[i]:gsub("%.[%a]+$", "")
        if i < #parts and isLibName(base) or isLibFile(base) then lib = base; break end
    end
    -- Eigenstaendige Bibliotheken: LibXyz, Ace3 oder XyzLib.
    if not lib and (isLibName(folder) or folder:find("%lLib$")) then lib = folder end
    return { addon = folder, lib = lib, path = table.concat(parts, "/") }
end

local function ignored(f)
    local low = f.addon:lower()
    return CATCHER_FILES[low] == true or CATCHER_PATHS[f.path:lower()] == true or low == "!culprit"
end

-- Alle Dateiverweise eines Textes in Reihenfolge.
function B.Frames(text, installed, out)
    out = out or {}
    if type(text) ~= "string" then return out end
    for line in text:gsub("\\", "/"):gmatch("[^\r\n]+") do
        local pos = 1
        while true do
            local s, e = line:find("%.[lx][um][al]", pos)
            if not s then break end
            local head = line:sub(pos, e)
            -- Der Pfad beginnt nach Klammer, Anfuehrungszeichen, @, < oder am Zeilenanfang.
            local start = head:match(".*[%[%]\"@<>`|:*=]()") or 1
            local raw = head:sub(start):gsub("^%s+", "")
            if not raw:find("[Aa]dd[Oo]ns/") then
                raw = raw:match("([^%s]*/.*)$") or raw
            end
            local f = describe(raw, installed)
            if f and not ignored(f) then tinsert(out, f) end
            pos = e + 1
        end
        -- XML-Skripte nennen nur den Frame: [string "*MeinAddonFrame:OnClick"]
        local frameName = line:match("%*([%w_]+)[%.:]On%u%a+")
        if frameName then
            local low, best, len = frameName:lower(), nil, 0
            for k, v in pairs(installed) do
                local key = k:gsub("[^%w]", "")
                if #key >= 4 and #key > len and low:sub(1, #key) == key then best, len = v, #key end
            end
            if best and best:lower() ~= "!culprit" then
                tinsert(out, { addon = best, lib = isLibName(best) and best or nil, path = "*" .. frameName })
            end
        end
    end
    return out
end

-- Addon-Name, den der Client selbst nennt (Taint, gesperrte Aktion).
local function named(message, installed)
    local n = message:match("tainted by '([^']+)'") or message:match("tainted by \"([^\"]+)\"")
        or message:match("AddOn '([^']+)' tried") or message:match("ADDON_ACTION_%u+%]? AddOn '([^']+)'")
    if not n or n == "*** ForceTaint_Strong ***" then return nil end
    local hit = installed[n:lower()] or n
    if isBlizzard(hit) or hit:lower() == "!culprit" then return nil end
    return hit
end

local function misuse(message)
    return message:find("bad argument", 1, true) ~= nil or message:find("Usage:", 1, true) ~= nil
end

local function result(addon, confidence, reason, extra)
    local r = extra or {}
    r.addon, r.confidence, r.reason = addon, confidence, reason
    return r
end

-- ctx: installed (klein -> Ordner), updated (Ordner -> Zeit), now, depends(a, b) -> a braucht b
function B.Analyze(message, stack, ctx)
    ctx = ctx or {}
    local installed = ctx.installed or {}
    message = type(message) == "string" and message or ""

    local blamed = named(message, installed)
    if blamed then return result(blamed, B.LIKELY, "taint", { involved = { blamed } }) end

    local frames = B.Frames(message, installed)
    B.Frames(stack, installed, frames)

    local involved, seen, top = {}, {}, frames[1]
    local own = {}
    for _, f in ipairs(frames) do
        if not f.lib and not seen[f.addon] then
            seen[f.addon] = true
            tinsert(involved, f.addon)
            tinsert(own, f)
        end
    end
    local libInfo
    if top and top.lib then libInfo = { lib = top.lib, host = top.addon } end

    local function with(addon, confidence, reason)
        local extra = { involved = involved }
        if libInfo then extra.lib, extra.libHost = libInfo.lib, libInfo.host end
        return result(addon, confidence, reason, extra)
    end

    if #involved == 0 then
        if not top then
            -- Kein Dateiverweis: nur eine Vermutung aus der Meldung.
            local hit, len, low = nil, 0, message:lower()
            for k, v in pairs(installed) do
                if #k >= 4 and #k > len and k ~= "!culprit" and not isBlizzard(v) and not CATCHER_FILES[k]
                    and low:find(k, 1, true) then
                    hit, len = v, #k
                end
            end
            return result(hit, B.UNCLEAR, hit and "mention" or "none", { involved = hit and { hit } or {} })
        end
        local hosts, n = {}, 0
        for _, f in ipairs(frames) do
            if not hosts[f.addon] then hosts[f.addon] = true; n = n + 1 end
        end
        involved = { top.addon }
        return with(top.addon, n == 1 and B.LIKELY or B.UNCLEAR, "library")
    end

    if #involved == 1 then
        local a = involved[1]
        if libInfo then return with(a, B.LIKELY, "calledLibrary") end
        return with(a, B.CERTAIN, "only")
    end

    -- Mehrere Addons im Stapel: kuerzlich geaendert schlaegt Position.
    local updated, now = ctx.updated or {}, ctx.now or 0
    local fresh, freshCount = nil, 0
    for _, a in ipairs(involved) do
        if updated[a] and now - updated[a] <= RECENT then fresh, freshCount = a, freshCount + 1 end
    end
    if freshCount == 1 then return with(fresh, B.LIKELY, "updated") end

    local first = involved[1]
    -- Falscher Aufruf in ein Addon, das ein anderes voraussetzt: der Aufrufer ist schuld.
    if ctx.depends and misuse(message) then
        for i = 2, #involved do
            if ctx.depends(involved[i], first) then return with(involved[i], B.LIKELY, "caller") end
        end
    end
    return with(first, B.LIKELY, "origin")
end
