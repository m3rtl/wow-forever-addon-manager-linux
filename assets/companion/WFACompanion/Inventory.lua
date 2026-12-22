-- WFACompanion: Taschen, Bank, Kontobank. Haelt je Charakter `bags` und `bank` aktuell, je Konto `accountBank`.
-- Regel wie im Kern: nichts hier wirft je einen Fehler; jede API wird vorher geprueft und per pcall gerufen.
-- Bankinhalte kennt der Client nur, solange das Bankfenster offen ist; danach bleibt der letzte Stand stehen.
local ADDON, ns = ...
local A = ns.Arsenal
local I = {}
ns.Inventory = I

local tinsert = table.insert
local call, text, number = A.call, A.text, A.number
local MAX_ITEMS = 500      -- verschiedene Gegenstaende je Behaelterart
local MAX_SLOTS = 200      -- Plaetze je Tasche (Schutz vor unsinnigen Werten)
local bankOpen = false

local function bagIndex(name, fallback)
    local e = type(Enum) == "table" and Enum.BagIndex
    local v = type(e) == "table" and e[name]
    if type(v) == "number" then return v end
    return fallback
end

-- Liest eine Liste von Taschen; gleiche Gegenstaende (Nummer, Verzauberung, Bonus) werden zusammengezaehlt.
-- Liefert nil, wenn der Client gerade keinen einzigen Platz kennt (dann bleibt der alte Stand).
local function readContainers(ids)
    local C = C_Container
    if not (C and C.GetContainerNumSlots and C.GetContainerItemInfo) then return nil end
    local items, seen, slots, used = {}, {}, 0, 0
    for _, bag in ipairs(ids) do
        local n = number(call(C.GetContainerNumSlots, bag)) or 0
        if n > MAX_SLOTS then n = MAX_SLOTS end
        slots = slots + n
        for slot = 1, n do
            local info = call(C.GetContainerItemInfo, bag, slot)
            local id = type(info) == "table" and number(info.itemID)
            if id then
                used = used + 1
                local ench, bonus
                if type(info.hyperlink) == "string" and not ns.isSecret(info.hyperlink) then
                    ench, bonus = A.LinkExtras(info.hyperlink)
                end
                local count = number(info.stackCount) or 1
                local key = id .. ":" .. (ench or "") .. ":" .. (bonus or "")
                local it = seen[key]
                if it then
                    it.count = it.count + count
                elseif #items < MAX_ITEMS then
                    it = { id = id, name = text(info.itemName, 80) or "", count = count,
                        quality = number(info.quality), icon = number(info.iconFileID), ench = ench, bonus = bonus }
                    seen[key] = it
                    tinsert(items, it)
                end
            end
        end
    end
    if slots == 0 then return nil end
    return { at = ns.now(), slots = slots, used = used, items = items }
end

local function bagIds()
    local out = {}
    for i = bagIndex("Backpack", 0), bagIndex("ReagentBag", 5) do tinsert(out, i) end
    return out
end

-- Gekaufte Bankfaecher laut C_Bank (Forever-Client: Fachnummern sind Taschennummern).
local function bankIds(kind)
    local B = C_Bank
    local t = type(Enum) == "table" and type(Enum.BankType) == "table" and Enum.BankType[kind]
    if not (B and B.FetchPurchasedBankTabIDs and t) then return nil end
    if B.CanViewBank then
        local ok = call(B.CanViewBank, t)
        if ok == false then return nil end
    end
    local ids = call(B.FetchPurchasedBankTabIDs, t)
    if type(ids) ~= "table" then return nil end
    local out = {}
    for i = 1, #ids do
        local v = number(ids[i])
        if v then tinsert(out, v) end
    end
    return out, t
end

function I.ReadBags(c)
    local got = readContainers(bagIds())
    if got then c.bags = got end
end

function I.ReadBank(c)
    if not bankOpen then return end   -- zu: der Client meldet leere Faecher, der alte Stand ist besser
    local ids = bankIds("Character")
    if ids then
        local got = readContainers(ids)
        if got then c.bank = got end
    end
    local db = ns.db
    local acc, t = bankIds("Account")
    if not (db and acc) then return end
    local got = readContainers(acc)
    local money = C_Bank.FetchDepositedMoney and number(call(C_Bank.FetchDepositedMoney, t))
    if got or (money and money > 0) then
        local old = type(db.accountBank) == "table" and db.accountBank or {}
        got = got or { at = ns.now(), slots = 0, used = 0, items = {} }
        got.money = money or old.money
        db.accountBank = got
    end
end

A.Readers.bags = I.ReadBags
A.Readers.bank = I.ReadBank

ns.On("BAG_UPDATE_DELAYED", function()
    A.Mark("bags")
    if bankOpen then A.Mark("bank", 1) end
end)
ns.On("BANKFRAME_OPENED", function()
    bankOpen = true
    A.Mark("bank", 1)
end)
ns.On("BANKFRAME_CLOSED", function()
    bankOpen = false
    A.pending.bank = nil
end)
for _, ev in ipairs({ "PLAYERBANKSLOTS_CHANGED", "PLAYER_ACCOUNT_BANK_TAB_SLOTS_CHANGED", "BANK_TABS_CHANGED", "ACCOUNT_MONEY" }) do
    ns.On(ev, function() if bankOpen then A.Mark("bank", 1) end end)
end

-- Abmelden kurz nach dem letzten Fund: Vorgemerktes noch lesen, sonst fehlt es bis zum naechsten Mal.
ns.On("PLAYER_LOGOUT", function()
    if not A.pending.bags then return end
    local c = A.Entry()
    if c then I.ReadBags(c) end
end)
