import { useEffect, useMemo, useRef, useState, type CSSProperties, type PointerEvent } from "react";
import { api, clock, form, type Dict } from "./api";
import { ExportPanel } from "./books";
import { ProjectPicker } from "./director";
import { Check, FileButton, Head, Loading, pairs, player, Problem, Select, Slider, Tabs, useAction, useApp, usePlayer, useView, Wave } from "./ui";

export function EditorPage({ path }: { path: string[] }) {
  return path[0] ? <Editor slug={path[0]} /> : <ProjectPicker page="editor" title="Editör" text="Seviye, geçiş, kesim ve kanal ayarı. Ham kayıtlar hiç değişmez, her adım geri alınır." />;
}

const PREVIEW_MS = 60_000;

function Editor({ slug }: { slug: string }) {
  const { state } = useApp(), { busy, run } = useAction(), project = useView(`projects/${slug}`);
  const [chapter, setChapter] = useState(""), { view, error, reload } = useView(`editor/${slug}${chapter ? `?chapter=${chapter}` : ""}`);
  const [scale, setZoom] = useState(0), [head, setHead] = useState(0), [selected, setSelected] = useState(""), [span, setSpan] = useState({ left: 0, width: 1200 }), [tab, setTab] = useState("cizelge"), [permission, setPermission] = useState("own");
  const [preview, setPreview] = useState<{ ticket: string; start: number } | null>(null), lanes = useRef<HTMLDivElement>(null), now = usePlayer();
  const act = (body: Dict, done?: string) => run(async () => { const result = await api(`editor/${slug}`, body); await reload(); return result; }, done);
  const edit = (changes: Dict, label: string) => act({ action: "edit", changes, label });
  const position = preview && now.track?.ticket === preview.ticket ? preview.start + now.time * 1000 : head;
  const ready = Boolean(view && project.view), latest = useRef({ act, view });
  latest.current = { act, view };
  useEffect(() => {
    const keys = (event: KeyboardEvent) => {
      if ((event.target as HTMLElement).closest("input:not([type=range]), textarea, select") || !(event.ctrlKey || event.metaKey)) return;
      const key = event.key.toLowerCase(), action = key === "z" && !event.shiftKey ? "undo" : key === "y" || (key === "z" && event.shiftKey) ? "redo" : null;
      if (action && latest.current.view?.history[action]) { event.preventDefault(); void latest.current.act({ action }); }
    };
    addEventListener("keydown", keys);
    return () => removeEventListener("keydown", keys);
  }, []);
  useEffect(() => {
    const node = lanes.current;
    if (!node) return;
    const read = () => setSpan({ left: node.scrollLeft, width: node.clientWidth });
    read();
    node.addEventListener("scroll", read, { passive: true });
    const size = new ResizeObserver(read);
    size.observe(node);
    return () => { node.removeEventListener("scroll", read); size.disconnect(); };
  }, [ready, tab]);
  useEffect(() => { // ilk açılışta bütün karışım görünür
    if (!scale && view?.length_ms && lanes.current) setZoom(Math.round(Math.min(160, Math.max(4, ((lanes.current.clientWidth - 40) / view.length_ms) * 1000))));
  }, [scale, view, ready, tab]);
  const zoom = scale || 40, tracks = (view?.tracks ?? []) as Dict[], clip = view?.clips.find((item: Dict) => item.key === selected) as Dict | undefined;
  const step = useMemo(() => [1, 2, 5, 10, 30, 60, 300].find((s) => s * zoom > 70) ?? 600, [zoom]);
  if (error && !view) return <Problem text={error} retry={reload} />;
  if (!view || !project.view) return <Loading />;
  const width = Math.max(span.width, (view.length_ms / 1000) * zoom + 80), from = (span.left - 200) / zoom, to = (span.left + span.width + 200) / zoom;
  const listen = (start: number, end = Math.min(view.length_ms, start + PREVIEW_MS)) => run(async () => {
    const result = await api(`editor/${slug}`, { action: "preview", start_ms: Math.floor(start), end_ms: Math.ceil(Math.max(start + 100, end)), chapter: chapter ? Number(chapter) : null });
    setPreview({ ticket: result.audio, start });
    player.toggle({ ticket: result.audio, text: `Karışım ${clock(start / 1000)}`, who: "Editör" });
  });
  const ruler = [];
  for (let s = Math.max(0, Math.floor(from / step) * step); s < Math.min(to, width / zoom); s += step) ruler.push(<i key={s} style={{ left: s * zoom }}>{clock(s >= 60 ? s : s).replace(",0 sn", " sn")}</i>);
  return (
    <>
      <Head title={project.view.name} text={<>{clock(view.length_ms / 1000)} karışım{view.missing.length ? <span className="warn">, {view.missing.length} satırın sesi yok</span> : ""}{view.outdated.length ? <span className="warn">, {view.outdated.length} satırda kayıt değiştiği için eski kesim uygulanmadı</span> : ""}</>}>
        <a className="btn" href={`#/${project.view.kind === "game" ? "oyun" : "kitap"}/${encodeURIComponent(slug)}/aktar`}>Projeye dön</a>
        <button type="button" className="btn" disabled={busy || !view.history.undo} title={`${view.history.undo ?? ""} (Ctrl+Z)`} onClick={() => act({ action: "undo" })}>Geri al</button>
        <button type="button" className="btn" disabled={busy || !view.history.redo} title={`${view.history.redo ?? ""} (Ctrl+Y)`} onClick={() => act({ action: "redo" })}>Yinele</button>
        <button type="button" className="btn main" disabled={busy || !view.length_ms} onClick={() => listen(head >= view.length_ms ? 0 : head)}>{busy ? "Hazırlanıyor…" : "İmleçten dinle"}</button>
      </Head>
      <Tabs value={tab} onChange={setTab} items={[["cizelge", "Zaman çizelgesi"], ["son", "Ses sonu işlemi"], ["ortam", "Ortam sesi"], ["aktar", "Dışa aktar"]]} />
      {tab === "aktar" ? <ExportPanel slug={slug} chapters={project.view.chapters} /> : tab === "son" ? <Mastering view={view} busy={busy} edit={edit} slug={slug} head={head} chapter={chapter} /> : tab === "ortam" ? (
        <section className="stack" style={{ maxWidth: 820 }}>
          <p className="muted">Kendi yağmur, kalabalık veya sahne sesinizi ekleyin; video verirseniz yalnız sesi kopyalanır. VoxForge müzik veya efekt üretmez, internetten de getirmez.</p>
          <div className="row end"><Select label="Kullanım hakkı" value={permission} onChange={setPermission} options={pairs(state.permissions.media)} /><FileButton main label="Ses veya video seç" accept=".wav,.mp3,.flac,.m4a,.ogg,.mp4,.mkv,.mov,.webm" disabled={busy} onFile={(sound) => run(async () => { await api(`editor/${slug}/media`, form({ permission, sound })); await reload(); }, "Ses projeye kopyalandı")} /></div>
          {view.media.map((item: Dict) => { const used = view.clips.filter((c: Dict) => c.media && c.edit?.media_id === item.id).length; return (
            <div key={item.id} className="row" style={{ borderBottom: "1px solid var(--line)", paddingBottom: 10 }}><div className="grow"><b>{item.name}</b><p className="muted">{clock(item.seconds)}, {state.permissions.media[item.permission]}{used ? `, çizelgede ${used} kez` : ""}</p></div><button type="button" className="btn" disabled={busy} onClick={() => edit({ [`media:m${item.id}-${Date.now().toString(36)}`]: { media_id: item.id, start_ms: Math.round(head), gain_db: -14, fade_in_ms: 800, fade_out_ms: 1200, chapter_id: chapter ? Number(chapter) : 0 } }, "Ortam sesi")}>İmlece yerleştir</button></div>); })}
        </section>
      ) : <>
        <div className="row end" style={{ marginBottom: 12 }}>
          {project.view.chapters.length > 1 && <Select label="Bölüm" value={chapter} onChange={(next) => { setChapter(next); setZoom(0); setHead(0); setSelected(""); }} options={[["", "Bütün kitap"], ...project.view.chapters.map((c: Dict) => [String(c.id), c.title] as [string, string])]} />}
          <div style={{ width: 220 }}><Slider label="Yakınlık" value={zoom} min={4} max={240} step={2} unit=" px/sn" onCommit={setZoom} /></div>
          <span className="muted">İmleç {clock(position / 1000)}</span>
        </div>
        {view.warnings.map((text: string) => <p key={text} className="warn">{text}</p>)}
        <div className="timeline">
          <div><div className="ruler" />{tracks.map((track, i) => {
            const change = (part: Dict, label: string) => edit({ [`track:${track.key}`]: { gain_db: track.gain_db, pan: track.pan, mute: track.mute, solo: track.solo, ...part } }, label);
            return (
              <div key={track.key} className="lane-head" style={{ "--hue": `var(--v${i % 8})` } as CSSProperties}>
                <div className="row" style={{ gap: 5, flexWrap: "nowrap" }}><b className="grow" title={track.name}>{track.name}</b><button type="button" className="btn" aria-pressed={track.mute} aria-label={`${track.name} kanalını sustur`} disabled={busy} onClick={() => change({ mute: !track.mute }, "Sustur")}>Sus</button><button type="button" className="btn" aria-pressed={track.solo} aria-label={`Yalnız ${track.name}`} disabled={busy} onClick={() => change({ solo: !track.solo }, "Tek kanal")}>Tek</button></div>
                <Small label="Seviye" value={track.gain_db} min={-36} max={12} step={0.5} unit=" dB" onCommit={(gain_db) => change({ gain_db }, "Kanal seviyesi")} />
              </div>
            );
          })}</div>
          <div className="lanes" ref={lanes} tabIndex={0} aria-label="Zaman çizelgesi. Ok tuşları imleci taşır." onKeyDown={(e) => { const move = e.key === "ArrowRight" ? 1000 : e.key === "ArrowLeft" ? -1000 : 0; if (move && e.target === e.currentTarget) { e.preventDefault(); setHead(Math.min(view.length_ms, Math.max(0, head + move))); } }}>
            <div style={{ width, position: "relative" }}>
              <div className="ruler" onClick={(e) => setHead(Math.max(0, Math.min(view.length_ms, ((e.clientX - e.currentTarget.getBoundingClientRect().left) / zoom) * 1000)))}>{ruler}</div>
              {tracks.map((track, i) => (
                <div key={track.key} className="lane" style={{ "--hue": `var(--v${i % 8})` } as CSSProperties}>
                  {view.clips.filter((c: Dict) => c.track === track.key && c.start_ms / 1000 < to && (c.start_ms + c.length_ms) / 1000 > from).map((c: Dict) => (
                    <button type="button" key={c.key} className="clip" aria-pressed={c.key === selected} aria-label={`${track.name}: ${c.text || "ortam sesi"}, ${clock(c.start_ms / 1000)}`} style={{ left: (c.start_ms / 1000) * zoom, width: Math.max(4, (c.length_ms / 1000) * zoom - 1) }} onClick={() => { setSelected(c.key); setHead(c.start_ms); }}>
                      <Wave path={c.media ? `editor/${slug}/peaks?media=${c.edit.media_id}` : `editor/${slug}/peaks?segment=${c.segment_id}&v=${c.audio_sha256.slice(0, 8)}`} /><span>{c.text || view.media.find((m: Dict) => m.id === c.edit?.media_id)?.name}</span>
                    </button>
                  ))}
                </div>
              ))}
              <div className="playhead" style={{ left: (position / 1000) * zoom }} />
            </div>
          </div>
        </div>
        <div style={{ height: 18 }} />
        {clip ? <Inspector key={clip.key + (clip.audio_sha256 ?? "")} slug={slug} clip={clip} segment={project.view.segments.find((s: Dict) => s.id === clip.segment_id)} busy={busy} edit={async (changes, label) => { await edit(changes, label); await project.reload(); }} listen={() => listen(clip.start_ms, clip.start_ms + Math.min(clip.length_ms, PREVIEW_MS))} /> : <p className="muted">Ayarlamak için çizelgeden bir satır seçin.</p>}
      </>}
    </>
  );
}

