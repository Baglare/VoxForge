import { useMemo, useState } from "react";
import { api, clock, form, task, type Dict } from "./api";
import { ProjectRow, SegmentPanel, NoProjects } from "./home";
import { LocalizedImport, Translations } from "./localization";
import { Builds, Lexicon, PlanStep, ProjectFiles, ProjectSteps, ReviewStep, RunButtons, useProject } from "./project";
import { Check, EngineSelect, Field, FileButton, Finished, go, Head, LanguageSelect, Lazy, Loading, PickBar, PlayButton, Problem, Quality, Select, State, Strip, Tabs, useAction, useApp, useView, VoiceSelect } from "./ui";

export function Game({ path }: { path: string[] }) {
  return path[0] ? <Project slug={path[0]} step={path[1]} line={Number(path[2]) || 0} /> : <List />;
}

function List() {
  const { state } = useApp(), projects = useView<Dict[]>("projects"), { busy, run } = useAction(), [name, setName] = useState(""), [engine, setEngine] = useState(state.engines.find((e: Dict) => e.id === state.default_engine)?.runnable ? state.default_engine : "mock"), [language, setLanguage] = useState("tr");
  const mine = projects.view?.filter((item) => item.kind === "game" || item.kind === "upgrade");
  return (
    <>
      <Head title="Oyun seslendirme" text="Replik tablosunu alın, karakterlere ses verin, toplu üretin, inceleyin ve sürüm olarak oyunun klasörüne yazın." />
      <div className="split">
        <section>{projects.error ? <Problem text={projects.error} retry={projects.reload} /> : !mine ? <Loading /> : mine.length ? mine.map((item) => <ProjectRow key={item.slug} item={item} />) : <NoProjects>Sağdan bir proje açın; sonra CSV veya JSON replik tablonuzu ekleyin.</NoProjects>}</section>
        <aside className="panel stack">
          <h2>Yeni oyun projesi</h2>
          <Field label="Ad"><input value={name} onChange={(e) => setName(e.target.value)} /></Field>
          <EngineSelect value={engine} onChange={setEngine} />
          <LanguageSelect label="Ana dil" value={language} onChange={setLanguage} engine={engine} />
          <div><button type="button" className="btn main" disabled={busy || !name.trim()} onClick={() => run(async () => { const made = await api("game", { name, engine, language }); go(`oyun/${made.slug}`); })}>Projeyi aç</button></div>
        </aside>
      </div>
    </>
  );
}

const FILTERS: [string, string][] = [["", "Her durum"], ["pending", "Üretilmedi"], ["done", "Hazır"], ["changed", "Değişti, eski sesli"], ["review", "Dinleme bekliyor"], ["approved", "Onaylı"], ["failed", "Üretilemedi"], ["no_voice", "Sesi yok"]];

function Project({ slug, step, line }: { slug: string; step?: string; line: number }) {
  const project = useProject("oyun", slug, step), { plan, now } = project, [tab, setTab] = useState("karakterler");
  const { view, error, reload } = useView(`game/${slug}`, (v) => v.running);
  if (project.error && !plan) return <Problem text={project.error} retry={project.reload} />;
  if (error && !view) return <Problem text={error} retry={reload} />;
  if (!view || !plan) return <Loading />;
  const both = async () => { await Promise.all([reload(), project.reload()]); }, languages = [...new Set((view.lines as Dict[]).map((l) => l.language as string))];
  const generate = (segments: number[] | null = null) => api(`game/${slug}/action`, { action: "generate", segments });
  return (
    <>
      <Head title={view.name} text={view.mock ? <span className="warn">Deneme sesi kullanılıyor. Bu seslerle son paket oluşturulamaz.</span> : undefined}><a className="btn" href={`#/yonetmen/${encodeURIComponent(slug)}`}>Yönetmen</a><a className="btn" href={`#/editor/${encodeURIComponent(slug)}`}>Editör</a></Head>
      <ProjectSteps base="oyun" slug={slug} now={now} plan={plan} />
      {view.worker_error && <Problem text={view.worker_error} />}
      {now === "ice-aktar" && <Import slug={slug} language={plan.language} done={async () => { await both(); go(`oyun/${encodeURIComponent(slug)}/karakter`); }} />}
      {now === "karakter" && <><Tabs value={tab} onChange={setTab} items={[["karakterler", "Karakterler"], ["ceviri", "Çeviriler"], ["sozluk", "Okunuş sözlüğü"]]} />{tab === "ceviri" ? <Translations slug={slug} language={plan.language} onChange={both} /> : tab === "sozluk" ? <Lexicon slug={slug} language={plan.language} engine={view.engine_id} onChange={both} /> : <Cast slug={slug} view={view} reload={both} />}</>}
      {now === "plan" && <PlanStep base="oyun" slug={slug} plan={plan} reload={both} start={() => generate()} />}
      {now === "uret" && <Lines slug={slug} plan={plan} generate={generate} changed={both} start={line} />}
      {now === "incele" && <ReviewStep base="oyun" slug={slug} onChange={both} />}
      {now === "aktar" && <div className="stack"><Builds slug={slug} languages={languages} onChange={both} /><Package slug={slug} /><ProjectFiles slug={slug} /></div>}
    </>
  );
}

