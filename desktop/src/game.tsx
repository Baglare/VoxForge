import { useMemo, useState } from "react";
import { api, clock, form, task, type Dict } from "./api";
import { ProjectRow, SegmentPanel, NoProjects } from "./home";
import { Check, EngineSelect, Field, FileButton, Finished, go, Head, LanguageSelect, Loading, Meter, PickBar, Problem, Quality, Select, State, Strip, Tabs, useAction, useApp, useView, VoiceSelect } from "./ui";

export function Game({ path }: { path: string[] }) {
  return path[0] ? <Project slug={path[0]} /> : <List />;
}

function List() {
  const { state } = useApp(), projects = useView<Dict[]>("projects"), { busy, run } = useAction(), [name, setName] = useState(""), [engine, setEngine] = useState(state.engines.find((e: Dict) => e.id === state.default_engine)?.runnable ? state.default_engine : "mock"), [language, setLanguage] = useState("tr");
  const mine = projects.view?.filter((item) => item.kind === "game");
  return (
    <>
      <Head title="Oyun sesleri" text="Replik tablosunu alın, karakterlere ses verin, toplu üretin ve oyuna hazır dosyaları dışa aktarın." />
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

function Project({ slug }: { slug: string }) {
  const { state } = useApp(), { busy, run } = useAction();
  const [filter, setFilter] = useState({ language: "", character: "", state: "", search: "" }), [picked, setPicked] = useState<Set<number>>(new Set()), [open, setOpen] = useState(0), [tab, setTab] = useState("replikler");
  const query = new URLSearchParams(filter).toString();
  const { view, error, reload } = useView(`game/${slug}?${query}`, (v) => v.running), [last, setLast] = useState<Dict | null>(null);
  if (view && view !== last) setLast(view);
  const shown = view ?? last;
  const act = (body: Dict, done?: string) => run(async () => { const result = await api(`game/${slug}/action`, body); await reload(); return result; }, done);
  const names = useMemo(() => (shown?.characters ?? []).map((c: Dict) => c.id) as string[], [shown]);
  if (error && !shown) return <Problem text={error} retry={reload} />;
  if (!shown) return <Loading />;
  const lines = shown.lines as Dict[], chosen = lines.filter((line) => picked.has(line.segment_id)).map((line) => line.segment_id), target = chosen.length ? chosen : null;
  return (
    <>
      <Head title={shown.name} text={<>{shown.counts.done ?? 0} / {shown.total} replik hazır, {shown.approved} onaylı{shown.review ? `, ${shown.review} replik dinleme bekliyor` : ""}{shown.mock && <span className="warn">. TEST sesi kullanılıyor.</span>}</>}>
        {shown.running ? <><button type="button" className="btn" disabled={busy} onClick={() => run(async () => { await api(`projects/${slug}/run`, { action: "pause" }); await reload(); }, "Bu replikten sonra duracak")}>Duraklat</button><button type="button" className="btn danger" disabled={busy} onClick={() => run(async () => { await api(`projects/${slug}/run`, { action: "stop" }); await reload(); }, "Sıra boşaltıldı")}>Durdur</button></>
          : <>{shown.counts.queued ? <button type="button" className="btn" disabled={busy} onClick={() => run(async () => { await api(`projects/${slug}/run`, { action: "resume" }); await reload(); })}>Kaldığı yerden sür</button> : null}{shown.counts.failed ? <button type="button" className="btn" disabled={busy} onClick={() => act({ action: "retry" })}>Başarısızları yinele</button> : null}<button type="button" className="btn main" disabled={busy || !shown.total} onClick={() => act({ action: "generate", segments: target })}>{target ? `Seçili ${target.length} repliği üret` : "Eksikleri üret"}</button></>}
      </Head>
      <Meter counts={shown.counts} total={shown.total} />
      {shown.worker_error && <Problem text={shown.worker_error} />}
      <div style={{ height: 16 }} />
      <Tabs value={tab} onChange={setTab} items={[["replikler", "Replikler"], ["karakterler", "Karakterler"], ["tablo", "Tablo al"], ["aktar", "Dışa aktar"]]} />
      {tab === "tablo" ? <Import slug={slug} reload={reload} done={() => setTab("replikler")} /> : tab === "karakterler" ? <Cast slug={slug} view={shown} reload={reload} /> : tab === "aktar" ? <Export slug={slug} view={shown} segments={target} /> : (
        <>
          <div className="row" style={{ marginBottom: 14 }}>
            <Field label="Ara"><input type="search" value={filter.search} onChange={(e) => setFilter({ ...filter, search: e.target.value })} placeholder="Kimlik, metin veya karakter" /></Field>
            <LanguageSelect value={filter.language} onChange={(language) => setFilter({ ...filter, language })} inherit="Her dil" />
            <Select label="Karakter" value={filter.character} onChange={(character) => setFilter({ ...filter, character })} options={[["", "Her karakter"], ...names.map((n) => [n, n] as [string, string])]} />
            <Select label="Durum" value={filter.state} onChange={(value) => setFilter({ ...filter, state: value })} options={FILTERS} />
          </div>
          {!shown.total ? <NoProjects>Bu projede replik yok. <button type="button" className="btn main" onClick={() => setTab("tablo")}>Tablo al</button></NoProjects> : <>
            <PickBar total={lines.length} picked={chosen.length} onAll={(on) => setPicked(new Set(on ? lines.map((l) => l.segment_id) : []))}>
              <button type="button" className="btn" disabled={busy || !chosen.length} onClick={() => act({ action: "approve", segments: chosen }, "Onaylandı")}>Onayla</button>
              <button type="button" className="btn quiet" disabled={busy || !chosen.length} onClick={() => act({ action: "approve", segments: chosen, approved: false }, "Onay kaldırıldı")}>Onayı kaldır</button>
              <label className="row" style={{ gap: 8 }}><span className="muted">Cihaz efekti</span><select style={{ width: "auto" }} disabled={busy || !chosen.length} value="" onChange={(e) => act({ action: "notes", segments: chosen, changes: { device_preset: e.target.value } }, "Efekt seçildi")}><option value="" disabled>Seçin</option>{shown.effects.map((x: Dict) => <option key={x.key} value={x.key}>{x.label}</option>)}</select></label>
            </PickBar>
            {lines.map((line) => <Line key={line.segment_id} slug={slug} line={line} engine={shown.engine_id} effects={shown.effects} color={`var(--v${names.indexOf(line.character_id) % 8})`} picked={picked.has(line.segment_id)} open={open === line.segment_id} reload={reload} language={state.languages[line.language]}
              onPick={(on) => setPicked((old) => { const next = new Set(old); if (on) next.add(line.segment_id); else next.delete(line.segment_id); return next; })} onOpen={() => setOpen(open === line.segment_id ? 0 : line.segment_id)} />)}
            {!lines.length && <p className="muted">Bu süzgece uyan replik yok.</p>}
          </>}
        </>
      )}
    </>
  );
}

function Line({ slug, line, engine, effects, color, picked, open, onPick, onOpen, reload, language }: { slug: string; line: Dict; engine: string; effects: Dict[]; color: string; picked: boolean; open: boolean; onPick(on: boolean): void; onOpen(): void; reload(): Promise<void>; language: string }) {
  const { settings } = useApp(), { busy, run } = useAction(), effect = effects.find((x) => x.key === line.device_preset);
  const [heard, setHeard] = useState<string | null>(null);
  return (
    <Strip ticket={heard ?? line.audio} text={line.source_text} who={line.character_id} color={color} picked={picked} onPick={onPick} open={open} marks={heard ? [] : line.quality?.marks} lang={line.language}
      info={<><span>{line.line_id}</span><span>{language}</span><span>{clock(line.duration_ms === null ? null : line.duration_ms / 1000)}{line.target_duration_ms ? ` (hedef ${clock(line.target_duration_ms / 1000)})` : ""}</span>{line.device_preset !== "clean" && effect && <span className="info">{effect.label}</span>}{line.changed && <span className="warn">Değişti, yeniden üretin</span>}</>}
      side={<>{line.approved ? <span className="good">Onaylı</span> : line.state === "done" ? <Quality report={line.quality} /> : <State state={line.state} error={line.error} />}<button type="button" className="btn quiet" aria-expanded={open} onClick={onOpen}>{open ? "Kapat" : "Düzenle"}</button></>}>
      <div className="row" style={{ marginBottom: 14 }}>
        <Select label="Cihaz efekti" value={line.device_preset} onChange={(device_preset) => run(async () => { await api(`game/${slug}/action`, { action: "notes", segments: [line.segment_id], changes: { device_preset } }); setHeard(null); await reload(); }, "Efekt değişti")} options={effects.map((x) => [x.key, x.label])} />
        <div className="row"><button type="button" className="btn" disabled={busy || line.state !== "done" || line.device_preset === "clean"} onClick={() => run(async () => setHeard((await api(`game/${slug}/derivative/${line.segment_id}`)).audio))}>Efektli hâlini dinle</button>{heard && <button type="button" className="btn quiet" onClick={() => setHeard(null)}>Temiz sese dön</button>}</div>
        {settings.pro && (line.emotion || line.delivery_hint) && <p className="muted">Not: {[line.emotion, line.delivery_hint].filter(Boolean).join(", ")}{!line.style_supported && ". Bu motor duygu yönergesi almaz."}</p>}
      </div>
      <SegmentPanel slug={slug} engine={engine} reload={reload} item={{ ...line, id: line.segment_id, duration_s: (line.duration_ms ?? 0) / 1000 }} />
    </Strip>
  );
}

const ACTIONS: Record<string, [string, string]> = { new: ["Yeni", "good"], changed: ["Değişecek", "warn"], same: ["Aynı", "muted"], error: ["Alınmaz", "bad"] };

function Import({ slug, reload, done }: { slug: string; reload(): Promise<void>; done(): void }) {
  const { busy, run } = useAction(), [file, setFile] = useState<File | null>(null), [plan, setPlan] = useState<Dict | null>(null);
  return (
    <section className="stack">
      <p className="muted" style={{ maxWidth: "80ch" }}>CSV veya JSON. Gerekli sütunlar: line_id, character_id, language, source_text. Önce ne değişeceğini görürsünüz; siz onaylamadan hiçbir şey yazılmaz.</p>
      <div className="row"><FileButton main={!plan} label="Tablo seç" accept=".csv,.json" disabled={busy} onFile={(table) => run(async () => { setFile(table); setPlan(await api(`game/${slug}/import`, form({ table }))); })} />
        {plan && file && <button type="button" className="btn main" disabled={busy || !(plan.counts.new + plan.counts.changed)} onClick={() => run(async () => { await api(`game/${slug}/import`, form({ table: file, token: plan.token })); await reload(); done(); }, "Tablo alındı")}>{plan.counts.new + plan.counts.changed} repliği al</button>}</div>
      {plan && <>
        <p>{plan.counts.new} yeni, {plan.counts.changed} değişen, {plan.counts.same} aynı, <span className={plan.counts.error ? "bad" : ""}>{plan.counts.error} hatalı</span></p>
        {plan.warnings.map((text: string) => <p key={text} className="warn">{text}</p>)}
        <div className="scroll"><table><thead><tr><th>Satır</th><th>Sonuç</th><th>Kimlik</th><th>Dil</th><th>Karakter</th><th>Metin</th></tr></thead><tbody>
          {plan.rows.map((row: Dict) => <tr key={row.row}><td>{row.row}</td><td className={ACTIONS[row.action]![1]}>{ACTIONS[row.action]![0]}{[...row.errors, ...row.notes].map((text: string) => <div key={text}>{text}</div>)}</td><td>{row.line_id}</td><td>{row.language}</td><td>{row.character_id}</td><td style={{ fontFamily: "var(--spoken)" }}>{row.source_text}</td></tr>)}
        </tbody></table></div>
      </>}
    </section>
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

function Export({ slug, view, segments }: { slug: string; view: Dict; segments: number[] | null }) {
  const { busy, run } = useAction(), [only, setOnly] = useState(false), [reel, setReel] = useState(true), [channels, setChannels] = useState("1"), [made, setMade] = useState<Dict | null>(null);
  return (
    <section className="stack" style={{ maxWidth: 760 }}>
      <p className="muted">Her replik 48 kHz WAV olarak, karakter ve dile göre klasörlenir. Temiz ses, efektli ses, altyazı ve manifest birlikte yazılır.</p>
      {view.mock && <p className="note">Bu proje TEST sesi içeriyor. Paket de TEST olarak işaretlenir.</p>}
      <Select label="Kanal" value={channels} onChange={setChannels} options={[["1", "Mono"], ["2", "Stereo"]]} />
      <Check label="Yalnız onaylı replikler" checked={only} onChange={setOnly} />
      <Check label="Dinleme şeridi ve altyazı ekle" checked={reel} onChange={setReel} />
      <div className="row"><button type="button" className="btn main" disabled={busy} onClick={() => run(async () => setMade(await task(await api(`game/${slug}/action`, { action: "export", segments, only_approved: only, reel, channels: Number(channels) }))), "Paket hazır")}>{busy ? "Hazırlanıyor…" : segments ? `Seçili ${segments.length} repliği aktar` : "Paketi hazırla"}</button>
        <button type="button" className="btn" disabled={busy} onClick={() => run(async () => setMade(await api(`game/${slug}/action`, { action: "table" })), "Tablo hazır")}>Replik tablosunu aktar</button></div>
      {made && <div className="row"><Finished name={made.name} ticket={made.ticket} />{made.lines && <span className="muted">{made.lines} replik{made.needs_review ? `, ${made.needs_review} tanesi dinleme bekliyor` : ""}</span>}</div>}
    </section>
  );
}
