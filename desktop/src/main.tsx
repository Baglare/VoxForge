import { StrictMode, useCallback, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { api, clock, connect, type Dict } from "./api";
import { AppContext, go, player, PlayButton, Problem, usePlayer, useRoute, Wave, type Settings } from "./ui";
import { Home, Quick } from "./home";
import { Voices } from "./voices";
import { Game } from "./game";
import { Books } from "./books";
import { DirectorPage } from "./director";
import { EditorPage } from "./editor";
import { Developer, Models, SettingsPage } from "./system";
import "./styles.css";

const PAGES: [string, string, (props: { path: string[] }) => React.ReactNode][] = [
  ["", "Genel bakış", Home], ["hizli", "Hızlı ses", Quick], ["sesler", "Ses kütüphanesi", Voices], ["oyun", "Oyun sesleri", Game], ["kitap", "Kitap ve dublaj", Books],
  ["yonetmen", "Yönetmen", DirectorPage], ["editor", "Editör", EditorPage], ["modeller", "Modeller", Models], ["ayarlar", "Ayarlar", SettingsPage], ["gelistirici", "Geliştirici", Developer],
];

function Shell() {
  const path = useRoute(), [state, setState] = useState<Dict | null>(null), [problem, setProblem] = useState("");
  const [settings, setSettings] = useState<Settings>({ pro: false, theme: "dark", scale: 100 }), [toasts, setToasts] = useState<{ id: number; text: string; bad: boolean }[]>([]);
  const refresh = useCallback(() => { api("state").then((next) => { setState(next); setProblem(""); }, (e: Error) => setProblem(e.message)); }, []);
  const notify = useCallback((text: string, bad = false) => {
    const id = Date.now() + Math.random();
    setToasts((list) => [...list.slice(-3), { id, text, bad }]);
    setTimeout(() => setToasts((list) => list.filter((item) => item.id !== id)), bad ? 9000 : 4000);
  }, []);
  const save = useCallback((change: Partial<Settings>) => {
    setSettings((old) => ({ ...old, ...change }));
    api("settings", change).catch((e: Error) => notify(`Ayar kaydedilemedi: ${e.message}`, true));
  }, [notify]);
  useEffect(() => { void connect().then(refresh); }, [refresh]);
  const loaded = state !== null;
  useEffect(() => { if (state) setSettings(state.settings); }, [loaded]); // yalnız ilk açılışta; sonrası bu penceredeki seçim
  const busy = Boolean(state?.tasks.length);
  useEffect(() => { const timer = setInterval(refresh, busy ? 1500 : 6000); return () => clearInterval(timer); }, [busy, refresh]);
  useEffect(() => {
    document.documentElement.dataset.theme = settings.theme;
    document.documentElement.style.setProperty("--s", String(settings.scale / 100));
  }, [settings]);
  useEffect(() => {
    const keys = (event: KeyboardEvent) => {
      const typing = (event.target as HTMLElement).closest("input, textarea, select, button, a, summary, [role=slider]");
      if (event.code === "Space" && !typing && player.track) { event.preventDefault(); player.toggle(); }
      if (event.altKey && /^[0-9]$/.test(event.key)) { event.preventDefault(); const page = PAGES[(Number(event.key) + 9) % 10]; if (page) go(page[0]); }
    };
    addEventListener("keydown", keys);
    return () => removeEventListener("keydown", keys);
  }, []);
  const page = PAGES.find(([key]) => key === (path[0] ?? "")) ?? PAGES[0]!, Page = page[2];
  useEffect(() => { document.title = `${page[1]} | VoxForge`; }, [page]);
  if (!state) return <main style={{ padding: 40 }}>{problem ? <Problem text={problem} retry={refresh} /> : <p role="status">VoxForge açılıyor…</p>}</main>;
  return (
    <AppContext value={{ state, refresh, settings, save, notify }}>
      <div className="shell">
        <nav className="nav" aria-label="Ana gezinme">
          <div className="brand"><svg viewBox="0 0 24 24" fill="none" strokeWidth="2.4" strokeLinecap="round" aria-hidden="true"><path d="M3 9v6M7.500 5v14M12 8v8M16.500 3v18M21 9v6" /></svg><span>VoxForge</span></div>
          {PAGES.map(([key, label], i) => (
            <span key={key} style={{ display: "contents" }}>{key === "modeller" && <span className="gap" />}<a href={`#/${key}`} aria-current={key === page[0] ? "page" : undefined} title={`Alt+${(i + 1) % 10}`}>{label}</a></span>
          ))}
        </nav>
        <main id="icerik" tabIndex={-1}>{problem && <Problem text={problem} retry={refresh} />}<Page path={path.slice(1)} key={path.slice(0, 2).join("/")} /></main>
        <Transport state={state} />
      </div>
      <div className="toast" role="status" aria-live="polite">{toasts.map((item) => <div key={item.id} className={item.bad ? "bad" : ""}>{item.text}</div>)}</div>
    </AppContext>
  );
}

function Transport({ state }: { state: Dict }) {
  const now = usePlayer(), worker = state.worker, label = state.engines.find((item: Dict) => item.id === worker.engine)?.label;
  return (
    <footer className="bar" aria-label="Çalma çubuğu">
      <PlayButton ticket={now.track?.ticket ?? null} text={now.track?.text ?? ""} who={now.track?.who} />
      <div className="now"><b>{now.track?.text ?? "Bir satırı dinleyin"}</b><span>{now.track ? `${now.track.who ? `${now.track.who}, ` : ""}${clock(now.time)} / ${clock(now.length)}` : "Boşluk tuşu çalar ve duraklatır"}</span></div>
      {now.track ? <Wave fit ticket={now.track.ticket} solid text={now.track.text} who={now.track.who} /> : <span />}
      <div className="jobs">{state.tasks.length ? <span className="live">{state.tasks.map((item: Dict) => item.label).join(", ")} sürüyor</span> : worker.engine ? `${label ?? worker.engine} bellekte` : "Bellekte model yok"}</div>
    </footer>
  );
}

createRoot(document.getElementById("root")!).render(<StrictMode><Shell /></StrictMode>);
