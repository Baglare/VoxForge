import { useMemo, useState } from "react";
import { api, clock, follow, form, task, type Dict } from "./api";
import { AddVoice } from "./game";
import { NoProjects, ProjectRow, SegmentStrip } from "./home";
import { Lexicon, PlanStep, ProjectFiles, ProjectSteps, ReviewStep, RunButtons, Segmentation, useProject } from "./project";
import { EngineSelect, Field, FileButton, Finished, go, Head, LanguageSelect, Lazy, Loading, PickBar, Problem, Select, State, Strip, Tabs, useAction, useApp, useView, VoiceSelect } from "./ui";

export function Books({ path }: { path: string[] }) {
  return path[0] && path[0] !== "yeni-dublaj" ? <Project slug={path[0]} step={path[1]} line={Number(path[2]) || 0} /> : <List dub={path[0] === "yeni-dublaj"} />;
}

function Project({ slug, step, line }: { slug: string; step?: string; line: number }) {
  const project = useProject("kitap", slug, step), { plan, now } = project, { view, error, reload } = useView(`projects/${slug}`, (v) => v.running), library = useView("voices"), { busy, run } = useAction(), [tab, setTab] = useState("sesler"), [adding, setAdding] = useState({ voice: "", name: "" });
  if ((error && !view) || (project.error && !plan)) return <Problem text={error || project.error} retry={() => { void reload(); void project.reload(); }} />;
  if (!view || !plan) return <Loading />;
  const dub = view.kind === "dub", both = async () => { await Promise.all([reload(), project.reload()]); }, start = () => (dub ? api(`dub/${slug}`, { action: "generate", segments: null }) : api(`projects/${slug}/run`, { action: "start", chapter: null }));
  return (
    <>
      <Head title={view.name} text={view.engine === "mock" ? <span className="warn">Deneme sesi kullanılıyor; bip üretir, konuşma değildir.</span> : `${clock(view.duration_s)} ses hazır`}><a className="btn" href={`#/yonetmen/${encodeURIComponent(slug)}`}>Yönetmen</a><a className="btn" href={`#/editor/${encodeURIComponent(slug)}`}>Editör</a></Head>
      <ProjectSteps base="kitap" slug={slug} now={now} plan={plan} />
      {view.worker_error && <Problem text={view.worker_error} />}
      {now === "ice-aktar" && (dub ? <Slots slug={slug} project={view} reload={both} /> : <section className="stack" style={{ maxWidth: 820 }}>
        <h2>Metin alındı</h2><p>{view.total.toLocaleString("tr")} satır{view.chapters.length > 1 ? `, ${view.chapters.length} bölüm` : ""}. Metni Üret adımında satır satır düzeltebilirsiniz.</p>
        {view.chapters.length > 1 && <ol className="how">{view.chapters.map((c: Dict) => <li key={c.id}>{c.title} <span className="muted">{view.segments.filter((s: Dict) => s.chapter_id === c.id).length} satır</span></li>)}</ol>}
        <p className="muted">Konuşmaları karakterlere ayırmak için <a href={`#/yonetmen/${encodeURIComponent(slug)}`}>Yönetmen</a> öneri hazırlar; siz onaylamadan metin değişmez.</p>
        <div><a className="btn main" href={`#/kitap/${encodeURIComponent(slug)}/karakter`}>Sesleri seç</a></div>
        <Segmentation slug={slug} />
      </section>)}
      {now === "karakter" && <>
        <Tabs value={tab} onChange={setTab} items={[["sesler", "Sesler"], ["sozluk", "Okunuş sözlüğü"]]} />
        {tab === "sozluk" ? <Lexicon slug={slug} language={view.language} engine={view.engine} onChange={both} /> : <div className="split"><section>{view.voices.map((v: Dict, i: number) => <Strip key={v.key} ticket={v.audio} text={v.name} who="Projedeki ses" color={`var(--v${(i + 1) % 8})`} side={<span className="muted">{view.segments.filter((s: Dict) => s.voice_id === v.key).length} satır</span>} />)}{!view.voices.length && <p className="muted">{dub ? "Dublajdaki konuşanlar için ses ekleyin, sonra repliklere atayın." : "Yalnız anlatıcı var. Karakterler için ses ekleyin, sonra Üret adımında satırlara atayın."}</p>}</section><AddVoice slug={slug} library={library.view} busy={busy} adding={adding} setAdding={setAdding} run={run} reload={both} engine={view.engine} /></div>}
      </>}
      {now === "plan" && <PlanStep base="kitap" slug={slug} plan={plan} reload={both} start={start} />}
      {now === "uret" && (dub ? <Slots slug={slug} project={view} reload={both} produce /> : <Text slug={slug} view={view} todo={plan.todo} reload={both} start={line} />)}
      {now === "incele" && <ReviewStep base="kitap" slug={slug} onChange={both} />}
      {now === "aktar" && <div className="stack"><ExportPanel slug={slug} chapters={dub ? [] : view.chapters} /><ProjectFiles slug={slug} /></div>}
    </>
  );
}

