-- Schreibt eine Tabelle so, wie der WoW-Client SavedVariables-Dateien schreibt
-- (Tabulatoren, ["schluessel"] = wert, Listen mit "-- [n]"-Kommentar). Schluessel sind
-- sortiert, damit die Ausgabe in Tests stabil ist.
local function quote(s)
    s = s:gsub("\\", "\\\\"):gsub('"', '\\"'):gsub("\n", "\\n"):gsub("\r", "\\r")
    return '"' .. s .. '"'
end

local function isList(t)
    local n = 0
    for _ in pairs(t) do n = n + 1 end
    return n > 0 and n == #t
end

local function number(v)
    if v == math.floor(v) and math.abs(v) < 1e15 then return string.format("%d", v) end
    return string.format("%.14g", v)
end

local function write(v, depth, out)
    local tv = type(v)
    if tv == "string" then
        out[#out + 1] = quote(v)
    elseif tv == "number" then
        out[#out + 1] = number(v)
    elseif tv == "boolean" then
        out[#out + 1] = tostring(v)
    elseif tv == "table" then
        local pad = string.rep("\t", depth + 1)
        out[#out + 1] = "{\n"
        if isList(v) then
            for i = 1, #v do
                out[#out + 1] = pad
                write(v[i], depth + 1, out)
                out[#out + 1] = ", -- [" .. i .. "]\n"
            end
        else
            local keys = {}
            for k in pairs(v) do keys[#keys + 1] = k end
            table.sort(keys, function(a, b)
                if type(a) == type(b) then return a < b end
                return type(a) == "number"
            end)
            for _, k in ipairs(keys) do
                out[#out + 1] = pad
                if type(k) == "number" then
                    out[#out + 1] = "[" .. number(k) .. "] = "
                else
                    out[#out + 1] = "[" .. quote(tostring(k)) .. "] = "
                end
                write(v[k], depth + 1, out)
                out[#out + 1] = ",\n"
            end
        end
        out[#out + 1] = string.rep("\t", depth) .. "}"
    else
        out[#out + 1] = "nil"
    end
end

return function(name, value)
    local out = { name, " = " }
    write(value, 0, out)
    out[#out + 1] = "\n"
    return table.concat(out)
end