function Lines({ slug, plan, generate, changed, start }: { slug: string; plan: Dict; generate(segments: number[] | null): Promise<unknown>; changed(): Promise<void>; start: number }) {
  const { state } = useApp(), { busy, run } = useAction();
  const [filter, setFilter] = useState({ language: "", character: "", state: "", search: "" }), [picked, setPicked] = useState<Set<number>>(new Set()), [open, setOpen] = useState(start);
  const query = new URLSearchParams(filter).toString(), { view, error, reload } = useView(`game/${slug}?${query}`, (v) => v.running), [last, setLast] = useState<Dict | null>(null);
  if (view && view !== last) setLast(view);
  const shown = view ?? last, both = async () => { await Promise.all([reload(), changed()]); };
  const act = (body: Dict, done?: string) => run(async () => { const result = await api(`game/${slug}/action`, body); await both(); return result; }, done);
  const names = useMemo(() => (shown?.characters ?? []).map((c: Dict) => c.id) as string[], [shown]);
  const focus = start && shown ? (shown.lines as Dict[]).find((l) => l.segment_id === start) : null;
  if (error && !shown) return <Problem text={error} retry={reload} />;
  if (!shown) return <Loading />;
  const lines = focus && open === start ? [focus, ...(shown.lines as Dict[]).filter((l) => l !== focus)] : shown.lines as Dict[], chosen = lines.filter((line) => picked.has(line.segment_id)).map((line) => line.segment_id);
  if (!shown.total) return <NoProjects>Bu projede replik yok. <a className="btn main" href={`#/oyun/${encodeURIComponent(slug)}/ice-aktar`}>Tablo al</a></NoProjects>;
  return (
    <>
      <div className="row end" style={{ marginBottom: 14 }}>
        <Field label="Ara"><input type="search" value={filter.search} onChange={(e) => setFilter({ ...filter, search: e.target.value })} placeholder="Kimlik, metin veya karakter" /></Field>
        <LanguageSelect value={filter.language} onChange={(language) => setFilter({ ...filter, language })} inherit="Her dil" />
        <Select label="Karakter" value={filter.character} onChange={(character) => setFilter({ ...filter, character })} options={[["", "Her karakter"], ...names.map((n) => [n, n] as [string, string])]} />
        <Select label="Durum" value={filter.state} onChange={(value) => setFilter({ ...filter, state: value })} options={FILTERS} />
        {shown.counts.failed && !shown.running ? <button type="button" className="btn" disabled={busy} onClick={() => act({ action: "retry" })}>Başarısızları yinele</button> : null}
        <RunButtons slug={slug} view={shown as any} reload={both} disabled={!chosen.length && !plan.todo} label={chosen.length ? `Seçili ${chosen.length} repliği üret` : plan.todo ? `Eksik ${plan.todo} repliği üret` : "Eksik replik yok"} start={() => generate(chosen.length ? chosen : null)} />
      </div>
      {shown.running && <p className="muted" style={{ marginBottom: 10 }}>Üretim sürerken metin ve ses seçimi değiştirilebilir; değişen satır sonra yeniden üretilir.</p>}
      <PickBar total={lines.length} picked={chosen.length} onAll={(on) => setPicked(new Set(on ? lines.map((l) => l.segment_id) : []))}>
        <label className="row" style={{ gap: 8 }}><span className="muted">Cihaz efekti</span><select style={{ width: "auto" }} disabled={busy || !chosen.length} value="" onChange={(e) => act({ action: "notes", segments: chosen, changes: { device_preset: e.target.value } }, `${chosen.length} replikte efekt seçildi`)}><option value="" disabled>Seçin</option>{shown.effects.map((x: Dict) => <option key={x.key} value={x.key}>{x.label}</option>)}</select></label>
      </PickBar>
      <Lazy items={lines} height={79} render={(line) => <Line key={line.segment_id} slug={slug} line={line} engine={shown.engine_id} effects={shown.effects} color={`var(--v${Math.max(0, names.indexOf(line.character_id)) % 8})`} picked={picked.has(line.segment_id)} open={open === line.segment_id} reload={both} language={state.languages[line.language]}
        onPick={(on) => setPicked((old) => { const next = new Set(old); if (on) next.add(line.segment_id); else next.delete(line.segment_id); return next; })} onOpen={() => setOpen(open === line.segment_id ? 0 : line.segment_id)} />} />
      {!lines.length && <p className="muted">Bu süzgece uyan replik yok.</p>}
    </>
  );
}

