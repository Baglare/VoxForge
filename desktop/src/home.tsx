import { useState } from "react";
import { api, clock, STATES, task, type Dict } from "./api";
import { t } from "./lang";
import { Check, EngineSelect, Empty, Field, Finished, go, Head, LanguageSelect, Loading, Meter, player, Problem, Quality, Rhythm, Select, State, Strip, useAction, useApp, useView, VoiceSelect } from "./ui";

export const KINDS: Record<string, [string, string]> = { book: ["Kitap", "kitap"], game: ["Oyun sesleri", "oyun"], dub: ["Dublaj", "kitap"], upgrade: ["Eski biçim", "yukselt"], broken: ["Açılamıyor", "kitap"] };

export function ProjectRow({ item, to }: { item: Dict; to?: string }) {
  const { state } = useApp(), [kind, page] = KINDS[item.kind] ?? KINDS.book!;
  const engine = state.engines.find((e: Dict) => e.id === item.engine)?.label ?? item.engine, old = item.kind === "upgrade";
  return (
    <a className="project" href={item.kind === "broken" ? undefined : `#/${old ? page : to ?? page}/${encodeURIComponent(item.slug)}`}>
      <b>{item.name}</b>
      <span className={item.running || old ? "warn" : "muted"}>{old ? "Eski biçim, onayınızı bekliyor" : item.running ? "Üretiliyor" : `${item.counts.done ?? 0} / ${item.total} satır`}</span>
      <span className={item.error ? "bad" : "muted"}>{item.error ?? (old ? "Yedek alınarak yükseltilir; ne olacağını görmek için açın" : `${kind}, ${engine}${item.duration_s ? `, ${clock(item.duration_s)} ses` : ""}`)}</span>
      {!old && <Meter counts={item.counts} total={item.total} />}
    </a>
  );
}

const PLACEHOLDER = "Liman bu gece fazla sessiz. Kimse adını söylemiyor.";

export function Home() {
  const { state, settings, save } = useApp(), projects = useView<Dict[]>("projects", (list) => list.some((item) => item.running)), jobs = useView("jobs", (v) => v.tasks.some((x: Dict) => x.state === "running"));
  const [text, setText] = useState("");
  const main = state.engines.find((item: Dict) => item.id === state.default_engine), start = () => { sessionStorage.setItem("voxforge-text", text || PLACEHOLDER); go("hizli"); };
  const recent = jobs.view?.tasks.slice(0, 6) ?? [];
  return (
    <>
      {!settings.guide_seen && <div className="row hello"><p className="grow">İlk kez mi açıyorsunuz? Üç kısa akış, model ekleme ve test sesi ile gerçek sesin farkı rehberde.</p><a className="btn" href="#/rehber">{t("Rehberi aç")}</a><button type="button" className="btn quiet" onClick={() => save({ guide_seen: true })}>{t("Gizle")}</button></div>}
      {!main?.runnable && <p className="note row"><span className="grow">Gerçek ses modeli hazır değil: {main?.status_label}. Deneme sesiyle bütün adımları gezebilirsiniz; konuşma yerine bip üretir.</span><a className="btn" href="#/modeller">{t("Modelleri yönet")}</a></p>}
      <div className="doors">
        <form className="door say" onSubmit={(e) => { e.preventDefault(); start(); }}>
          <label htmlFor="soz">{t("Ne söylensin?")}</label>
          <Rhythm text={text || PLACEHOLDER} />
          <textarea id="soz" value={text} rows={2} onChange={(e) => setText(e.target.value)} placeholder={PLACEHOLDER} onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) start(); }} />
          <div className="row"><button className="btn main">{t("Hızlı ses oluştur")}</button><span className="muted">Ctrl+Enter</span></div>
        </form>
        <a className="door game" href="#/oyun"><svg viewBox="0 0 120 40" preserveAspectRatio="xMinYMid meet" aria-hidden="true"><path d="M2 8h34M2 20h22M2 32h40M58 8h20M58 20h46M58 32h28" /></svg><h2>{t("Oyun seslendirme projesi")}</h2><p>{t("Replik tablosundan oyuna hazır seslere.")}</p></a>
        <a className="door book" href="#/kitap"><svg viewBox="0 0 120 40" preserveAspectRatio="xMinYMid meet" aria-hidden="true"><path d="M2 4h116M2 14h108M2 24h114M2 34h60" /></svg><h2>{t("Sesli kitap ve dublaj")}</h2><p>{t("Uzun metni bölüm bölüm anlatın, altyazıyı zamanına oturtun.")}</p></a>
        <a className="door cast" href="#/sesler"><svg viewBox="0 0 120 40" preserveAspectRatio="xMinYMid meet" aria-hidden="true"><path d="M6 14v12M16 6v28M26 12v16" /><path d="M50 10v20M60 2v36M70 14v12" /><path d="M94 16v8M104 8v24M114 13v14" /></svg><h2>{t("Ses kütüphanesi")}</h2><p>{t("Kaydedin, tasarlayın, karakterlere verin.")}</p></a>
      </div>
      <div className="split">
        <section>
          <h2>{t("Son projeler")}</h2>
          {projects.error ? <Problem text={projects.error} retry={projects.reload} /> : !projects.view ? <Loading /> : projects.view.length ? projects.view.slice(0, 6).map((item) => <ProjectRow key={item.slug} item={item} />)
            : <p className="muted" style={{ marginTop: 10 }}>Henüz proje yok. Yukarıdaki kartlardan biriyle başlayın.</p>}
        </section>
        <section>
          <h2>{t("Son işler")}</h2>
          {recent.map((x: Dict) => <div key={x.id} className="done-job"><span className={x.state === "failed" ? "bad" : x.state === "running" ? "warn" : x.state === "done" ? "good" : "muted"}>{x.state === "failed" ? "Olmadı" : x.state === "running" ? "Sürüyor" : x.state === "done" ? "Bitti" : "Durdu"}</span><span>{x.label}{x.error && <span className="bad">: {x.error}</span>}</span></div>)}
          {!recent.length && <p className="muted" style={{ marginTop: 10 }}>Bu oturumda iş çalışmadı.</p>}
        </section>
      </div>
    </>
  );
}

