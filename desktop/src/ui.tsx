import { createContext, useCallback, useContext, useEffect, useRef, useState, useSyncExternalStore, type CSSProperties, type ReactNode } from "react";
import { api, clock, mediaUrl, STATES, type Dict } from "./api";
import { t } from "./lang";

/* ---- shared state ------------------------------------------------------------------------- */
export interface Settings { pro: boolean; theme: "dark" | "light"; scale: number; language: "tr" | "en"; guide_seen: boolean }
export interface App { state: Dict; refresh(): void; settings: Settings; save(change: Partial<Settings>): void; notify(text: string, bad?: boolean): void }
export const AppContext = createContext<App>(null!);
export const useApp = () => useContext(AppContext);

export function useRoute(): string[] {
  const hash = useSyncExternalStore((cb) => (addEventListener("hashchange", cb), () => removeEventListener("hashchange", cb)), () => location.hash);
  return hash.replace(/^#\/?/, "").split("/").filter(Boolean).map(decodeURIComponent);
}
export const go = (path: string) => { location.hash = `#/${path}`; };

/** Loads `path`; repeats while `live` says work is running. The last good view stays during reloads. */
export function useView<T = Dict>(path: string | null, live?: (view: T) => boolean) {
  const [view, setView] = useState<T | null>(null);
  const [error, setError] = useState("");
  const turn = useRef(0);
  const reload = useCallback(async () => {
    if (!path) return;
    const mine = ++turn.current;
    try {
      const next = await api<T>(path);
      if (mine === turn.current) { setView(next); setError(""); }
    } catch (problem) {
      if (mine === turn.current) setError((problem as Error).message);
    }
  }, [path]);
  useEffect(() => { setView(null); setError(""); void reload(); return () => { turn.current++; }; }, [reload]);
  useEffect(() => { // komut satırı veya bir ajan projeyi değiştirmiş olabilir
    const again = () => void reload();
    addEventListener("hashchange", again); addEventListener("focus", again);
    return () => { removeEventListener("hashchange", again); removeEventListener("focus", again); };
  }, [reload]);
  const active = Boolean(view && live?.(view));
  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => void reload(), 1200);
    return () => clearInterval(timer);
  }, [active, reload]);
  return { view, error, reload };
}

/** Runs one user action at a time and says what went wrong in place. */
export function useAction() {
  const { notify, refresh } = useApp();
  const [busy, setBusy] = useState(false);
  const run = async (work: () => Promise<unknown>, done?: string) => {
    setBusy(true);
    try {
      const result = await work();
      if (done) notify(done);
      return result as any;
    } catch (problem) {
      notify((problem as Error).message, true);
      return undefined;
    } finally {
      setBusy(false);
      refresh();
    }
  };
  return { busy, run };
}

/* ---- player ------------------------------------------------------------------------------- */
interface Track { ticket: string; text: string; who?: string }
class Player {
  audio = new Audio();
  track: Track | null = null;
  time = 0;
  private listeners = new Set<() => void>();
  private snapshot = { track: null as Track | null, playing: false, time: 0, length: 0 };
  constructor() {
    for (const name of ["play", "pause", "ended", "timeupdate", "loadedmetadata", "emptied"]) this.audio.addEventListener(name, this.emit);
  }
  emit = () => {
    this.snapshot = { track: this.track, playing: !this.audio.paused, time: this.audio.currentTime, length: Number.isFinite(this.audio.duration) ? this.audio.duration : 0 };
    this.listeners.forEach((listener) => listener());
  };
  subscribe = (listener: () => void) => (this.listeners.add(listener), () => this.listeners.delete(listener));
  read = () => this.snapshot;
  toggle(track?: Track, at?: number) {
    if (track && track.ticket !== this.track?.ticket) {
      this.track = track;
      this.audio.src = mediaUrl(track.ticket);
      if (at) this.audio.addEventListener("loadedmetadata", () => { this.audio.currentTime = at * this.audio.duration; }, { once: true });
    } else if (at !== undefined) this.audio.currentTime = at * (this.audio.duration || 0);
    else if (!this.audio.paused) return this.audio.pause();
    if (this.track) void this.audio.play().catch(this.emit);
  }
}
export const player = new Player();
export const usePlayer = () => useSyncExternalStore(player.subscribe, player.read);

