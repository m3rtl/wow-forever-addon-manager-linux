-- Ergaenzungen zu wowmock.lua fuer das Addon "Culprit". Erwartet das Global `mock` aus wowmock.lua.
-- Jeder Addon-Eintrag kann zusaetzlich version, deps und optdeps tragen.
mock.reloads, mock.saved = 0, 0

local function find(ref)
    if type(ref) == "number" then return mock.addons[ref] end
    for _, a in ipairs(mock.addons) do if a.name == ref then return a end end
end

C_AddOns.GetAddOnMetadata = function(ref, key)
    local a = find(ref)
    return a and key == "Version" and a.version or nil
end
C_AddOns.GetAddOnDependencies = function(ref) local a = find(ref); return unpack(a and a.deps or {}) end
C_AddOns.GetAddOnOptionalDependencies = function(ref) local a = find(ref); return unpack(a and a.optdeps or {}) end
C_AddOns.EnableAddOn = function(ref) local a = find(ref); if a then a.enabled = 2 end end
C_AddOns.DisableAddOn = function(ref) local a = find(ref); if a then a.enabled = 0 end end
C_AddOns.SaveAddOns = function() mock.saved = mock.saved + 1 end
function ReloadUI() mock.reloads = mock.reloads + 1 end

mock.topCalls = 0
C_AddOnProfiler.GetTopKAddOnsForMetric = function(metric, k)
    mock.topCalls = mock.topCalls + 1
    local list = {}
    for name, c in pairs(mock.cpu) do
        if (c[metric] or 0) > 0 then list[#list + 1] = { addOnName = name, metricValue = c[metric] } end
    end
    table.sort(list, function(x, y) return x.metricValue > y.metricValue end)
    while #list > k do table.remove(list) end
    return list
end

local create = CreateFrame
function CreateFrame(...)
    local f = create(...)
    rawset(f, "SetEnabled", function(self, v) rawset(self, "_enabled", v and true or false) end)
    local newString = f.CreateFontString
    rawset(f, "CreateFontString", function(self, ...)
        local t = newString(self, ...)
        rawset(t, "SetHeight", function(s, h) rawset(s, "_height", h) end)
        rawset(t, "GetHeight", function(s) return rawget(s, "_height") or 20 end)
        return t
    end)
    return f
end
UISpecialFrames = {}

-- Laedt das Addon in TOC-Reihenfolge.
function mock.loadCulprit(dir)
    local ns = {}
    for line in io.lines(dir .. "/!Culprit.toc") do
        if not line:match("^%s*#") and line:match("%.lua%s*$") then
            local fn, err = loadfile(dir .. "/" .. line:gsub("%s+$", ""))
            assert(fn, err)
            fn("!Culprit", ns)
        end
    end
    mock.culprit = ns
    return ns
end

function mock.enter()
    mock.fire("ADDON_LOADED", "!Culprit")
    mock.fire("PLAYER_LOGIN")
    mock.fire("PLAYER_ENTERING_WORLD", true, false)
end