/** Text, language, voice, model, produce, listen, keep: one column in that order. */
export function Quick() {
  const { state, settings } = useApp(), voices = useView("voices"), history = useView<Dict[]>("quick"), { busy, run } = useAction();
  const [text, setText] = useState(() => sessionStorage.getItem("voxforge-text") ?? "");
  const [engine, setEngine] = useState(state.engines.find((e: Dict) => e.id === state.default_engine)?.runnable ? state.default_engine : "mock");
  const [voice, setVoice] = useState(""), [language, setLanguage] = useState("tr"), [preset, setPreset] = useState("normal"), [open, setOpen] = useState("");
  const [pro, setPro] = useState({ seed: "", cfg: 2, steps: 10, style: "", sentence_pause: 0.45, paragraph_pause: 0.85 }), [own, setOwn] = useState(false);
  const spec = state.engines.find((item: Dict) => item.id === engine), main = state.engines.find((e: Dict) => e.id === state.default_engine), library = voices.view?.voices ?? [];
  const missing = !text.trim() ? "Önce metni yazın." : !voice && spec?.needs_reference ? (library.length ? "Bir ses seçin." : "Kütüphanede ses yok; önce bir ses ekleyin.") : "";
  const produce = () => run(async () => {
    sessionStorage.setItem("voxforge-text", text);
    const { seed, ...controls } = pro;
    const record = await task(await api("quick", { text, engine, language, voice, preset: spec.presets && !own ? preset : null, controls: spec.presets && own ? controls : null, seed }));
    await history.reload();
    setOpen(record.id);
    if (record.audio) player.toggle({ ticket: record.audio, text, who: record.mock ? "TEST" : record.label });
  }, "Ses hazır");
  return (
    <>
      <Head title="Hızlı ses" text="Bir metni hemen dinlemek için. Uzun işlerde oyun veya kitap projesi açın." />
      {!main?.runnable && <p className="note row" style={{ marginBottom: 16 }}><span className="grow">{main?.label} hazır değil: {main?.status_label}.</span><a className="btn" href="#/modeller">{t("Modelleri yönet")}</a></p>}
      <section className="stack quick">
        <Field label="Söylenecek metin"><textarea className="spoken big" value={text} lang={language} placeholder={PLACEHOLDER} onChange={(e) => setText(e.target.value)} /></Field>
        <div className="row end">
          <LanguageSelect value={language} onChange={setLanguage} engine={engine} />
          {engine === "mock" ? <Field label="Ses"><input disabled value="Bip (deneme)" /></Field> : <VoiceSelect value={voice} onChange={setVoice} voices={library} />}
          <EngineSelect label="Model" value={engine} onChange={(next) => { setEngine(next); const langs = state.engines.find((e: Dict) => e.id === next)?.languages ?? []; if (!langs.includes(language)) setLanguage(langs[0] ?? "tr"); }} />
          {spec?.presets && !own && <Select label="Anlatım" value={preset} onChange={setPreset} options={state.presets.map((p: Dict) => [p.key, p.name])} />}
        </div>
        <div className="row"><button className="btn main" type="button" disabled={Boolean(missing) || busy} onClick={produce}>{t(busy ? "Üretiliyor…" : "Seslendir")}</button>
          <span className={missing ? "warn" : "muted"}>{missing || `${text.length.toLocaleString("tr")} karakter`}{missing.startsWith("Kütüphanede") && <> <a href="#/sesler">Ses kütüphanesi</a></>}</span></div>
        {engine === "mock" && <p className="warn">Test sesi seçili: konuşma değil, bip üretir.</p>}
        <details>
          <summary>{t("Gelişmiş")}</summary>
          <div className="stack">
            <div className="row"><Field label="Tohum" hint="Aynı tohum aynı sonucu verir. Boşsa varsayılan."><input inputMode="numeric" value={pro.seed} onChange={(e) => setPro({ ...pro, seed: e.target.value.replace(/\D/g, "") })} /></Field></div>
            {spec?.presets && <Check label="Motor değerlerini elle ver" checked={own} onChange={setOwn} />}
            {own && spec?.presets && <>
              <div className="row"><Field label="Metne bağlılık (CFG)"><input type="number" min={1} max={3} step={0.1} value={pro.cfg} onChange={(e) => setPro({ ...pro, cfg: Number(e.target.value) })} /></Field><Field label="Adım sayısı"><input type="number" min={4} max={30} value={pro.steps} onChange={(e) => setPro({ ...pro, steps: Number(e.target.value) })} /></Field>
                <Field label="Cümle arası (sn)"><input type="number" min={0} max={3} step={0.05} value={pro.sentence_pause} onChange={(e) => setPro({ ...pro, sentence_pause: Number(e.target.value) })} /></Field><Field label="Paragraf arası (sn)"><input type="number" min={0} max={5} step={0.05} value={pro.paragraph_pause} onChange={(e) => setPro({ ...pro, paragraph_pause: Number(e.target.value) })} /></Field></div>
              <Field label="Stil yönergesi" hint="Deneysel. Ses kimliğini bozabilir."><input value={pro.style} onChange={(e) => setPro({ ...pro, style: e.target.value })} /></Field>
            </>}
          </div>
        </details>
      </section>
      <h2 style={{ margin: "28px 0 10px" }}>{t("Üretilenler")}</h2>
      {history.error && <Problem text={history.error} retry={history.reload} />}
      <div>{history.view?.map((item) => (
        <Strip key={item.id} ticket={item.audio} text={item.text} who={item.mock ? "TEST" : item.label} color={item.mock ? "var(--ember)" : "var(--v0)"} marks={item.quality?.marks} open={open === item.id} lang={item.language}
          info={<><span>{clock(item.timing?.audio_seconds)}</span>{item.profile && <span>{item.profile}</span>}</>}
          side={<><Quality report={item.quality} /><button type="button" className="btn quiet" aria-expanded={open === item.id} onClick={() => setOpen(open === item.id ? "" : item.id)}>{t("Ayrıntı")}</button></>}>
          <div className="stack">
            <Quality report={item.quality} full />
            <div className="row">
              <Finished name="Ses" ticket={item.audio} />
              {!item.mock && <button type="button" className="btn" disabled={busy} onClick={() => run(async () => { await task(await api(`quick/${item.id}/check`, {})); await history.reload(); }, "Denetim bitti")}>{t("Sesi denetle")}</button>}
              <button type="button" className="btn" onClick={() => { setText(item.text); setLanguage(item.language ?? "tr"); document.getElementById("icerik")?.scrollTo(0, 0); }}>{t("Metni yeniden kullan")}</button>
            </div>
            {settings.pro && <dl className="facts"><dt>Tohum</dt><dd>{item.seed ?? "motor seçti"}</dd><dt>Üretim</dt><dd>{clock(item.timing?.generation_seconds)}{item.timing?.rtf ? `, RTF ${Number(item.timing.rtf).toFixed(2)}` : ""}</dd><dt>Cihaz</dt><dd>{item.device}</dd></dl>}
          </div>
        </Strip>
      ))}</div>
      {history.view?.length === 0 && <p className="muted">İlk üretiminiz burada görünecek.</p>}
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
