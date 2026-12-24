import { ButtonItem, Field, PanelSection, PanelSectionRow, Spinner, staticClasses } from "@decky/ui";
import { callable, definePlugin, FileSelectionType, openFilePicker, toaster } from "@decky/api";
import { useEffect, useState } from "react";
import { FaPuzzlePiece } from "react-icons/fa";

interface Update { key: string; name: string; installed: string | null; available: string | null; waiting_until: string | null }
interface Data {
  wow_running: boolean;
  updates: Update[];
  suspects: { key: string; name: string; count: number }[];
  packs: { name: string; missing: number }[];
}
type ErrorId = "not_found" | "no_setup" | "timeout" | "failed";
type Status = { ok: true; data: Data } | { ok: false; error: ErrorId; detail: string };
interface Result { code: number; text: string }

const getStatus = callable<[], Status>("status");
const runUpdate = callable<[], Result>("update");
const setPath = callable<[path: string], boolean>("set_path");

const DE = {
  checking: "Wird geprüft …", updating: "Wird aktualisiert …", current: "Alles aktuell",
  updates: (n: number) => (n === 1 ? "1 Update verfügbar" : `${n} Updates verfügbar`),
  waiting: "wartet noch", running: "WoW läuft. Beende das Spiel, um Addons zu aktualisieren.",
  update: "Jetzt aktualisieren", check: "Erneut prüfen", choose: "Manager auswählen …", auto: "Automatisch suchen",
  suspects: "Fehler seit dem letzten Update", packs: "Fehlt aus Addon-Paketen",
  done: "Addons aktualisiert", failed: "Update mit Fehlern beendet", skipped: "Übersprungen: WoW läuft",
  busy: "Es läuft schon ein Vorgang", notExecutable: "Diese Datei ist nicht ausführbar", more: (n: number) => `und ${n} weitere`,
  errors: {
    not_found: "Der WoW Forever Addon-Manager wurde nicht gefunden.",
    no_setup: "Bitte den Addon-Manager einmal im Desktop-Modus einrichten.",
    timeout: "Die Prüfung hat zu lange gedauert.", failed: "Die Prüfung ist fehlgeschlagen.",
  } as Record<ErrorId, string>,
};
const EN: typeof DE = {
  checking: "Checking …", updating: "Updating …", current: "Everything is up to date",
  updates: (n) => (n === 1 ? "1 update available" : `${n} updates available`),
  waiting: "still waiting", running: "WoW is running. Quit the game to update addons.",
  update: "Update now", check: "Check again", choose: "Choose manager …", auto: "Find automatically",
  suspects: "Errors since the last update", packs: "Missing from addon packs",
  done: "Addons updated", failed: "Update finished with errors", skipped: "Skipped: WoW is running",
  busy: "Another task is still running", notExecutable: "This file is not executable", more: (n) => `and ${n} more`,
  errors: {
    not_found: "The WoW Forever Addon-Manager was not found.",
    no_setup: "Please set up the addon manager once in desktop mode.",
    timeout: "The check took too long.", failed: "The check failed.",
  },
};
const T = navigator.language.toLowerCase().startsWith("de") ? DE : EN;
const TITLE = "Forever Addons";
const SHOWN = 8;

// Bleibt erhalten, wenn das Schnellmenü geschlossen und wieder geöffnet wird.
let lastStatus: Status | undefined;
let lastResult: Result | undefined;
let job: "check" | "update" | undefined;
const listeners = new Set<() => void>();
const changed = () => listeners.forEach((f) => f());

async function check() {
  if (job) return;
  job = "check";
  changed();
  try {
    lastStatus = await getStatus();
  } catch (e) {
    lastStatus = { ok: false, error: "failed", detail: String(e) };
  }
  job = undefined;
  changed();
}

async function update() {
  if (job) return;
  job = "update";
  changed();
  try {
    lastResult = await runUpdate();
  } catch (e) {
    lastResult = { code: 1, text: String(e) };
  }
  job = undefined;
  toaster.toast({ title: TITLE, body: resultText(lastResult.code) });
  await check();
}