export function PlayButton({ ticket, text, who, label = "Dinle" }: { ticket: string | null; text: string; who?: string; label?: string }) {
  const now = usePlayer(), on = now.playing && now.track?.ticket === ticket;
  return (
    <button type="button" className="play" disabled={!ticket} aria-label={t(on ? "Duraklat" : ticket ? label : "Ses yok")} title={t(on ? "Duraklat" : ticket ? label : "Ses yok")} onClick={() => ticket && player.toggle({ ticket, text, who })}>
      <svg viewBox="0 0 16 16" aria-hidden="true"><path d={on ? "M3 2h4v12H3zM9 2h4v12H9z" : "M4 1.5v13l10-6.5z"} /></svg>
    </button>
  );
}

/* ---- waveform ----------------------------------------------------------------------------- */
export interface Peaks { low: number[]; high: number[]; duration_ms: number }
const cache = new Map<string, Promise<Peaks>>();
const peaksOf = (path: string) => {
  if (!cache.has(path)) {
    if (cache.size > 600) cache.delete(cache.keys().next().value!);
    const wanted = api<Peaks>(path);
    wanted.catch(() => cache.delete(path));
    cache.set(path, wanted);
  }
  return cache.get(path)!;
};
export interface Mark { start_ms: number; end_ms: number; word?: string }

export function Wave({ ticket, path, marks = [], solid, fit, seek = true, text = "", who }: { ticket?: string | null; path?: string; marks?: Mark[]; solid?: boolean; fit?: boolean; seek?: boolean; text?: string; who?: string }) {
  const box = useRef<HTMLDivElement>(null), canvas = useRef<HTMLCanvasElement>(null);
  const [peaks, setPeaks] = useState<Peaks | null>(null);
  const now = usePlayer(), mine = Boolean(ticket) && now.track?.ticket === ticket;
  const source = path ?? (ticket ? `peaks/${ticket}` : null);
  useEffect(() => {
    setPeaks(null);
    if (!source || !box.current) return;
    let live = true;
    const watch = new IntersectionObserver((seen) => {
      if (!seen.some((item) => item.isIntersecting)) return;
      watch.disconnect();
      peaksOf(source).then((value) => live && setPeaks(value), () => undefined);
    }, { rootMargin: "300px" });
    watch.observe(box.current);
    return () => { live = false; watch.disconnect(); };
  }, [source]);
  const played = mine && now.length ? now.time / now.length : 0;
  useEffect(() => {
    const node = canvas.current;
    if (!node || !peaks) return;
    const draw = () => {
      const scale = devicePixelRatio || 1, width = (node.width = Math.max(1, Math.round(node.clientWidth * scale))), height = (node.height = Math.max(1, Math.round(node.clientHeight * scale)));
      const pen = node.getContext("2d")!, style = getComputedStyle(node), idle = style.getPropertyValue("--wave"), on = style.getPropertyValue("--wave-on");
      const loud = fit ? 256 / Math.max(24, ...peaks.high.map((v, i) => 2.3 * Math.max(v, -peaks.low[i]!))) : 1; // satırda biçim okunur kalsın; çizelgede gerçek seviye
      const step = 3 * scale, count = Math.max(1, Math.floor(width / step)), size = peaks.low.length / count;
      for (let i = 0; i < count; i++) {
        let low = 0, high = 0;
        for (let j = Math.floor(i * size); j < Math.max(Math.floor(i * size) + 1, (i + 1) * size) && j < peaks.low.length; j++) { low = Math.min(low, peaks.low[j]!); high = Math.max(high, peaks.high[j]!); }
        pen.fillStyle = i / count < played ? on : idle;
        const top = (0.5 - (high * loud) / 256) * height, tall = Math.max(scale, (((high - low) * loud) / 256) * height);
        pen.fillRect(i * step, top, 2 * scale, tall);
      }
    };
    draw();
    const resize = new ResizeObserver(draw);
    resize.observe(node);
    return () => resize.disconnect();
  }, [peaks, played, fit]);
  return (
    <div ref={box} className={solid ? "wave solid" : "wave"} aria-hidden="true" onClick={seek && ticket ? (event) => { const area = event.currentTarget.getBoundingClientRect(); player.toggle({ ticket, text, who }, (event.clientX - area.left) / area.width); } : undefined}>
      <canvas ref={canvas} />
      {peaks && marks.map((mark, i) => <i key={i} className="mark" title={mark.word ? `Kelime içinde duraksama: ${mark.word}` : "Beklenmeyen duraksama"} style={{ left: `${(mark.start_ms / peaks.duration_ms) * 100}%`, width: `${((mark.end_ms - mark.start_ms) / peaks.duration_ms) * 100}%` }} />)}
    </div>
  );
}

