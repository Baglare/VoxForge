import { useEffect, useRef, useState } from "react";
import { api, clock, form, task, type Dict } from "./api";
import { Check, Field, FileButton, LanguageSelect, Loading, pairs, player, Problem, Select, Strip, useAction, useApp, useView } from "./ui";

/** 16-bit mono WAV of what the microphone gave; nothing is filtered on the way. */
function wav(parts: Float32Array[], rate: number): File {
  const size = parts.reduce((sum, part) => sum + part.length, 0), data = new DataView(new ArrayBuffer(44 + size * 2)), text = (at: number, value: string) => [...value].forEach((char, i) => data.setUint8(at + i, char.charCodeAt(0)));
  text(0, "RIFF"); data.setUint32(4, 36 + size * 2, true); text(8, "WAVEfmt "); data.setUint32(16, 16, true); data.setUint16(20, 1, true); data.setUint16(22, 1, true);
  data.setUint32(24, rate, true); data.setUint32(28, rate * 2, true); data.setUint16(32, 2, true); data.setUint16(34, 16, true); text(36, "data"); data.setUint32(40, size * 2, true);
  let at = 44;
  for (const part of parts) for (const value of part) { data.setInt16(at, Math.max(-1, Math.min(1, value)) * 32767, true); at += 2; }
  return new File([data.buffer as ArrayBuffer], "kayit.wav", { type: "audio/wav" });
}

const LONGEST = 180;
interface Live { stop(): void; parts: Float32Array[]; rate: number }

/** The microphone opens with the button and closes with it. Nothing listens in between. */
function Microphone({ script, onDone, disabled, waiting }: { script: string; onDone(file: File): void; disabled: boolean; waiting: boolean }) {
  const { notify } = useApp(), [on, setOn] = useState(false), [level, setLevel] = useState({ peak: 0, rms: 0, clipped: 0, time: 0, quiet: 0 }), live = useRef<Live | null>(null), finish = useRef(onDone), gone = useRef(false);
  finish.current = onDone;
  const end = (keep: boolean) => { const now = live.current; live.current = null; if (!now) return; now.stop(); setOn(false); if (keep && now.parts.length) finish.current(wav(now.parts, now.rate)); };
  useEffect(() => { gone.current = false; return () => { gone.current = true; end(false); }; }, []);
  const start = async () => {
    let close = () => {};
    try {
      await window.voxforge?.microphone(true);
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false, channelCount: 1 } });
      close = () => stream.getTracks().forEach((track) => track.stop());
      await window.voxforge?.microphone(false); // izin yalnız bu açılış içindi
      const context = new AudioContext(), parts: Float32Array[] = [];
      const mute = close;
      close = () => { mute(); void context.close(); };
      if (gone.current) return close(); // izin beklenirken sayfadan çıkıldı
      await context.audioWorklet.addModule(new URL("recorder.js", document.baseURI).href);
      if (gone.current) return close();
      const node = new AudioWorkletNode(context, "vox-recorder"), held = { peak: 0, clipped: 0, samples: 0, shown: 0, sum: 0, count: 0, quiet: 0 };
      node.port.onmessage = ({ data }: MessageEvent<Float32Array>) => {
        parts.push(data);
        for (const value of data) { const size = Math.abs(value); held.peak = Math.max(held.peak, size); held.sum += value * value; held.count++; if (size >= 0.999) held.clipped++; }
        held.samples += data.length;
        if (held.samples - held.shown > context.sampleRate / 15) {
          const rms = Math.sqrt(held.sum / held.count);
          held.quiet = rms < 0.004 ? held.quiet + (held.samples - held.shown) / context.sampleRate : 0;
          setLevel({ peak: held.peak, rms, clipped: held.clipped, time: held.samples / context.sampleRate, quiet: held.quiet });
          Object.assign(held, { shown: held.samples, peak: 0, sum: 0, count: 0 });
          if (held.samples / context.sampleRate >= LONGEST) end(true);
        }
      };
      context.createMediaStreamSource(stream).connect(node);
      live.current = { parts, rate: context.sampleRate, stop: close };
      player.audio.pause();
      setLevel({ peak: 0, rms: 0, clipped: 0, time: 0, quiet: 0 });
      setOn(true);
    } catch (problem) {
      close();
      await window.voxforge?.microphone(false);
      const name = (problem as Error).name;
      notify(name === "NotAllowedError" ? "Mikrofon izni verilmedi. Windows'un mikrofon gizlilik ayarını denetleyin veya hazır bir WAV seçin." : name === "NotFoundError" ? "Bağlı mikrofon bulunamadı. Hazır bir WAV seçebilirsiniz." : `Kayıt açılamadı: ${(problem as Error).message}`, true);
    }
  };
  const db = (value: number) => (value > 0 ? 20 * Math.log10(value) : -90), full = (value: number) => `${Math.max(0, Math.min(100, ((db(value) + 60) / 60) * 100))}%`;
  const advice = level.clipped && (on || waiting) ? ["bad", "Ses patlıyor. Mikrofondan uzaklaşın veya kazancı düşürün."] : on && level.time > 1 && level.quiet > 2.5 ? ["warn", "Ses gelmiyor gibi. Doğru mikrofon seçili mi?"] : on && db(level.peak) > -6 ? ["warn", "Biraz yüksek; tepe −6 dB altında kalsın."] : ["muted", on ? "Düzey uygun." : "Kayıt düğmesine basana kadar mikrofon kapalıdır."];
  return (
    <div className={on ? "mic on" : "mic"}>
      {script && <p className="spoken script-text">{script}</p>}
      <div className="row"><button type="button" className={on ? "btn danger" : "btn main"} disabled={disabled} onClick={() => (on ? end(true) : void start())}>{on ? "Kaydı bitir" : "Kaydı başlat"}</button>{on && <button type="button" className="btn quiet" onClick={() => end(false)}>Vazgeç</button>}<b aria-live="off">{on ? clock(level.time) : ""}</b></div>
      <div className="level" role="meter" aria-label="Mikrofon düzeyi" aria-valuemin={-60} aria-valuemax={0} aria-valuenow={Math.round(Math.max(-60, db(level.peak)))}><i style={{ width: on ? full(level.rms) : 0 }} />{on && <b style={{ left: full(level.peak) }} />}</div>
      <p className={advice[0]} role="status">{advice[1]}</p>
    </div>
  );
}

