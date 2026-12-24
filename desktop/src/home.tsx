import { useState } from "react";
import { api, clock, STATES, task, type Dict } from "./api";
import { EngineSelect, Empty, Field, go, Head, LanguageSelect, Loading, Meter, Problem, Quality, Select, State, Strip, useAction, useApp, useView, VoiceSelect } from "./ui";

export const KINDS: Record<string, [string, string]> = { book: ["Kitap", "kitap"], game: ["Oyun sesleri", "oyun"], dub: ["Dublaj", "kitap"], broken: ["Açılamıyor", "kitap"] };

export function ProjectRow({ item }: { item: Dict }) {
  const { state } = useApp(), [kind, page] = KINDS[item.kind] ?? KINDS.book!;
  const engine = state.engines.find((e: Dict) => e.id === item.engine)?.label ?? item.engine;
  return (
    <a className="project" href={item.kind === "broken" ? undefined : `#/${page}/${encodeURIComponent(item.slug)}`}>
      <b>{item.name}</b>
      <span className={item.running ? "warn" : "muted"}>{item.running ? "Üretiliyor" : `${item.counts.done ?? 0} / ${item.total} satır`}</span>
      <span className={item.error ? "bad" : "muted"}>{item.error ?? `${kind}, ${engine}${item.duration_s ? `, ${clock(item.duration_s)} ses` : ""}`}</span>
      <Meter counts={item.counts} total={item.total} />
    </a>
  );
}

export function Home() {
  const { state } = useApp(), projects = useView<Dict[]>("projects", (list) => list.some((item) => item.running));
  const [text, setText] = useState("");
  const main = state.engines.find((item: Dict) => item.id === state.default_engine);
  const start = () => { sessionStorage.setItem("voxforge-text", text); go("hizli"); };
  return (
    <>
      <form className="prompt" onSubmit={(e) => { e.preventDefault(); start(); }}>
        <label htmlFor="soz">Ne söylensin?</label>
        <textarea id="soz" value={text} onChange={(e) => setText(e.target.value)} placeholder="Liman bu gece fazla sessiz. Kimse adını söylemiyor." onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) start(); }} />
        <div className="row" style={{ marginTop: 14 }}><button className="btn main" disabled={!text.trim()}>Ses ve motor seç</button><span className="muted">Ctrl+Enter ile devam edin</span></div>
      </form>
      <div className="split">
        <section>
          <h2>Son projeler</h2>
          {projects.error ? <Problem text={projects.error} retry={projects.reload} /> : !projects.view ? <Loading /> : projects.view.length ? projects.view.slice(0, 8).map((item) => <ProjectRow key={item.slug} item={item} />)
            : <p className="muted" style={{ marginTop: 10 }}>Henüz proje yok. Sağdaki işlerden biriyle başlayın.</p>}
        </section>
        <aside className="stack">
          <h2>Yeni iş</h2>
          <a className="btn" href="#/oyun">Oyun repliklerini içe aktar</a>
          <a className="btn" href="#/kitap">Kitap veya metin aç</a>
          <a className="btn" href="#/kitap/yeni-dublaj">Altyazıdan dublaj hazırla</a>
          <h2 style={{ marginTop: 14 }}>Ses motoru</h2>
          <p>{main?.label}: <span className={main?.runnable ? "good" : "warn"}>{main?.status_label}</span></p>
          {!main?.runnable && <p className="muted">Model olmadan da çalışabilirsiniz: Deneme sesi (TEST) akışı baştan sona gösterir, gerçek konuşma üretmez.</p>}
          <a href="#/modeller">Modelleri yönet</a>
        </aside>
      </div>
    </>
  );
}