/* ---- the line: text on its own sound --------------------------------------------------------- */
export const hue = (keys: (string | null)[], key: string | null) => `var(--v${Math.max(0, keys.indexOf(key)) % 8})`;

export function Strip(props: { ticket: string | null; text: string; who?: string; color?: string; info?: ReactNode; marks?: Mark[]; picked?: boolean; onPick?(on: boolean): void; side?: ReactNode; open?: boolean; children?: ReactNode; lang?: string }) {
  const now = usePlayer(), on = props.open || (props.ticket !== null && now.track?.ticket === props.ticket);
  return (
    <article className={on ? "strip on" : "strip"} style={{ "--hue": props.color } as CSSProperties}>
      {props.onPick ? <input className="pick" type="checkbox" checked={props.picked ?? false} onChange={(e) => props.onPick!(e.target.checked)} aria-label={`Seç: ${props.text.slice(0, 60)}`} /> : null}
      <PlayButton ticket={props.ticket} text={props.text} who={props.who} />
      <div className="body" style={props.onPick ? undefined : { gridColumn: "2 / 4" }}>
        {props.ticket && <Wave fit ticket={props.ticket} marks={props.marks} text={props.text} who={props.who} />}
        <div className="who">{props.who && <b>{props.who}</b>}{props.info}</div>
        <p className="say" lang={props.lang}>{props.text}</p>
      </div>
      <div className="side">{props.side}</div>
      {props.open && <div className="more">{props.children}</div>}
    </article>
  );
}

export function State({ state, error }: { state: string; error?: string | null }) {
  const [label, tone] = STATES[state] ?? [state, "muted"];
  return <span className={tone} title={error ?? undefined}>{t(label)}</span>;
}

export function Quality({ report, full }: { report: Dict | null; full?: boolean }) {
  if (!report) return full ? <p className="muted">Bu kayıt henüz denetlenmedi.</p> : null;
  const tone = report.verdict === "ok" ? "good" : report.verdict === "problem" ? "bad" : "warn";
  if (!full) return <span className={tone}>{report.label}</span>;
  return (
    <div className="findings">
      <p className={tone}>{report.label}{report.asr_checked ? "" : ". Söylenen metin denetlenmedi, yalnız ses ölçüldü."}</p>
      {report.findings.map((item: Dict, i: number) => <p key={i}><b>{item.label}</b> <span className="muted">{item.message}</span></p>)}
      {report.heard && <p className="muted">Duyulan: <span style={{ fontFamily: "var(--spoken)" }}>{report.heard}</span></p>}
    </div>
  );
}

