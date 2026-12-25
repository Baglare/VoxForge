import { StrictMode, useCallback, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { api, clock, connect, type Dict } from "./api";
import { Books } from "./books";
import { DirectorPage } from "./director";
import { EditorPage } from "./editor";
import { Game } from "./game";
import { Home, Quick } from "./home";
import { Jobs } from "./jobs";
import { setLanguage, t } from "./lang";
import { UpgradePage } from "./project";
import { Rooms } from "./rooms";
import { Developer, Guide, Models, SettingsPage } from "./system";
import { AppContext, go, player, PlayButton, Problem, usePlayer, useRoute, Wave, type Settings } from "./ui";
import { Voices } from "./voices";
import "./styles.css";

type Page = [key: string, label: string, view: (props: { path: string[] }) => React.ReactNode, place: "main" | "foot" | "pro" | "inside"];
const PAGES: Page[] = [
  ["", "Ana sayfa", Home, "main"], ["hizli", "Hızlı ses", Quick, "main"], ["oyun", "Oyun seslendirme", Game, "main"], ["kitap", "Kitap ve dublaj", Books, "main"], ["sesler", "Ses kütüphanesi", Voices, "main"], ["dinleme", "Dinleme odası", Rooms, "main"],
  ["modeller", "Modeller", Models, "foot"], ["ayarlar", "Ayarlar", SettingsPage, "foot"], ["rehber", "Rehber", Guide, "foot"], ["gelistirici", "Geliştirici", Developer, "pro"],
  ["yonetmen", "Yönetmen", DirectorPage, "inside"], ["editor", "Editör", EditorPage, "inside"], ["yukselt", "Proje sürümü", UpgradePage, "inside"],
];
export interface Notice { id: number; text: string; bad: boolean; at: number }

function Shell() {
  const path = useRoute(), [state, setState] = useState<Dict | null>(null), [problem, setProblem] = useState(""), [jobs, setJobs] = useState(false);
  const [settings, setSettings] = useState<Settings>({ pro: false, theme: "dark", scale: 100, language: "tr", guide_seen: true }), [toasts, setToasts] = useState<Notice[]>([]), [notices, setNotices] = useState<Notice[]>([]);
  const refresh = useCallback(() => { api("state").then((next) => { setState(next); setProblem(""); }, (e: Error) => setProblem(e.message)); }, []);
  const notify = useCallback((text: string, bad = false) => {
    const item = { id: Date.now() + Math.random(), text, bad, at: Date.now() };
    setToasts((list) => [...list.slice(-3), item]);
    setNotices((list) => [item, ...list].slice(0, 30));
    setTimeout(() => setToasts((list) => list.filter((other) => other.id !== item.id)), bad ? 9000 : 4000);
  }, []);
  const save = useCallback((change: Partial<Settings>) => {
    setSettings((old) => ({ ...old, ...change }));
    api("settings", change).catch((e: Error) => notify(`Ayar kaydedilemedi: ${e.message}`, true));
  }, [notify]);
  useEffect(() => { void connect().then(refresh); }, [refresh]);
  const loaded = state !== null;
  useEffect(() => { if (state) setSettings(state.settings); }, [loaded]); // yalnız ilk açılışta; sonrası bu penceredeki seçim
  const busy = Boolean(state?.tasks.length || state?.queues.length);
  useEffect(() => { const timer = setInterval(refresh, busy ? 1500 : 6000); return () => clearInterval(timer); }, [busy, refresh]);
  useEffect(() => {
    document.documentElement.dataset.theme = settings.theme;
    document.documentElement.style.setProperty("--s", String(settings.scale / 100));
  }, [settings]);
  setLanguage(settings.language);
  const shown = PAGES.filter(([, , , place]) => place !== "inside" && (place !== "pro" || settings.pro));
  useEffect(() => {
    const keys = (event: KeyboardEvent) => {
      const typing = (event.target as HTMLElement).closest("input, textarea, select, button, a, summary, [role=slider]");
      if (event.code === "Space" && !typing && player.track) { event.preventDefault(); player.toggle(); }
      if (event.altKey && /^[1-9]$/.test(event.key)) { event.preventDefault(); const page = shown[Number(event.key) - 1]; if (page) go(page[0]); }
      if (event.key === "Escape") setJobs(false);
    };
    addEventListener("keydown", keys);
    return () => removeEventListener("keydown", keys);
  }, [settings.pro]);
  const page = PAGES.find(([key]) => key === (path[0] ?? "")) ?? PAGES[0]!, View = page[2];
  useEffect(() => { document.title = `${t(page[1])} | VoxForge`; }, [page, settings.language]);
  if (!state) return <main style={{ padding: 40 }}>{problem ? <Problem text={problem} retry={refresh} /> : <p role="status">VoxForge açılıyor…</p>}</main>;
  return (
    <AppContext value={{ state, refresh, settings, save, notify }}>
      <div className="shell">
        <nav className="nav" aria-label={t("Ana gezinme")}>
          <div className="brand"><svg viewBox="0 0 24 24" fill="none" strokeWidth="2.4" strokeLinecap="round" aria-hidden="true"><path d="M3 9v6M7.500 5v14M12 8v8M16.500 3v18M21 9v6" /></svg><span>VoxForge</span></div>
          {shown.map(([key, label, , place], i) => (
            <span key={key} style={{ display: "contents" }}>{place === "foot" && shown[i - 1]?.[3] === "main" && <span className="gap" />}<a href={`#/${key}`} aria-current={key === page[0] ? "page" : undefined} title={i < 9 ? `Alt+${i + 1}` : undefined}>{t(label)}</a></span>
          ))}
        </nav>
        <main id="icerik" tabIndex={-1}>{problem && <Problem text={problem} retry={refresh} />}<View path={path.slice(1)} key={path.slice(0, 2).join("/")} /></main>
        {jobs && <Jobs notices={notices} close={() => setJobs(false)} />}
        <Transport state={state} open={jobs} bad={notices[0]?.bad ?? false} toggle={() => setJobs(!jobs)} />
      </div>
      <div className="toast" role="status" aria-live="polite">{toasts.map((item) => <div key={item.id} className={item.bad ? "bad" : ""}>{item.text}</div>)}</div>
    </AppContext>
  );
}

function Transport({ state, open, bad, toggle }: { state: Dict; open: boolean; bad: boolean; toggle(): void }) {
  const now = usePlayer(), worker = state.worker, label = state.engines.find((item: Dict) => item.id === worker.engine)?.label;
  const queue = state.queues[0], task = state.tasks[0], going = state.tasks.length + state.queues.length;
  const text = queue ? `${queue.name}: ${queue.counts.done ?? 0} / ${queue.total}` : task ? `${task.label}${task.progress ? ` %${Math.round(task.progress * 100)}` : ""}` : worker.engine ? `${label ?? worker.engine} bellekte` : t("Bellekte model yok");
  return (
    <footer className="bar" aria-label={t("Çalma çubuğu")}>
      <PlayButton ticket={now.track?.ticket ?? null} text={now.track?.text ?? ""} who={now.track?.who} />
      <div className="now"><b>{now.track?.text ?? t("Bir satırı dinleyin")}</b><span>{now.track ? `${now.track.who ? `${now.track.who}, ` : ""}${clock(now.time)} / ${clock(now.length)}` : t("Boşluk tuşu çalar ve duraklatır")}</span></div>
      {now.track ? <Wave fit ticket={now.track.ticket} solid text={now.track.text} who={now.track.who} /> : <span />}
      <button type="button" className="btn jobs" aria-expanded={open} onClick={toggle}><b>{t("İşler")}{going ? ` (${going})` : ""}</b><span className={going ? "live" : bad ? "bad" : undefined}>{text}</span></button>
    </footer>
  );
}

createRoot(document.getElementById("root")!).render(<StrictMode><Shell /></StrictMode>);