/** One finishing chain for the whole export, heard against the same window without it. */
function Mastering({ view, busy, edit, slug, head, chapter }: { view: Dict; busy: boolean; edit(changes: Dict, label: string): Promise<unknown>; slug: string; head: number; chapter: string }) {
  const { run, busy: working } = useAction(), chosen = view.master?.master ?? "", [heard, setHeard] = useState<Record<string, Dict>>({}), start = Math.min(head, Math.max(0, view.length_ms - 1000)), end = Math.min(view.length_ms, start + 20_000);
  const set = (master: string, denoise: boolean) => { setHeard({}); return edit({ "master:all": master ? { master, denoise } : null }, "Ses sonu işlemi"); };
  const listen = (variant: string) => run(async () => { const made = await api(`editor/${slug}`, { action: "preview", start_ms: Math.floor(start), end_ms: Math.ceil(end), chapter: chapter ? Number(chapter) : null, variant }); setHeard((old) => ({ ...old, [variant]: made })); player.toggle({ ticket: made.audio, text: variant === "proposed" ? "İşlenmiş" : "İşlemsiz", who: "Karşılaştırma" }); });
  return (
    <section className="stack" style={{ maxWidth: 820 }}>
      <p className="muted">Seçiminiz bütün dışa aktarıma uygulanır: {view.clips.filter((c: Dict) => !c.media).length} satır. Ham kayıtlar değişmez, Geri al ile kalkar.</p>
      <Select label="İşlem" value={chosen} disabled={busy} onChange={(master) => void set(master, false)} options={[["", "Yok, temiz ses"], ...view.masters.map((m: Dict) => [m.key, m.label] as [string, string])]} hint={view.masters.find((m: Dict) => m.key === chosen)?.note} />
      {chosen && <Check label="Sabit gürültüyü azalt" checked={view.master.denoise} disabled={busy} onChange={(on) => void set(chosen, on)} />}
      {chosen && <><h3>Aynı 20 saniyeyi iki hâliyle dinleyin</h3><div className="row"><button type="button" className="btn" disabled={working} onClick={() => listen("current")}>İşlemsiz dinle</button><button type="button" className="btn main" disabled={working} onClick={() => listen("proposed")}>{working ? "Hazırlanıyor…" : "İşlenmiş dinle"}</button><span className="muted">{clock(start / 1000)} noktasından; imleci çizelgede taşıyabilirsiniz.</span></div></>}
      {Object.keys(heard).length > 0 && <dl className="facts">{Object.entries(heard).map(([key, m]) => <div key={key} style={{ display: "contents" }}><dt>{key === "proposed" ? "İşlenmiş" : "İşlemsiz"}</dt><dd>{m.lufs?.toLocaleString("tr") ?? "ölçülemedi"} LUFS, tepe {m.true_peak_dbtp?.toLocaleString("tr") ?? "ölçülemedi"} dBTP</dd></div>)}</dl>}
      <p className="muted">Yüksek duyulan ses daha iyi sanılabilir. Karar verirken düzey farkını hesaba katın.</p>
    </section>
  );
}