function Line({ slug, line, engine, effects, color, picked, open, onPick, onOpen, reload, language }: { slug: string; line: Dict; engine: string; effects: Dict[]; color: string; picked: boolean; open: boolean; onPick(on: boolean): void; onOpen(): void; reload(): Promise<void>; language: string }) {
  const { settings, state } = useApp(), { busy, run } = useAction(), effect = effects.find((x) => x.key === line.device_preset);
  const [heard, setHeard] = useState<string | null>(null), [ab, setAb] = useState<Dict | null>(null);
  return (
    <Strip ticket={heard ?? line.audio} text={line.source_text} who={line.character_id} color={color} picked={picked} onPick={onPick} open={open} marks={heard ? [] : line.quality?.marks} lang={line.language}
      info={<><span>{line.line_id}</span><span>{language}</span><span>{clock(line.duration_ms === null ? null : line.duration_ms / 1000)}{line.target_duration_ms ? ` (hedef ${clock(line.target_duration_ms / 1000)})` : ""}</span>{line.device_preset !== "clean" && effect && <span className="info">{effect.label}</span>}{line.changed && <span className="warn">Değişti, yeniden üretin</span>}</>}
      side={<>{line.approved ? <span className="good">Onaylı</span> : line.state === "done" ? <Quality report={line.quality} /> : <State state={line.state} error={line.error} />}<button type="button" className="btn quiet" aria-expanded={open} onClick={onOpen}>{open ? "Kapat" : "Düzenle"}</button></>}>
      <div className="row" style={{ marginBottom: 14 }}>
        <Select label="Cihaz efekti" value={line.device_preset} onChange={(device_preset) => run(async () => { await api(`game/${slug}/action`, { action: "notes", segments: [line.segment_id], changes: { device_preset } }); setHeard(null); await reload(); }, "Efekt değişti")} options={effects.map((x) => [x.key, x.label])} />
        <div className="row"><button type="button" className="btn" disabled={busy || line.state !== "done" || line.device_preset === "clean"} onClick={() => run(async () => setHeard((await api(`game/${slug}/derivative/${line.segment_id}`)).audio))}>Efektli hâlini dinle</button>{heard && <button type="button" className="btn quiet" onClick={() => setHeard(null)}>Temiz sese dön</button>}</div>
        <Select label="Ses sonu işlemini dene" value={ab?.master ?? ""} disabled={busy || line.state !== "done"} onChange={(master) => run(async () => setAb(master ? { master, ...(await api(`game/${slug}/master`, { segment: line.segment_id, master })) } : null))} options={[["", "Seçin"], ...state.masters.map((m: Dict) => [m.key, m.label] as [string, string])]} />
        {ab && <div className="row ab"><PlayButton ticket={ab.clean} text={`Temiz: ${line.source_text}`} who={line.character_id} /><span>Temiz</span><PlayButton ticket={ab.processed} text={`İşlenmiş: ${line.source_text}`} who={line.character_id} /><span>İşlenmiş</span><span className="muted">{ab.report ? `${ab.report.lufs_source ?? "?"} → ${ab.report.lufs ?? "?"} LUFS, tepe ${ab.report.true_peak_dbtp ?? "?"} dBTP` : "Ölçülemedi"}</span></div>}
        {settings.pro && (line.emotion || line.delivery_hint) && <p className="muted">Not: {[line.emotion, line.delivery_hint].filter(Boolean).join(", ")}{!line.style_supported && ". Bu motor duygu yönergesi almaz."}</p>}
      </div>
      <SegmentPanel slug={slug} engine={engine} reload={reload} item={{ ...line, id: line.segment_id, duration_s: (line.duration_ms ?? 0) / 1000 }} />
    </Strip>
  );
}