export function Quick() {
  const { state, settings } = useApp(), voices = useView("voices"), history = useView<Dict[]>("quick"), { busy, run } = useAction();
  const [text, setText] = useState(() => sessionStorage.getItem("voxforge-text") ?? "");
  const [engine, setEngine] = useState(state.engines.find((e: Dict) => e.id === state.default_engine)?.runnable ? state.default_engine : "mock");
  const [voice, setVoice] = useState(""), [language, setLanguage] = useState("tr"), [preset, setPreset] = useState("normal"), [open, setOpen] = useState("");
  const [pro, setPro] = useState({ seed: "", cfg: 2, steps: 10, style: "", sentence_pause: 0.45, paragraph_pause: 0.85 }), [own, setOwn] = useState(false);
  const spec = state.engines.find((item: Dict) => item.id === engine);
  const ready = text.trim() && (voice || !spec?.needs_reference);
  const produce = () => run(async () => {
    sessionStorage.setItem("voxforge-text", text);
    const { seed, ...controls } = pro;
    const record = await task(await api("quick", { text, engine, language, voice, preset: spec.presets && !own ? preset : null, controls: spec.presets && own ? controls : null, seed: settings.pro ? seed : "" }));
    await history.reload();
    setOpen(record.id);
  }, "Ses hazır");
  return (
    <>
      <Head title="Hızlı ses" text="Tek metni dinlemek ve ayar denemek için. Uzun işler için kitap veya oyun projesi açın." />
      <div className="split">
        <section className="stack">
          <Field label="Söylenecek metin"><textarea className="spoken" style={{ minHeight: 150, fontSize: "1.15rem" }} value={text} lang={language} onChange={(e) => setText(e.target.value)} /></Field>
          <div className="row"><button className="btn main" type="button" disabled={!ready || busy} onClick={produce}>{busy ? "Üretiliyor…" : "Seslendir"}</button><span className="muted">{text.length.toLocaleString("tr")} karakter{!voice && spec?.needs_reference ? ". Önce bir ses seçin." : ""}</span></div>
          <h2 style={{ marginTop: 12 }}>Üretilenler</h2>
          {history.error && <Problem text={history.error} retry={history.reload} />}
          <div>{history.view?.map((item) => (
            <Strip key={item.id} ticket={item.audio} text={item.text} who={item.mock ? "TEST" : item.label} color={item.mock ? "var(--ember)" : "var(--v0)"} marks={item.quality?.marks} open={open === item.id} lang={item.language}
              info={<><span>{clock(item.timing?.audio_seconds)}</span>{item.profile && <span>{item.profile}</span>}</>}
              side={<><Quality report={item.quality} /><button type="button" className="btn quiet" aria-expanded={open === item.id} onClick={() => setOpen(open === item.id ? "" : item.id)}>Ayrıntı</button></>}>
              <div className="stack">
                <Quality report={item.quality} full />
                <div className="row">
                  {!item.mock && <button type="button" className="btn" disabled={busy} onClick={() => run(async () => { await task(await api(`quick/${item.id}/check`, {})); await history.reload(); }, "Denetim bitti")}>Sesi denetle</button>}
                  <button type="button" className="btn" onClick={() => { setText(item.text); setLanguage(item.language ?? "tr"); scrollTo(0, 0); }}>Metni yeniden kullan</button>
                </div>
                {settings.pro && <dl className="facts"><dt>Tohum</dt><dd>{item.seed ?? "motor seçti"}</dd><dt>Üretim</dt><dd>{clock(item.timing?.generation_seconds)}{item.timing?.rtf ? `, RTF ${Number(item.timing.rtf).toFixed(2)}` : ""}</dd><dt>Cihaz</dt><dd>{item.device}</dd></dl>}
              </div>
            </Strip>
          ))}</div>
          {history.view?.length === 0 && <p className="muted">İlk üretiminiz burada görünecek.</p>}
        </section>
        <aside className="panel stack">
          <EngineSelect value={engine} onChange={(next) => { setEngine(next); const langs = state.engines.find((e: Dict) => e.id === next)?.languages ?? []; if (!langs.includes(language)) setLanguage(langs[0] ?? "tr"); }} />
          {engine === "mock" ? <p className="warn">Bu bir test sesidir. Konuşma değil, bip üretir.</p> : <VoiceSelect value={voice} onChange={setVoice} voices={voices.view?.voices ?? []} />}
          <LanguageSelect value={language} onChange={setLanguage} engine={engine} />
          {spec?.presets && !own && <Select label="Anlatım" value={preset} onChange={setPreset} options={state.presets.map((p: Dict) => [p.key, p.name])} />}
          {settings.pro && (
            <details open={own}>
              <summary onClick={(e) => { if (!spec?.presets) e.preventDefault(); }}>Uzman ayarları</summary>
              <div className="stack">
                <Field label="Tohum" hint="Boş bırakırsanız varsayılan kullanılır"><input inputMode="numeric" value={pro.seed} onChange={(e) => setPro({ ...pro, seed: e.target.value.replace(/\D/g, "") })} /></Field>
                <label className="check"><input type="checkbox" checked={own} disabled={!spec?.presets} onChange={(e) => setOwn(e.target.checked)} />VoxCPM2 değerlerini elle ver</label>
                {own && spec?.presets && <>
                  <div className="row"><Field label="CFG"><input type="number" min={1} max={3} step={0.1} value={pro.cfg} onChange={(e) => setPro({ ...pro, cfg: Number(e.target.value) })} /></Field><Field label="Adım"><input type="number" min={4} max={30} value={pro.steps} onChange={(e) => setPro({ ...pro, steps: Number(e.target.value) })} /></Field></div>
                  <div className="row"><Field label="Cümle arası (sn)"><input type="number" min={0} max={3} step={0.05} value={pro.sentence_pause} onChange={(e) => setPro({ ...pro, sentence_pause: Number(e.target.value) })} /></Field><Field label="Paragraf arası (sn)"><input type="number" min={0} max={5} step={0.05} value={pro.paragraph_pause} onChange={(e) => setPro({ ...pro, paragraph_pause: Number(e.target.value) })} /></Field></div>
                  <Field label="Stil yönergesi" hint="Deneysel. Ses kimliğini bozabilir."><input value={pro.style} onChange={(e) => setPro({ ...pro, style: e.target.value })} /></Field>
                </>}
              </div>
            </details>
          )}
        </aside>
      </div>
    </>
  );
}