export function RecordingStudio({ characters, reload: libraryReload }: { characters: Dict[]; reload(): Promise<void> }) {
  const { state } = useApp(), { view, error, reload } = useView("recordings"), { busy, run } = useAction();
  const [language, setLanguage] = useState("tr"), [script, setScript] = useState(""), [file, setFile] = useState<{ audio: File; kind: string; url: string } | null>(null), [open, setOpen] = useState("");
  const [value, setValue] = useState({ name: "", permission: "", source: "", scope: "trial", notes: "", transcript: "" }), set = (change: Partial<typeof value>) => setValue({ ...value, ...change });
  if (error && !view) return <Problem text={error} retry={reload} />;
  if (!view) return <Loading />;
  const plan = (view.plan[language] ?? []) as Dict[], chosen = plan.find((item) => item.id === script), take = (audio: File, kind: string) => { if (file) URL.revokeObjectURL(file.url); setFile({ audio, kind, url: URL.createObjectURL(audio) }); };
  return (
    <div className="split">
      <section className="stack">
        <Microphone script={chosen?.text ?? ""} disabled={busy} waiting={file?.kind === "microphone"} onDone={(audio) => take(audio, "microphone")} />
        {file && <form className="panel stack" onSubmit={(e) => { e.preventDefault(); void run(async () => { const made = await api("recordings", form({ ...value, audio: file.audio, source_kind: file.kind, language, style: chosen?.style ?? "neutral", script })); URL.revokeObjectURL(file.url); setFile(null); set({ notes: "", transcript: "" }); setOpen(made.id); await reload(); }, "Kayıt saklandı ve ölçüldü"); }}>
          <h2>Kaydı saklamadan önce dinleyin</h2><audio controls src={file.url} />
          <div className="row"><Field label="Ad"><input value={value.name} onChange={(e) => set({ name: e.target.value })} /></Field><Select label="Kimin sesi" value={value.permission} onChange={(permission) => set({ permission })} options={[["", "Seçin"], ...pairs(state.permissions.voice)]} /><Select label="Nerede kullanılabilir" value={value.scope} onChange={(scope) => set({ scope })} options={pairs(view.scopes)} /></div>
          {value.permission && value.permission !== "own" && <Field label="İznin veya lisansın kaydı"><input value={value.source} onChange={(e) => set({ source: e.target.value })} /></Field>}
          {!chosen && <Field label="Söylenen metin" hint="Yazarsanız metinli kopyalamada kullanılabilir."><textarea className="spoken" value={value.transcript} onChange={(e) => set({ transcript: e.target.value })} /></Field>}
          <Field label="Not"><input value={value.notes} placeholder="Mikrofon, oda, ruh hâli" onChange={(e) => set({ notes: e.target.value })} /></Field>
          <div className="row"><button className="btn main" disabled={busy || !value.name.trim() || !value.permission}>{busy ? "Ölçülüyor…" : "Kaydı sakla"}</button><button type="button" className="btn quiet" onClick={() => { URL.revokeObjectURL(file.url); setFile(null); }}>Sil ve yeniden kaydet</button></div>
        </form>}
        <h2>Kayıtlar</h2>
        {view.items.map((card: Dict) => <Card key={card.id} card={card} view={view} characters={characters} open={open === card.id} toggle={() => setOpen(open === card.id ? "" : card.id)} reload={async () => { await reload(); await libraryReload(); }} />)}
        {!view.items.length && <p className="muted">Henüz kayıt yok.</p>}
      </section>
      <aside className="panel stack">
        <h2>Ne okuyayım?</h2>
        <LanguageSelect value={language} onChange={(code) => { setLanguage(code); setScript(""); }} />
        <div className="stack" style={{ gap: 4 }}>{plan.map((item) => <button key={item.id} type="button" className="btn pick-text" aria-pressed={script === item.id} onClick={() => setScript(script === item.id ? "" : item.id)}><span>{item.title}, {item.style_label.toLocaleLowerCase("tr")}</span><span>{item.recordings ? `${item.recordings} kayıt` : "Kayıt yok"}</span></button>)}{!plan.length && <p className="muted">Bu dilde hazır okuma metni yok.</p>}</div>
        <p className="muted">Sessiz bir odada, mikrofona bir karış uzaktan, doğal hızınızla okuyun. 15–30 saniye yeterlidir.</p>
        <FileButton label="Hazır kayıt dosyası seç" accept=".wav,.mp3,.flac,.m4a,.ogg" disabled={busy} onFile={(audio) => { take(audio, "file"); set({ name: value.name || audio.name.replace(/\.\w+$/, "") }); }} />
      </aside>
    </div>
  );
}