/* ---- small parts ------------------------------------------------------------------------------ */
export function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return <label className="field"><span>{t(label)}</span>{children}{hint && <small>{hint}</small>}</label>;
}
export function Select({ label, value, onChange, options, disabled, hint }: { label: string; value: string; onChange(value: string): void; options: [string, string, boolean?][]; disabled?: boolean; hint?: string }) {
  return (
    <Field label={label} hint={hint}>
      <select value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)}>
        {options.map(([key, text, off]) => <option key={key} value={key} disabled={off}>{t(text)}</option>)}
      </select>
    </Field>
  );
}
export function Check({ label, checked, onChange, disabled }: { label: string; checked: boolean; onChange(on: boolean): void; disabled?: boolean }) {
  return <label className="check"><input type="checkbox" checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} />{t(label)}</label>;
}
export function Slider({ label, value, min, max, step, unit = "", onCommit }: { label: string; value: number; min: number; max: number; step: number; unit?: string; onCommit(value: number): void }) {
  const [shown, setShown] = useState(value);
  useEffect(() => setShown(value), [value]);
  const commit = () => { if (shown !== value) onCommit(shown); };
  return (
    <Field label={`${label}: ${shown.toLocaleString("tr")}${unit}`}>
      <input type="range" min={min} max={max} step={step} value={shown} onChange={(e) => setShown(Number(e.target.value))} onPointerUp={commit} onKeyUp={commit} onBlur={commit} />
    </Field>
  );
}
export function Head({ title, children, text }: { title: string; text?: ReactNode; children?: ReactNode }) {
  return <header className="head"><div><h1>{t(title)}</h1>{text && <p>{text}</p>}</div>{children && <div className="row">{children}</div>}</header>;
}
export function Tabs({ value, onChange, items }: { value: string; onChange(value: string): void; items: [string, string][] }) {
  return (
    <div className="tabs" role="tablist" onKeyDown={(e) => {
      const step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
      if (!step) return;
      const next = items[(items.findIndex(([key]) => key === value) + step + items.length) % items.length]!;
      onChange(next[0]);
      (e.currentTarget.querySelector(`[data-tab="${next[0]}"]`) as HTMLElement | null)?.focus();
    }}>
      {items.map(([key, label]) => <button key={key} type="button" role="tab" data-tab={key} aria-selected={key === value} tabIndex={key === value ? 0 : -1} onClick={() => onChange(key)}>{t(label)}</button>)}
    </div>
  );
}
export function Empty({ title, children }: { title: string; children: ReactNode }) {
  return <div className="empty"><h2>{title}</h2>{children}</div>;
}
export function Problem({ text, retry }: { text: string; retry?(): void }) {
  return <div className="note bad" role="alert"><p>{text}</p>{retry && <button className="btn" type="button" onClick={retry}>{t("Yeniden dene")}</button>}</div>;
}
export function Loading() { return <p className="muted" role="status">{t("Yükleniyor…")}</p>; }

export function Meter({ counts, total }: { counts: Dict; total: number }) {
  const part = (name: string) => ({ width: `${((counts[name] ?? 0) / Math.max(1, total)) * 100}%` });
  return <div className="meter" role="img" aria-label={`${counts.done ?? 0} / ${total} hazır`}><i style={part("done")} /><i className="run" style={part("running")} /><i className="fail" style={part("failed")} /></div>;
}