const ACTIONS: Record<string, [string, string]> = { new: ["Yeni", "good"], changed: ["Değişecek", "warn"], same: ["Aynı", "muted"], error: ["Alınmaz", "bad"] };

function Import({ slug, language, done }: { slug: string; language: string; done(): Promise<void> }) {
  const { busy, run } = useAction(), [file, setFile] = useState<File | null>(null), [plan, setPlan] = useState<Dict | null>(null), [kind, setKind] = useState("replik");
  return (
    <>
      <Tabs value={kind} onChange={setKind} items={[["replik", "Replik tablosu"], ["ceviri", "Çok dilli tablo, Unity veya Unreal"]]} />
      {kind === "ceviri" ? <LocalizedImport slug={slug} language={language} done={done} /> : <section className="stack">
        <p className="muted" style={{ maxWidth: "80ch" }}>Her satırı bir replik olan CSV veya JSON. Gerekli sütunlar: line_id, character_id, language, source_text. Önce ne değişeceğini görürsünüz; siz onaylamadan hiçbir şey yazılmaz.</p>
        <div className="row"><FileButton main={!plan} label="Tablo seç" accept=".csv,.json" disabled={busy} onFile={(table) => run(async () => { setFile(table); setPlan(await api(`game/${slug}/import`, form({ table }))); })} />
          {plan && file && <button type="button" className="btn main" disabled={busy || !(plan.counts.new + plan.counts.changed)} onClick={() => run(async () => { await api(`game/${slug}/import`, form({ table: file, token: plan.token })); await done(); }, "Tablo alındı")}>{plan.counts.new + plan.counts.changed} repliği al</button>}</div>
        {plan && <>
          <p>{plan.counts.new} yeni, {plan.counts.changed} değişen, {plan.counts.same} aynı, <span className={plan.counts.error ? "bad" : ""}>{plan.counts.error} hatalı</span></p>
          {plan.warnings.map((text: string) => <p key={text} className="warn">{text}</p>)}
          <div className="scroll"><table><thead><tr><th>Satır</th><th>Sonuç</th><th>Kimlik</th><th>Dil</th><th>Karakter</th><th>Metin</th></tr></thead><tbody>
            {plan.rows.slice(0, 400).map((row: Dict) => <tr key={row.row}><td>{row.row}</td><td className={ACTIONS[row.action]![1]}>{ACTIONS[row.action]![0]}{[...row.errors, ...row.notes].map((text: string) => <div key={text}>{text}</div>)}</td><td>{row.line_id}</td><td>{row.language}</td><td>{row.character_id}</td><td className="spoken">{row.source_text}</td></tr>)}
          </tbody></table></div>
        </>}
      </section>}
    </>
  );
}

function Cast({ slug, view, reload }: { slug: string; view: Dict; reload(): Promise<void> }) {
  const { state } = useApp(), library = useView("voices"), { busy, run } = useAction(), needs = state.engines.find((e: Dict) => e.id === view.engine_id)?.needs_reference;
  const [adding, setAdding] = useState({ voice: "", name: "" });
  return (
    <div className="split">
      <section className="stack">
        {!needs && <p className="note">Bu motor referans ses kullanmaz. Karakter sesleri gerçek motorla üretimde gerekir.</p>}
        {view.characters.map((item: Dict, i: number) => (
          <div key={item.id} className="row end" style={{ borderBottom: "1px solid var(--line)", paddingBottom: 12 }}>
            <div className="grow"><h3 style={{ color: `var(--v${i % 8})` }}>{item.id}</h3><span className="muted">{item.done} / {item.lines} replik hazır</span></div>
            <VoiceSelect value={item.voice_key ?? ""} voices={view.voices} onChange={(voice) => run(async () => { await api(`game/${slug}/action`, { action: "assign", character: item.id, voice }); await reload(); }, "Karakterin sesi değişti")} />
          </div>
        ))}
        {!view.characters.length && <p className="muted">Karakterler replik tablosuyla gelir.</p>}
      </section>
      <AddVoice slug={slug} library={library.view} busy={busy} adding={adding} setAdding={setAdding} run={run} reload={reload} engine={view.engine_id} />
    </div>
  );
}