const TONE: Record<string, string> = { good: "good", care: "warn", bad: "bad" };
const FACTS: [string, string, string][] = [["speech_seconds", "Konuşma", " sn"], ["snr_db", "Sinyal, gürültü farkı", " dB"], ["noise_dbfs", "Gürültü tabanı", " dBFS"], ["true_peak_dbtp", "Tepe", " dBTP"], ["lufs", "Düzey", " LUFS"], ["dynamic_db", "Dinamik", " dB"], ["bandwidth_hz", "Bant genişliği", " Hz"], ["decay_ms", "Yankı sönümü", " ms"], ["longest_silence", "En uzun sessizlik", " sn"], ["clipped_samples", "Patlayan örnek", ""]];

function Facts({ now, before }: { now: Dict; before?: Dict }) {
  const show = (m: Dict, key: string, unit: string) => (m[key] === null || m[key] === undefined ? "ölçülemedi" : `${Number(m[key]).toLocaleString("tr")}${unit}`);
  return <dl className="facts">{FACTS.map(([key, label, unit]) => <div key={key} style={{ display: "contents" }}><dt>{label}</dt><dd>{before && before[key] !== now[key] ? `${show(before, key, unit)} → ` : ""}{show(now, key, unit)}</dd></div>)}</dl>;
}

/** What the measurements of a reference mean, shared by raw recordings and library voices. */
export function Inspection({ report }: { report: Dict }) {
  const { settings } = useApp();
  return (
    <div className="stack" style={{ gap: 6 }}>
      <p className={TONE[report.level]}><b>{report.label}</b></p>
      {report.findings.map((f: Dict) => <p key={f.code}><span className={TONE[f.level]}>{f.text}</span>{f.estimate && <span className="muted"> (tahmin)</span>} <span className="muted">{f.advice}</span></p>)}
      {!report.findings.length && <p className="muted">Teknik bir sorun ölçülmedi.</p>}
      <details open={settings.pro}><summary>Ölçümler</summary><Facts now={report.metrics} /></details>
      <p className="muted">{report.note}</p>
    </div>
  );
}