/** Segment list shared by books: text, voice, language, takes. */
export function SegmentStrip({ slug, item, voices, names, picked, onPick, open, onOpen, reload, engine }: { slug: string; item: Dict; voices: Dict[]; names: (string | null)[]; picked: boolean; onPick(on: boolean): void; open: boolean; onOpen(): void; reload(): Promise<void>; engine: string }) {
  const { settings } = useApp(), voice = voices.find((v) => v.key === item.voice_id);
  return (
    <Strip ticket={item.audio} text={item.source_text} who={voice?.name ?? "Anlatıcı"} picked={picked} onPick={onPick} open={open} lang={item.language}
      color={`var(--v${Math.max(0, names.indexOf(item.voice_id)) % 8})`}
      info={<><span>{item.ord + 1}</span><span>{clock(item.duration_s)}</span>{settings.pro && item.spoken_text !== item.source_text && <span>Okunuş farklı</span>}</>}
      side={<><State state={item.state} error={item.error} /><button type="button" className="btn quiet" aria-expanded={open} onClick={onOpen}>{open ? "Kapat" : "Düzenle"}</button></>}>
      <SegmentPanel slug={slug} item={item} reload={reload} engine={engine} />
    </Strip>
  );
}

export function SegmentPanel({ slug, item, reload, engine }: { slug: string; item: Dict; reload(): Promise<void>; engine: string }) {
  const { settings } = useApp(), { busy, run } = useAction();
  const takes = useView(`projects/${slug}/segments/${item.id}/takes`, (view) => ["queued", "running"].includes(view.job?.status) || ["queued", "running"].includes(view.state));
  const [source, setSource] = useState(item.source_text as string), [spoken, setSpoken] = useState(item.spoken_text as string);
  const change = (changes: Dict, done: string) => run(async () => { await api(`projects/${slug}/segments`, { segments: [item.id], changes }); await reload(); await takes.reload(); }, done);
  const act = (body: Dict, done: string) => run(async () => { const view = await api(`projects/${slug}/segments/${item.id}/takes`, { cache_key: takes.view!.cache_key, ...body }); if (view.id) await task(view); await reload(); await takes.reload(); }, done);
  return (
    <div className="split">
      <div className="stack">
        <Field label="Metin"><textarea className="spoken" value={source} onChange={(e) => setSource(e.target.value)} /></Field>
        {settings.pro && <Field label="Okunuş" hint="Motorun gördüğü yazım. Metin aynı kalır."><textarea className="spoken" value={spoken} onChange={(e) => setSpoken(e.target.value)} /></Field>}
        <div className="row">
          <button type="button" className="btn" disabled={busy || (source === item.source_text && spoken === item.spoken_text)} onClick={() => change(source !== item.source_text ? { source } : { spoken }, "Metin kaydedildi")}>Metni kaydet</button>
          <button type="button" className="btn main" disabled={busy || item.state === "done"} onClick={() => run(async () => { await api(`projects/${slug}/run`, { action: "start", segments: [item.id] }); await reload(); })}>Bu satırı üret</button>
        </div>
        {item.error && <p className="bad">{item.error}</p>}
      </div>
      <div className="stack">
        <LanguageSelect value={item.language ?? ""} onChange={(language) => change({ language }, "Dil değişti")} engine={engine} label="Bu satırın dili" />
        <h3>Kayıtlar</h3>
        {takes.view?.takes.map((take: Dict, i: number) => (
          <div key={take.id} className="stack" style={{ gap: 4 }}>
            <Strip ticket={take.audio} text={`Kayıt ${i + 1}`} marks={take.quality?.marks} color={take.id === item.selected_take ? "var(--moss)" : undefined}
              info={take.id === item.selected_take && item.state === "done" ? <span className="good">Kullanılan</span> : null}
              side={<>{take.id !== item.selected_take && <button type="button" className="btn quiet" disabled={busy} onClick={() => act({ action: "choose", take: take.id }, "Kayıt değişti")}>Bunu kullan</button>}<button type="button" className="btn quiet" disabled={busy} onClick={() => act({ action: "check", take: take.id }, "Denetim bitti")}>Denetle</button></>} />
            {take.quality && <Quality report={take.quality} full />}
          </div>
        ))}
        {takes.view?.job && ["queued", "running", "failed"].includes(takes.view.job.status) && <p className={takes.view.job.status === "failed" ? "bad" : "warn"}>Yeni kayıt: {STATES[takes.view.job.status]?.[0]} {takes.view.job.error}</p>}
        <div className="row">
          <button type="button" className="btn" disabled={busy || item.state !== "done"} onClick={() => act({ action: "new" }, "Yeni kayıt sıraya girdi")}>Yeni kayıt üret</button>
          <button type="button" className="btn quiet" disabled={busy || !takes.view?.can_undo} onClick={() => act({ action: "undo" }, "Önceki kayda dönüldü")}>Seçimi geri al</button>
        </div>
      </div>
    </div>
  );
}

export function NoProjects({ children }: { children: React.ReactNode }) { return <Empty title="Burada henüz proje yok">{children}</Empty>; }