/** Engine choices; what is not installed stays visible but cannot be picked. */
export function EngineSelect({ value, onChange, label = "Model" }: { value: string; onChange(value: string): void; label?: string }) {
  const { state } = useApp();
  const known = state.engines as Dict[], current = known.find((item) => item.id === value);
  return (
    <Select label={label} value={value} onChange={onChange} hint={current && current.status !== "REAL_MODEL_PASS" ? current.status_label : undefined}
      options={known.filter((item) => item.role !== "duplicate").map((item) => [item.id, item.runnable ? item.label : `${item.label} (kurulu değil)`, !item.runnable])} />
  );
}
export function VoiceSelect({ value, onChange, voices, label = "Ses", none = "Ses seçin" }: { value: string; onChange(value: string): void; voices: Dict[]; label?: string; none?: string }) {
  return <Select label={label} value={value} onChange={onChange} options={[["", none], ...voices.map((item) => [item.key, item.kind === "design" ? `${item.name} (tasarım)` : item.name] as [string, string])]} />;
}
export function LanguageSelect({ value, onChange, label = "Dil", engine, inherit }: { value: string; onChange(value: string): void; label?: string; engine?: string; inherit?: string }) {
  const { state } = useApp();
  const allowed: string[] = state.engines.find((item: Dict) => item.id === engine)?.languages ?? Object.keys(state.languages);
  return <Select label={label} value={value} onChange={onChange} options={[...(inherit ? [["", inherit] as [string, string]] : []), ...Object.entries(state.languages as Record<string, string>).map(([key, name]) => [key, name, !allowed.includes(key)] as [string, string, boolean])]} />;
}
export function FileButton({ label, accept, onFile, disabled, main }: { label: string; accept: string; onFile(file: File): void; disabled?: boolean; main?: boolean }) {
  const input = useRef<HTMLInputElement>(null);
  return (
    <>
      <button type="button" className={main ? "btn main" : "btn"} disabled={disabled} onClick={() => input.current?.click()}>{t(label)}</button>
      <input ref={input} type="file" accept={accept} hidden onChange={(e) => { const file = e.target.files?.[0]; e.target.value = ""; if (file) onFile(file); }} />
    </>
  );
}
/** A finished file: opened in Explorer by the desktop app, downloaded in a browser. */
export function Finished({ name, ticket }: { name: string; ticket: string | null }) {
  const { notify } = useApp();
  if (!ticket) return <span>{name}</span>;
  return window.voxforge
    ? <button type="button" className="btn" onClick={() => window.voxforge!.reveal(ticket).catch((e) => notify(String(e.message ?? e), true))}>{name} dosyasını göster</button>
    : <a className="btn" href={mediaUrl(ticket, true)}>{name} dosyasını indir</a>;
}
export function PickBar({ total, picked, onAll, children }: { total: number; picked: number; onAll(on: boolean): void; children: ReactNode }) {
  return <div className="row" style={{ marginBottom: 10 }}><Check label={picked ? `${picked} satır seçili` : `Tümünü seç (${total})`} checked={picked > 0 && picked === total} onChange={onAll} />{children}</div>;
}
export const pairs = (value: Dict) => Object.entries(value) as [string, string][];

/* ---- project steps: one band, filled as far as the work really is ------------------------------- */
export interface Step { key: string; label: string; share: number; note: string; warn?: boolean }
export function Steps({ base, now, items }: { base: string; now: string; items: Step[] }) {
  return (
    <nav className="steps" aria-label="Proje adımları">
      <ol>{items.map((step, i) => (
        <li key={step.key} className={step.share >= 1 ? "full" : undefined}>
          <a href={`#/${base}/${step.key}`} aria-current={step.key === now ? "step" : undefined}>
            <b>{i + 1}. {t(step.label)}</b><span className={step.warn ? "warn" : undefined}>{step.note}</span>
            <i aria-hidden="true"><i style={{ width: `${Math.min(1, Math.max(0, step.share)) * 100}%` }} /></i>
          </a>
        </li>))}</ol>
    </nav>
  );
}

/** Long lists mount block by block as they come near the window. */
export function Lazy<T>({ items, size = 40, height, render }: { items: T[]; size?: number; height: number; render(item: T, index: number): ReactNode }) {
  const blocks = [];
  for (let from = 0; from < items.length; from += size) blocks.push(<Block key={from} start={from < size} height={Math.min(size, items.length - from) * height}>{() => items.slice(from, from + size).map((item, i) => render(item, from + i))}</Block>);
  return <>{blocks}</>;
}
function Block({ start, height, children }: { start: boolean; height: number; children(): ReactNode }) {
  const box = useRef<HTMLDivElement>(null), [near, setNear] = useState(start);
  useEffect(() => {
    if (near || !box.current) return;
    const watch = new IntersectionObserver((seen) => { if (seen.some((item) => item.isIntersecting)) setNear(true); }, { rootMargin: "900px" });
    watch.observe(box.current);
    return () => watch.disconnect();
  }, [near]);
  return <div ref={box} className="block" style={near ? undefined : { height }}>{near && children()}</div>;
}