function Card({ card, view, characters, open, toggle, reload }: { card: Dict; view: Dict; characters: Dict[]; open: boolean; toggle(): void; reload(): Promise<void> }) {
  const { state } = useApp(), { busy, run } = useAction(), [steps, setSteps] = useState<string[]>(["trim"]), [target, setTarget] = useState(""), [same, setSame] = useState<Record<string, number | null>>({}), [sure, setSure] = useState(false);
  const act = (body: Dict, done: string) => run(async () => { const made = await api(`recordings/${card.id}`, body); await reload(); return made; }, done);
  const hand = (length: number, version?: string) => <div className="row end"><Select label="Karaktere ses sürümü olarak ver" value={target} onChange={setTarget} options={[["", characters.length ? "Karakter seçin" : "Önce karakter açın"], ...characters.map((c) => [c.id, c.name] as [string, string])]} /><button type="button" className="btn" disabled={busy || !target} onClick={() => act({ action: "character", card: target, version }, "Karaktere ses sürümü eklendi")}>Karaktere ekle</button><button type="button" className="btn" disabled={busy || length < 15} onClick={() => act({ action: "library", version, name: card.name }, "Ses kütüphanesine eklendi")}>Kütüphaneye ekle</button>{length < 15 && <span className="muted">Kütüphane en az 15 sn ses ister; karaktere ekleyebilirsiniz.</span>}</div>;
  return (
    <Strip ticket={card.audio} text={card.name} who={state.languages[card.language]} color="var(--v0)" open={open}
      info={<><span>{state.styles[card.style]}</span><span>{clock(card.seconds)}</span><span>{state.permissions.voice[card.permission]}</span><span>{view.scopes[card.scope]}</span></>}
      side={<><span className={TONE[card.inspection.level]}>{card.inspection.label}</span><button type="button" className="btn quiet" aria-expanded={open} onClick={toggle}>{open ? "Kapat" : "İncele"}</button></>}>
      <div className="stack">
        <h3>Ham kayıt</h3><p className="muted">Bu dosya hiç değişmez. Kesit ve temizleme ayrı sürüm olur.</p>
        <Inspection report={card.inspection} />
        {hand(card.seconds)}
        <h3>Uygun kesitler</h3>
        {card.inspection.cuts.map((cut: Dict) => <div key={cut.start_ms} className="row line"><p className="grow">{clock(cut.start_ms / 1000)} ile {clock(cut.end_ms / 1000)} arası, {clock(cut.seconds)} <span className="muted">{cut.delivery}</span>{cut.level !== "good" && <span className={TONE[cut.level]}> {cut.level === "bad" ? "ses patlıyor" : "gürültü belirgin"}</span>}</p><button type="button" className="btn quiet" onClick={() => player.toggle({ ticket: card.audio, text: card.name, who: "Kesit" }, cut.start_ms / 1000 / card.seconds)}>Buradan dinle</button><button type="button" className="btn" disabled={busy} onClick={() => act({ action: "cut", start_ms: cut.start_ms, end_ms: cut.end_ms }, "Kesit ayrı sürüm oldu")}>Ayrı sürüm yap</button></div>)}
        {card.inspection.cut_note && <p className="muted">{card.inspection.cut_note}</p>}
        <fieldset className="plain"><legend>Temizlenmiş sürüm</legend>{pairs(view.steps).map(([key, label]) => <Check key={key} label={label} checked={steps.includes(key)} onChange={(on) => setSteps(on ? [...steps, key] : steps.filter((x) => x !== key))} />)}<div><button type="button" className="btn" disabled={busy || !steps.length} onClick={() => act({ action: "clean", steps }, "Temizlenmiş sürüm hazır")}>Temizlenmiş sürüm yap</button></div><p className="muted">Filtre kötü kaydı iyi yapmaz ve sesin kimliğini değiştirebilir. Hamıyla karşılaştırıp dinleyin.</p></fieldset>
        {card.versions.map((version: Dict) => (
          <div key={version.id} className="panel stack">
            <Strip ticket={version.audio} text={version.kind === "cut" ? `Kesit: ${clock(version.details.start_ms / 1000)} ile ${clock(version.details.end_ms / 1000)} arası` : `Temizlenmiş: ${version.details.steps.map((s: string) => view.steps[s]).join(", ")}`} who={card.name} info={<span>{clock(version.seconds)}</span>} />
            {version.details.identity_risk && <p className={version.details.colour_change_db > 1.5 ? "warn" : "muted"}>{version.details.identity_risk}</p>}
            <details><summary>Önce ve sonra</summary><Facts before={card.inspection.metrics} now={version.details.after} /></details>
            <div className="row"><button type="button" className="btn quiet" disabled={busy} onClick={() => run(async () => { const made = await task(await api(`recordings/${card.id}`, { action: "identity", version: version.id })); setSame({ ...same, [version.id]: made.similarity ?? null }); })}>{busy ? "Ölçülüyor…" : "Kimlik benzerliğini ölç"}</button>{version.id in same && <span className="muted">{same[version.id] === null ? "Ölçülemedi." : `Ham kayda benzerlik ${same[version.id]!.toFixed(2).replace(".", ",")} (1 aynı ses). Son kararı kulağınız versin.`}</span>}</div>
            {hand(version.seconds, version.id)}
          </div>
        ))}
        <div className="row">{sure ? <><span className="warn">Kayıt listeden kalkar, dosyası arşivde kalır.</span><button type="button" className="btn danger" disabled={busy} onClick={() => act({ action: "archive" }, "Kayıt arşivlendi")}>Evet, arşivle</button><button type="button" className="btn quiet" onClick={() => setSure(false)}>Vazgeç</button></> : <button type="button" className="btn quiet danger" onClick={() => setSure(true)}>Kaydı arşivle</button>}</div>
      </div>
    </Strip>
  );
}