function Small({ label, value, min, max, step, unit, onCommit }: { label: string; value: number; min: number; max: number; step: number; unit: string; onCommit(value: number): void }) {
  const [shown, setShown] = useState(value);
  useEffect(() => setShown(value), [value]);
  const commit = () => { if (shown !== value) onCommit(shown); };
  return <label><span style={{ minWidth: 92 }}>{label} {shown.toLocaleString("tr")}{unit}</span><input type="range" min={min} max={max} step={step} value={shown} onChange={(e) => setShown(Number(e.target.value))} onPointerUp={commit} onKeyUp={commit} /></label>;
}

function Inspector({ slug, clip, segment, busy, edit, listen }: { slug: string; clip: Dict; segment?: Dict; busy: boolean; edit(changes: Dict, label: string): Promise<void>; listen(): void }) {
  const { settings } = useApp(), { notify } = useApp(), current = clip.edit ?? {}, set = (part: Dict, label: string) => edit({ [clip.key]: { ...current, ...part } }, label);
  if (clip.media) return (
    <section className="panel stack">
      <div className="row"><h2 className="grow">Ortam sesi</h2><button type="button" className="btn" disabled={busy} onClick={listen}>Dinle</button><button type="button" className="btn danger" disabled={busy} onClick={() => edit({ [clip.key]: null }, "Ortam sesini kaldır")}>Çizelgeden kaldır</button></div>
      <div className="row"><Slider label="Seviye" value={current.gain_db ?? 0} min={-48} max={12} step={0.5} unit=" dB" onCommit={(gain_db) => set({ gain_db }, "Ortam seviyesi")} /><Slider label="Başlangıç" value={current.start_ms / 1000} min={0} max={Math.max(60, current.start_ms / 1000 + 60)} step={0.1} unit=" sn" onCommit={(s) => set({ start_ms: Math.round(s * 1000) }, "Ortam yeri")} /></div>
      <div className="row"><Slider label="Girişte açıl" value={(current.fade_in_ms ?? 0) / 1000} min={0} max={10} step={0.1} unit=" sn" onCommit={(s) => set({ fade_in_ms: Math.round(s * 1000) }, "Giriş geçişi")} /><Slider label="Çıkışta kısıl" value={(current.fade_out_ms ?? 0) / 1000} min={0} max={10} step={0.1} unit=" sn" onCommit={(s) => set({ fade_out_ms: Math.round(s * 1000) }, "Çıkış geçişi")} /></div>
    </section>
  );
  const mix = (part: Dict, label: string) => edit({ [`mix:${clip.segment_id}`]: { gain_db: segment?.gain_db ?? 0, pause_s: segment?.pause_s ?? null, ...part } }, label);
  return (
    <section className="panel stack">
      <div className="row"><p className="grow" style={{ fontFamily: "var(--spoken)", fontSize: "1.2rem" }}>{clip.text}</p><span className="muted">Kullanılan kayıt: {segment?.selected_take ? `alternatif ${segment.selected_take}` : "ilk üretim"}. Ayarlar yalnız bu satırı etkiler.</span><button type="button" className="btn" disabled={busy} onClick={listen}>Dinle</button></div>
      <div className="row">
        <Slider label="Seviye" value={segment?.gain_db ?? 0} min={-24} max={12} step={0.5} unit=" dB" onCommit={(gain_db) => mix({ gain_db }, "Satır seviyesi")} />
        <Slider label="Sağ ve sol" value={current.pan ?? 0} min={-1} max={1} step={0.05} onCommit={(pan) => set({ pan }, "Yön")} />
        <Slider label="Girişte açıl" value={current.fade_in_ms ?? 0} min={0} max={1500} step={10} unit=" ms" onCommit={(fade_in_ms) => set({ fade_in_ms }, "Giriş geçişi")} />
        <Slider label="Çıkışta kısıl" value={current.fade_out_ms ?? 0} min={0} max={1500} step={10} unit=" ms" onCommit={(fade_out_ms) => set({ fade_out_ms }, "Çıkış geçişi")} />
        <Slider label="Sonraki duraklama" value={segment?.pause_s ?? 0} min={0} max={5} step={0.05} unit=" sn" onCommit={(pause_s) => mix({ pause_s }, "Duraklama")} />
      </div>
      {segment?.pause_s === null && <p className="muted">Duraklama şu an motorun kendi değerinde.</p>}
      <Cutter slug={slug} clip={clip} busy={busy} notify={notify} set={set} />
      {settings.pro && <p className="muted">Kayıt özeti {clip.audio_sha256.slice(0, 16)}</p>}
    </section>
  );
}