/** The rhythm of a sentence drawn from its own letters: vowels stand, consonants lean, commas breathe. Not a sound. */
export function Rhythm({ text }: { text: string }) {
  const bars = [...text.slice(0, 260)].map((char) => (/[aeıioöuüâîû]/i.test(char) ? 1 : /[.!?…]/.test(char) ? -3 : /[,;:]/.test(char) ? -2 : /\s/.test(char) ? -1 : /\p{L}|\d/u.test(char) ? 0.42 : 0.2));
  let x = 0;
  const path = bars.map((bar, i) => { if (bar < 0) { x += -bar * 5; return ""; } const tall = bar * (30 + 12 * Math.sin(i * 1.7)); x += 4; return `M${x} ${24 - tall / 2}v${tall}`; }).join("");
  return <svg className="rhythm" viewBox={`0 0 ${Math.max(420, x + 6)} 48`} preserveAspectRatio="xMinYMid meet" aria-hidden="true"><path d={path} /></svg>;
}

export const TONES: Record<string, [string, string]> = { // durum: [renk, simge]
  failed: ["bad", "M4 4l8 8M12 4l-8 8"], missing: ["muted", "M8 3a5 5 0 100 10A5 5 0 008 3"], working: ["warn", "M5 2h6L5 14h6z"], stale: ["warn", "M13 8a5 5 0 11-1.500-3.500M12 2v3H9"], problem: ["bad", "M8 2v7M8 12.500v.5"], suspect: ["warn", "M5.500 6a2.500 2.500 0 113.500 2.300c-.8.4-1 .9-1 1.700M8 12.700v.3"],
  unchecked: ["info", "M3 8h10"], mock: ["test", "M3 4h10M8 4v9"], ok: ["info", "M3 8.500l3 3 7-7"], accepted: ["good", "M2 8.500l3 3 5-6M8 11.500l5.500-6"],
};
export function Mark({ state }: { state: string }) {
  return <svg className={`icon ${TONES[state]?.[0] ?? "muted"}`} viewBox="0 0 16 16" aria-hidden="true"><path d={TONES[state]?.[1] ?? ""} /></svg>;
}

/** 1–5 as radio buttons, so arrow keys and screen readers work without extra code. */
export function Rate({ name, label, value, onChange }: { name: string; label: string; value?: number; onChange(value: number): void }) {
  return (
    <fieldset className="rate"><legend>{label}</legend>
      {[1, 2, 3, 4, 5].map((n) => <label key={n}><input type="radio" name={name} checked={value === n} onChange={() => onChange(n)} /><span>{n}</span></label>)}
    </fieldset>
  );
}

/** Asks for a folder with the system window; in a browser the path is typed. */
export function FolderPick({ label, value, onPick, disabled }: { label: string; value: string; onPick(folder: string): void; disabled?: boolean }) {
  const [typed, setTyped] = useState(value);
  useEffect(() => setTyped(value), [value]);
  return window.voxforge
    ? <div className="row"><button type="button" className="btn" disabled={disabled} onClick={async () => { const chosen = await window.voxforge!.chooseFolder(label); if (chosen) onPick(chosen); }}>{label}</button><span className="muted path">{value || "Henüz seçilmedi"}</span></div>
    : <div className="row end"><Field label={label}><input value={typed} onChange={(e) => setTyped(e.target.value)} /></Field><button type="button" className="btn" disabled={disabled || !typed.trim() || typed === value} onClick={() => onPick(typed)}>Klasörü kaydet</button></div>;
}
export const seconds = (value: number | null | undefined, none = "ölçülmedi") => (value === null || value === undefined ? none : clock(value));