function resultText(code: number) {
  return code === 0 ? T.done : code === 2 ? T.skipped : code === 3 ? T.busy : T.failed;
}

async function choose() {
  let path: string;
  try {
    path = (await openFilePicker(FileSelectionType.FILE, "/home/deck")).realpath;
  } catch {
    return; // abgebrochen
  }
  if (await setPath(path)) await check();
  else toaster.toast({ title: TITLE, body: T.notExecutable });
}

async function automatic() {
  await setPath("");
  await check();
}

function Content() {
  const [, redraw] = useState(0);
  useEffect(() => {
    const f = () => redraw((n) => n + 1);
    listeners.add(f);
    void check();
    return () => { listeners.delete(f); };
  }, []);

  const data = lastStatus?.ok ? lastStatus.data : undefined;
  const error = lastStatus && !lastStatus.ok ? lastStatus : undefined;
  const ready = data ? data.updates.filter((u) => !u.waiting_until) : [];
  const missing = data ? data.packs.filter((p) => p.missing > 0) : [];

  return (
    <>
      <PanelSection>
        <PanelSectionRow>
          <Field
            icon={job ? <Spinner style={{ width: "1em" }} /> : undefined}
            label={job === "update" ? T.updating : job && !data ? T.checking
              : error ? T.errors[error.error] : data?.updates.length ? T.updates(data.updates.length) : data ? T.current : T.checking}
            description={error?.detail || (data?.wow_running ? T.running : undefined)}
          />
        </PanelSectionRow>
        {data && (
          <PanelSectionRow>
            <ButtonItem layout="below" disabled={!!job || !ready.length || data.wow_running} onClick={update}>{T.update}</ButtonItem>
          </PanelSectionRow>
        )}
        {error?.error === "not_found" && (
          <PanelSectionRow>
            <ButtonItem layout="below" disabled={!!job} onClick={choose}>{T.choose}</ButtonItem>
          </PanelSectionRow>
        )}
        {error?.error === "not_found" && error.detail && (
          <PanelSectionRow>
            <ButtonItem layout="below" disabled={!!job} onClick={automatic}>{T.auto}</ButtonItem>
          </PanelSectionRow>
        )}
        <PanelSectionRow>
          <ButtonItem layout="below" disabled={!!job} onClick={check}>{T.check}</ButtonItem>
        </PanelSectionRow>
        {lastResult && !job && (
          <PanelSectionRow>
            <Field label={resultText(lastResult.code)} description={<span style={{ whiteSpace: "pre-wrap" }}>{lastResult.text}</span>} />
          </PanelSectionRow>
        )}
      </PanelSection>
      {!!data?.updates.length && (
        <PanelSection title="Updates">
          {data.updates.slice(0, SHOWN).map((u) => (
            <PanelSectionRow key={u.key}>
              <Field label={u.name} description={`${u.installed ?? "?"} → ${u.available ?? "?"}${u.waiting_until ? ` · ${T.waiting}` : ""}`} />
            </PanelSectionRow>
          ))}
          {data.updates.length > SHOWN && <PanelSectionRow><Field label={T.more(data.updates.length - SHOWN)} /></PanelSectionRow>}
        </PanelSection>
      )}
      {!!data?.suspects.length && (
        <PanelSection title={T.suspects}>
          {data.suspects.map((s) => <PanelSectionRow key={s.key}><Field label={s.name}>{s.count}</Field></PanelSectionRow>)}
        </PanelSection>
      )}
      {!!missing.length && (
        <PanelSection title={T.packs}>
          {missing.map((p) => <PanelSectionRow key={p.name}><Field label={p.name}>{p.missing}</Field></PanelSectionRow>)}
        </PanelSection>
      )}
    </>
  );
}

export default definePlugin(() => ({
  name: TITLE,
  titleView: <div className={staticClasses.Title}>{TITLE}</div>,
  content: <Content />,
  icon: <FaPuzzlePiece />,
}));