function Cutter({ slug, clip, busy, notify, set }: { slug: string; clip: Dict; busy: boolean; notify(text: string, bad?: boolean): void; set(part: Dict, label: string): Promise<void> }) {
  const path = `editor/${slug}/peaks?segment=${clip.segment_id}&v=${clip.audio_sha256.slice(0, 8)}`, { view } = useView(path), box = useRef<HTMLDivElement>(null), [range, setRange] = useState<[number, number] | null>(null), drag = useRef(false);
  const cuts = (clip.edit?.cuts ?? []) as [number, number][], gaps = (clip.edit?.gaps ?? []) as [number, number][], total = view?.duration_ms ?? 1;
  const at = (event: PointerEvent) => { const area = box.current!.getBoundingClientRect(); return Math.round(Math.min(1, Math.max(0, (event.clientX - area.left) / area.width)) * total); };
  const snap = async (ms: number) => (await api(`editor/${slug}`, { action: "snap", segment: clip.segment_id, ms })).ms as number | null;
  const safe = async (work: (a: number, b: number) => Promise<void>) => {
    if (!range) return;
    const [a, b] = await Promise.all([snap(Math.min(...range)), snap(Math.max(...range))]);
    if (a === null || b === null) return notify("Burada güvenli bir sessizlik yok; kesim kelimeyi böler. Satırı yeniden üretin.", true);
    await work(a, b);
    setRange(null);
  };
  const width = (a: number, b: number): CSSProperties => ({ left: `${(Math.min(a, b) / total) * 100}%`, width: `${(Math.abs(b - a) / total) * 100}%` });
  return (
    <div className="stack">
      <h3>Kesim</h3>
      <div ref={box} className="cutter" role="group" aria-label="Ham kayıt. Kesilecek aralığı sürükleyerek seçin." onPointerDown={(e) => { drag.current = true; e.currentTarget.setPointerCapture(e.pointerId); setRange([at(e), at(e)]); }} onPointerMove={(e) => { if (drag.current && range) setRange([range[0], at(e)]); }} onPointerUp={() => { drag.current = false; }}>
        <Wave path={path} />
        {cuts.map(([a, b]) => <div key={a} className="sel" style={{ ...width(a, b), opacity: 0.6 }} />)}
        {range && <div className="sel" style={{ ...width(...range), background: "var(--ember)" }} />}
      </div>
      <div className="row">
        <button type="button" className="btn" disabled={busy || !range || Math.abs(range[1] - range[0]) < 20} onClick={() => safe(async (a, b) => { if (a === b) return notify("Seçim aynı sessiz noktaya denk geldi. Aralığı genişletin.", true); await set({ cuts: [...cuts, [a, b]].sort((x, y) => x[0]! - y[0]!), gaps, audio_sha256: clip.audio_sha256 }, "Kesim"); })}>Seçileni kes</button>
        <button type="button" className="btn" disabled={busy || !range} onClick={() => safe(async (a) => set({ cuts, gaps: [...gaps, [a, 300]].sort((x, y) => x[0]! - y[0]!), audio_sha256: clip.audio_sha256 }, "Boşluk"))}>Buraya 0,3 sn boşluk ekle</button>
        {(cuts.length > 0 || gaps.length > 0) && <button type="button" className="btn quiet" disabled={busy} onClick={() => set({ cuts: [], gaps: [], audio_sha256: null }, "Kesimleri kaldır")}>Kesim ve boşlukları kaldır ({cuts.length + gaps.length})</button>}
        <span className="muted">{range ? `${range.map((ms) => Math.round(ms)).sort((a, b) => a - b).join(" ile ")} ms arası` : "Uçlar en yakın sessizliğe oturur."}</span>
      </div>
    </div>
  );
}