export function AddVoice({ slug, library, busy, adding, setAdding, run, reload, engine }: { slug: string; library: Dict | null; busy: boolean; adding: { voice: string; name: string }; setAdding(value: { voice: string; name: string }): void; run: ReturnType<typeof useAction>["run"]; reload(): Promise<void>; engine: string }) {
  const { state } = useApp(), [preset, setPreset] = useState("normal"), spec = state.engines.find((e: Dict) => e.id === engine);
  return (
    <aside className="panel stack">
      <h2>Projeye ses ekle</h2>
      <VoiceSelect label="Kütüphaneden" value={adding.voice} voices={library?.voices ?? []} onChange={(voice) => setAdding({ voice, name: adding.name || (library?.voices.find((v: Dict) => v.key === voice)?.name ?? "") })} />
      <Field label="Projedeki adı"><input value={adding.name} onChange={(e) => setAdding({ ...adding, name: e.target.value })} /></Field>
      {spec?.presets && <Select label="Anlatım" value={preset} onChange={setPreset} options={state.presets.map((p: Dict) => [p.key, p.name])} />}
      <div><button type="button" className="btn main" disabled={busy || !adding.voice || !adding.name.trim()} onClick={() => run(async () => { await api(`projects/${slug}/voices`, { ...adding, preset }); setAdding({ voice: "", name: "" }); await reload(); }, "Ses projeye eklendi")}>Ekle</button></div>
      <p className="muted">Ses projeye kopyalanır. Kütüphanedeki değişiklik bu projeyi etkilemez.</p>
    </aside>
  );
}

/** A single ZIP for listening or sharing, plus the experimental mouth timing. */
function Package({ slug }: { slug: string }) {
  const { busy, run } = useAction(), [only, setOnly] = useState(false), [reel, setReel] = useState(true), [words, setWords] = useState(false), [made, setMade] = useState<Dict[]>([]), [note, setNote] = useState("");
  const show = (files: Dict[], text = "") => { setMade(files); setNote(text); };
  return (
    <details><summary>Tek dosya ve deneysel çıktılar</summary><div className="stack">
      <div className="row"><Check label="Yalnız onaylı replikler" checked={only} onChange={setOnly} /><Check label="Dinleme şeridi ve altyazı ekle" checked={reel} onChange={setReel} />
        <button type="button" className="btn" disabled={busy} onClick={() => run(async () => { const pack = await task(await api(`game/${slug}/action`, { action: "export", segments: null, only_approved: only, reel, channels: 1 })); show([pack], pack.lines ? `${pack.lines} replik${pack.needs_review ? `, ${pack.needs_review} tanesi dinleme bekliyor` : ""}` : ""); }, "ZIP hazır")}>ZIP hazırla</button>
        <button type="button" className="btn" disabled={busy} onClick={() => run(async () => show([await api(`game/${slug}/action`, { action: "table" })]), "Tablo hazır")}>Replik tablosunu aktar</button></div>
      <div className="row"><Check label="Kelime zamanlarını konuşma tanımayla ölç (yavaş)" checked={words} onChange={setWords} />
        <button type="button" className="btn" disabled={busy} onClick={() => run(async () => { const result = await task(await api(`visemes/${slug}`, { words })); show(result.files, `${result.method}. ${result.note}`); }, "Ağız zamanlaması yazıldı")}>Ağız zamanlaması aktar (deneysel)</button></div>
      <p className="muted">Ağız zamanlaması kabaca ağız hareketi içindir. Sesle tam eşleşen dudak hareketi için gereken hizalama modeli kurulu değil.</p>
      {made.length > 0 && <div className="row">{made.map((file) => <Finished key={file.ticket} name={file.name} ticket={file.ticket} />)}</div>}{note && <p className="muted">{note}</p>}
    </div></details>
  );
}