function List({ dub }: { dub: boolean }) {
  const { state } = useApp(), projects = useView<Dict[]>("projects", (list) => list.some((p) => p.running)), library = useView("voices"), { busy, run } = useAction();
  const [tab, setTab] = useState(dub ? "dublaj" : "kitap"), [value, setValue] = useState({ name: "", text: "", voice: "", preset: "normal", language: "tr", original: "en", engine: state.engines.find((e: Dict) => e.id === state.default_engine)?.runnable ? state.default_engine as string : "mock" });
  const [file, setFile] = useState<File | null>(null), set = (change: Partial<typeof value>) => setValue({ ...value, ...change });
  const spec = state.engines.find((e: Dict) => e.id === value.engine), mine = projects.view?.filter((p) => p.kind !== "game" && p.kind !== "upgrade");
  const { notify } = useApp();
  const opened = (made: Dict) => { made.warnings?.forEach((text: string) => notify(text)); go(`kitap/${made.slug}`); };
  return (
    <>
      <Head title="Kitap ve dublaj" text="Uzun metinleri bölüm bölüm seslendirin veya altyazılı bir sahneyi zamanına oturtun." />
      <div className="split">
        <section>
          {projects.error ? <Problem text={projects.error} retry={projects.reload} /> : !mine ? <Loading /> : mine.length ? mine.map((item) => <ProjectRow key={item.slug} item={item} />) : <NoProjects>Sağdan metin, kitap dosyası veya altyazı verin.</NoProjects>}
          <div className="row" style={{ marginTop: 18 }}><FileButton label="Yedekten geri yükle" accept=".zip" disabled={busy} onFile={(bundle) => run(async () => opened(await api("restore", form({ bundle, name: bundle.name.replace(/\.zip$/i, "") }))), "Yedek yeni proje olarak açıldı")} /></div>
        </section>
        <aside className="panel stack">
          <Tabs value={tab} onChange={(next) => { setTab(next); setFile(null); }} items={[["kitap", "Yeni kitap"], ["dublaj", "Yeni dublaj"]]} />
          <Field label="Ad"><input value={value.name} onChange={(e) => set({ name: e.target.value })} /></Field>
          <EngineSelect value={value.engine} onChange={(engine) => set({ engine })} />
          {tab === "kitap" ? <>
            <Field label="Metin"><textarea className="spoken" disabled={!!file} value={value.text} onChange={(e) => set({ text: e.target.value })} /></Field>
            <div className="row"><FileButton label={file ? file.name : "Dosyadan al"} accept=".txt,.docx,.epub,.pdf" onFile={(next) => { setFile(next); set({ text: "", name: value.name || next.name.replace(/\.\w+$/, "") }); }} />{file ? <button type="button" className="btn quiet" onClick={() => setFile(null)}>Dosyayı bırak</button> : <span className="muted">TXT, DOCX, EPUB, PDF</span>}</div>
            {file?.name.toLowerCase().endsWith(".pdf") && <p className="warn">PDF'te yalnız metin katmanı okunur; taranmış sayfa alınmaz.</p>}
            <LanguageSelect value={value.language} onChange={(language) => set({ language })} engine={value.engine} />
            {spec?.needs_reference && <VoiceSelect label="Anlatıcı sesi" value={value.voice} onChange={(voice) => set({ voice })} voices={library.view?.voices ?? []} />}
            {spec?.presets && <Select label="Anlatım" value={value.preset} onChange={(preset) => set({ preset })} options={state.presets.map((p: Dict) => [p.key, p.name])} />}
            <div><button type="button" className="btn main" disabled={busy || !value.name.trim() || !(value.text.trim() || file) || (spec?.needs_reference && !value.voice)} onClick={() => run(async () => { const { original: _, ...rest } = value; opened(await api("projects", form({ ...rest, document: file }))); })}>{busy ? "Açılıyor…" : "Projeyi aç"}</button></div>
          </> : <>
            <div className="row"><LanguageSelect label="Kaynak dil" value={value.original} onChange={(original) => set({ original })} /><LanguageSelect label="Hedef dil" value={value.language} onChange={(language) => set({ language })} engine={value.engine} /></div>
            <div className="row"><FileButton label={file ? file.name : "Altyazı veya kayıt seç"} accept=".srt,.vtt,.wav,.mp3,.m4a,.flac,.mp4,.mkv,.mov,.webm" onFile={(next) => { setFile(next); set({ name: value.name || next.name.replace(/\.\w+$/, "") }); }} /></div>
            <p className="muted">SRT veya VTT en güvenilir yoldur. Kayıt verirseniz yerel Whisper taslak çıkarır; siz düzeltirsiniz. Kullanma hakkınız olmayan içerik eklemeyin.</p>
            <div><button type="button" className="btn main" disabled={busy || !file || !value.name.trim()} onClick={() => run(async () => { const made = await api("dub", form({ name: value.name, original: value.original, language: value.language, engine: value.engine, source: file })); opened(made.task ? await task(made.task) : made); })}>{busy ? "Hazırlanıyor…" : "Dublajı aç"}</button></div>
          </>}
        </aside>
      </div>
    </>
  );
}

function Text({ slug, view, todo, reload, start }: { slug: string; view: Dict; todo: number; reload(): Promise<void>; start: number }) {
  const at = view.segments.find((s: Dict) => s.id === start);
  const [chapter, setChapter] = useState<number | null>(at?.chapter_id ?? (view.chapters.length > 1 ? view.chapters[0].id : null)), [picked, setPicked] = useState<Set<number>>(new Set()), [open, setOpen] = useState(start), [search, setSearch] = useState(at ? at.source_text.slice(0, 40) : "");
  const { busy, run } = useAction(), names = useMemo(() => [null, ...view.voices.map((v: Dict) => v.key)], [view.voices]);
  const needle = search.toLocaleLowerCase("tr"), segments = (view.segments as Dict[]).filter((s) => (chapter === null || s.chapter_id === chapter) && s.source_text.toLocaleLowerCase("tr").includes(needle));
  const chosen = segments.filter((s) => picked.has(s.id)).map((s) => s.id as number), here = segments.filter((s) => s.state !== "done").length;
  const change = (changes: Dict, done: string) => run(async () => { await api(`projects/${slug}/segments`, { segments: chosen, changes }); await reload(); }, done);
  return (
    <>
      <div className="row end" style={{ marginBottom: 14 }}>
        {view.chapters.length > 1 && <Select label="Bölüm" value={String(chapter ?? "")} onChange={(v) => setChapter(v ? Number(v) : null)} options={[["", "Bütün kitap"], ...view.chapters.map((c: Dict) => [String(c.id), c.title] as [string, string])]} />}
        <Field label="Ara"><input type="search" value={search} onChange={(e) => setSearch(e.target.value)} /></Field>
        <RunButtons slug={slug} view={view as any} reload={reload} disabled={!chosen.length && !(chapter ? here : todo)} label={chosen.length ? `Seçili ${chosen.length} satırı üret` : chapter ? "Bu bölümü üret" : todo ? `Eksik ${todo} satırı üret` : "Eksik satır yok"} start={() => api(`projects/${slug}/run`, { action: "start", ...(chosen.length ? { segments: chosen } : { chapter }) })} />
      </div>
      <PickBar total={segments.length} picked={chosen.length} onAll={(on) => setPicked(new Set(on ? segments.map((s) => s.id) : []))}>
        <label className="row" style={{ gap: 8 }}><span className="muted">Ses</span><select style={{ width: "auto" }} disabled={busy || !chosen.length} value="?" onChange={(e) => change({ voice: e.target.value }, "Ses atandı")}><option value="?" disabled>Seçin</option><option value="">Anlatıcı</option>{view.voices.map((v: Dict) => <option key={v.key} value={v.key}>{v.name}</option>)}</select></label>
      </PickBar>
      <Lazy items={segments} height={79} render={(item) => <SegmentStrip key={item.id} slug={slug} item={item} voices={view.voices} names={names} engine={view.engine} picked={picked.has(item.id)} open={open === item.id} onOpen={() => setOpen(open === item.id ? 0 : item.id)} reload={reload}
        onPick={(on) => setPicked((old) => { const next = new Set(old); if (on) next.add(item.id); else next.delete(item.id); return next; })} />} />
    </>
  );
}

export function ExportPanel({ slug, chapters }: { slug: string; chapters: Dict[] }) {
  const { busy, run } = useAction(), editor = useView(`editor/${slug}`), [format, setFormat] = useState("wav"), [scope, setScope] = useState(""), [channels, setChannels] = useState("2"), [job, setJob] = useState<Dict | null>(null);
  const formats = (editor.view?.formats ?? { wav: null }) as Record<string, string | null>, going = job?.state === "running";
  return (
    <section className="stack" style={{ maxWidth: 760 }}>
      {editor.error && <Problem text={editor.error} />}
      {editor.view?.missing.length ? <p className="note">{editor.view.missing.length} satırın sesi hazır değil. Önce eksikleri üretin.</p> : null}
      {editor.view?.warnings.map((text: string) => <p key={text} className="warn">{text}</p>)}
      <div className="row">
        <Select label="Biçim" value={format} onChange={setFormat} options={Object.entries(formats).map(([key, why]) => [key, why ? `${key.toUpperCase()} (kullanılamıyor)` : key.toUpperCase(), Boolean(why)])} hint={formats[format] ?? undefined} />
        <Select label="Kapsam" value={scope} onChange={setScope} options={[["", "Tek dosya"], ["each", "Her bölüm ayrı dosya"], ...chapters.map((c) => [String(c.id), c.title] as [string, string])]} />
        <Select label="Kanal" value={channels} onChange={setChannels} options={[["2", "Stereo"], ["1", "Mono"]]} />
      </div>
      <p className="muted">Her dosyanın yanına SRT ve VTT altyazı yazılır. Editördeki düzenlemeler uygulanır; ham kayıtlar değişmez.</p>
      <div className="row">
        {going ? <button type="button" className="btn danger" onClick={() => void api(`exports/${job!.id}/cancel`, {})}>İptal et</button>
          : <button type="button" className="btn main" disabled={busy || !editor.view} onClick={() => run(async () => {
            const start = await api(`editor/${slug}`, { action: "export", format, channels: Number(channels), each_chapter: scope === "each", chapter: scope && scope !== "each" ? Number(scope) : null });
            setJob(start); await follow(`exports/${start.id}`, setJob);
          })}>Dışa aktar</button>}
      </div>
      {going && <progress value={job!.progress} max={1} aria-label="Dışa aktarma ilerlemesi" />}
      {job?.state === "cancelled" && <p className="warn">Dışa aktarma iptal edildi. Önceki dosyalar duruyor.</p>}
      {job?.state === "done" && job.result.map((item: Dict) => <div key={item.name} className="stack" style={{ gap: 4 }}><div className="row"><Finished name={item.name} ticket={item.ticket} /><span className="muted">{clock(item.duration_s)}{item.reused ? ", değişmediği için yeniden üretilmedi" : ""}</span></div>{item.limited?.length > 0 && <p className="warn">{item.limited.length} satırda istenen seviye tepe sınırına takıldı; daha azı uygulandı.</p>}{item.warnings?.map((text: string) => <p key={text} className="warn">{text}</p>)}</div>)}
    </section>
  );
}

/** Dubbing lines: translation, timing and voice in one list. */
function Slots({ slug, project, reload, produce }: { slug: string; project: Dict; reload(): Promise<void>; produce?: boolean }) {
  const dub = useView(`dub/${slug}`, (v) => v.running), { busy, run } = useAction(), [texts, setTexts] = useState<Record<number, string>>({}), [picked, setPicked] = useState<Set<number>>(new Set());
  const { notify } = useApp(), both = async () => { await Promise.all([dub.reload(), reload()]); };
  if (dub.error && !dub.view) return <Problem text={dub.error} retry={dub.reload} />;
  if (!dub.view) return <Loading />;
  const slots = dub.view.slots as Dict[], chosen = slots.filter((s) => picked.has(s.segment_id)).map((s) => s.segment_id as number), target = chosen.length ? chosen : slots.map((s) => s.segment_id as number), dirty = Object.keys(texts).length;
  const names = [null, ...dub.view.voices.map((v: Dict) => v.key)];
  return (
    <>
      <div className="row end" style={{ marginBottom: 14 }}><p className="grow">{slots.filter((s) => s.translated).length} / {slots.length} replik çevrildi, {slots.filter((s) => s.fits).length} tanesi zamanına sığıyor.</p>
        {produce && <RunButtons slug={slug} view={{ ...project, running: dub.view.running } as any} reload={both} disabled={dirty > 0} label={dirty ? "Önce çevirileri kaydedin" : chosen.length ? `Seçili ${chosen.length} repliği üret` : "Eksikleri üret"} start={() => api(`dub/${slug}`, { action: "generate", segments: chosen.length ? chosen : null })} />}</div>
      <>
        <PickBar total={slots.length} picked={chosen.length} onAll={(on) => setPicked(new Set(on ? slots.map((s) => s.segment_id) : []))}>
          <button type="button" className={dirty ? "btn main" : "btn"} disabled={busy || !dirty} onClick={() => run(async () => { await api(`dub/${slug}`, { action: "translate", texts }); setTexts({}); await both(); }, "Çeviri kaydedildi")}>{dirty ? `${dirty} çeviriyi kaydet` : "Çeviri kayıtlı"}</button>
          <FileButton label="Çevrilmiş altyazı al" accept=".srt,.vtt" disabled={busy} onFile={(subtitles) => run(async () => { const report = await api(`dub/${slug}/translation`, form({ subtitles })); await both(); notify(`${report.changed} replik değişti. ${report.unmatched_ms.length ? `${report.unmatched_ms.length} altyazının zamanı hiçbir replikle eşleşmedi. ` : ""}${report.untranslated} replik çeviri bekliyor.`, report.unmatched_ms.length > 0); })} />
          <button type="button" className="btn" disabled={busy} onClick={() => run(async () => { const report = await api(`dub/${slug}`, { action: "fit", segments: target }); await both(); notify(`${report.fitted} replik hafif tempoyla sığdırıldı.${report.impossible.length ? ` ${report.impossible.length} replik sığmıyor: metni kısaltın.` : ""}`, report.impossible.length > 0); })}>Zamana uydur</button>
          <label className="row" style={{ gap: 8 }}><span className="muted">Ses</span><select style={{ width: "auto" }} disabled={busy || !chosen.length || !dub.view.voices.length} value="?" onChange={(e) => run(async () => { await api(`projects/${slug}/segments`, { segments: chosen, changes: { voice: e.target.value } }); await both(); }, "Ses atandı")}><option value="?" disabled>Seçin</option>{dub.view.voices.map((v: Dict) => <option key={v.key} value={v.key}>{v.name}</option>)}</select></label>
        </PickBar>
        {slots.map((slot) => (
          <Strip key={slot.segment_id} ticket={slot.audio} text={slot.original_text} who={dub.view!.voices.find((v: Dict) => v.key === slot.voice_id)?.name ?? "Ses seçilmedi"} color={`var(--v${Math.max(0, names.indexOf(slot.voice_id)) % 8})`} lang={slot.original_language} open
            picked={picked.has(slot.segment_id)} onPick={(on) => setPicked((old) => { const next = new Set(old); if (on) next.add(slot.segment_id); else next.delete(slot.segment_id); return next; })}
            info={<><span>{clock(slot.start_ms / 1000)} ile {clock(slot.end_ms / 1000)} arası</span>{slot.tempo !== 1 && <span className="info">{slot.tempo.toLocaleString("tr")}× tempo</span>}</>} side={<State state={slot.state} error={slot.error} />}>
            <div className="row"><Field label="Çeviri"><input className="spoken" lang={dub.view!.language} value={texts[slot.segment_id] ?? (slot.translated ? slot.text : "")} placeholder="Bu repliğin çevirisini yazın" onChange={(e) => setTexts({ ...texts, [slot.segment_id]: e.target.value })} /></Field></div>
            {slot.problems.map((text: string) => <p key={text} className="warn" style={{ marginTop: 6 }}>{text}</p>)}
          </Strip>
        ))}
      </>
    </>
  );
}
