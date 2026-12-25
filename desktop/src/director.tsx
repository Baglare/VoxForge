import { useState } from "react";
import { api, task, type Dict } from "./api";
import { ProjectRow, NoProjects } from "./home";
import { Check, Field, Head, LanguageSelect, Loading, pairs, PickBar, Problem, Select, Strip, useAction, useApp, useView } from "./ui";

export function ProjectPicker({ page, title, text }: { page: string; title: string; text: string }) {
  const projects = useView<Dict[]>("projects");
  return (
    <><Head title={title} text={text} />
      {projects.error ? <Problem text={projects.error} retry={projects.reload} /> : !projects.view ? <Loading /> : projects.view.length ? projects.view.map((item) => <ProjectRow key={item.slug} item={item} to={page} />)
        : <NoProjects>Önce bir kitap veya oyun projesi açın. <a className="btn" href="#/kitap">Kitap ve dublaj</a></NoProjects>}</>
  );
}

const STATUS: Record<string, [string, string]> = { suggested: ["Öneri", "warn"], approved: ["Onaylı", "good"], rejected: ["Reddedildi", "muted"] };

export function DirectorPage({ path }: { path: string[] }) {
  return path[0] ? <Plan slug={path[0]} /> : <ProjectPicker page="yonetmen" title="Yönetmen" text="Kimin konuştuğunu, duyguyu ve duraklamayı önerir. Siz onaylamadan hiçbir satır değişmez." />;
}

function Plan({ slug }: { slug: string }) {
  const { state } = useApp(), project = useView(`plan/${slug}`), { view, error, reload } = useView(`director/${slug}`), { busy, run } = useAction();
  const [picked, setPicked] = useState<Set<number>>(new Set()), [open, setOpen] = useState(0), [only, setOnly] = useState("all"), [model, setModel] = useState(""), [style, setStyle] = useState(false), [skipped, setSkipped] = useState<Dict | null>(null);
  if (error && !view) return <Problem text={error} retry={reload} />;
  if (!view) return <Loading />;
  const act = (body: Dict, done?: string) => run(async () => { let result = await api(`director/${slug}`, body); if (result.lane) result = await task(result); await reload(); return result; }, done);
  const lines = (view.lines as Dict[]).filter((line) => only === "all" || (only === "open" ? line.entry && line.status === "suggested" : only === "unsure" ? line.entry && line.status === "suggested" && line.entry.confidence < 0.7 : line.status === only));
  const chosen = lines.filter((line) => picked.has(line.segment_id)).map((line) => line.segment_id as number), speakers = [state.director.narrator as string, ...new Set([...view.characters, ...view.voices.map((v: Dict) => v.name), ...view.lines.map((line: Dict) => line.entry?.speaker).filter((name: string | null) => name && name !== state.director.narrator)] as string[])];
  const experimental = view.controls.emotion === "experimental", empty = view.lines.every((line: Dict) => !line.entry);
  return (
    <>
      <Head title={project.view ? `${project.view.name}: Yönetmen` : "Yönetmen"} text="Öneriler metni değiştirmez. Onay, konuşanı, dili ve duraklamayı uygular; duygu bu motorda not olarak kalabilir.">
        {project.view && <a className="btn" href={`#/${project.view.kind === "game" ? "oyun" : "kitap"}/${encodeURIComponent(slug)}/karakter`}>Projeye dön</a>}
        <button type="button" className="btn" disabled={busy || !view.history.undo} title={view.history.undo ?? ""} onClick={() => act({ action: "undo" }, "Geri alındı")}>Geri al</button>
        <button type="button" className="btn" disabled={busy || !view.history.redo} title={view.history.redo ?? ""} onClick={() => act({ action: "redo" }, "Yinelendi")}>Yinele</button>
        <button type="button" className="btn main" disabled={busy} onClick={() => act({ action: "analyse" }, "Öneriler hazır")}>Metni incele</button>
      </Head>
      <div className="row end" style={{ marginBottom: 14 }}>
        <Select label="Göster" value={only} onChange={setOnly} options={[["all", "Bütün satırlar"], ["open", "Onay bekleyenler"], ["unsure", "Emin olunamayanlar"], ["approved", "Onaylılar"], ["rejected", "Reddedilenler"]]} />
        <Select label="Yerel dil modeli (isteğe bağlı)" value={model} onChange={setModel} options={[["", view.models.length ? "Kullanma" : "Bilgisayarda model yok"], ...view.models.map((m: Dict) => [m.name, m.name] as [string, string])]} />
        <button type="button" className="btn" disabled={busy || !model} onClick={() => act({ action: "model", model, segments: chosen.length ? chosen : null }, "Model önerileri geldi")}>{busy ? "Çalışıyor…" : "Modelden öneri al"}</button>
      </div>
      <PickBar total={lines.length} picked={chosen.length} onAll={(on) => setPicked(new Set(on ? lines.map((line) => line.segment_id) : []))}>
        <button type="button" className="btn main" disabled={busy || !chosen.length} onClick={async () => { const result = await act({ action: "approve", segments: chosen, use_style: style && experimental }); if (result) setSkipped(result); }}>Onayla ve uygula</button>
        <button type="button" className="btn" disabled={busy || !chosen.length} onClick={() => act({ action: "status", segments: chosen, status: "rejected" }, "Reddedildi")}>Reddet</button>
        <Check label="Duyguyu stil yönergesi olarak uygula (deneysel)" checked={style && experimental} disabled={!experimental} onChange={setStyle} />
      </PickBar>
      {skipped && <div className="note stack" role="status"><p>{skipped.approved} satır uygulandı{skipped.skipped.length ? `, ${skipped.skipped.length} satır açık kaldı:` : "."}</p>{skipped.skipped.slice(0, 8).map((item: Dict, i: number) => <p key={i} className="muted">{item.reason}</p>)}</div>}
      {empty && <p className="note" style={{ marginBottom: 12 }}>Henüz öneri yok. «Metni incele» kurallarla çalışır ve model istemez.</p>}
      {lines.map((line) => {
        const entry = line.entry, tone = line.status ? STATUS[line.status]! : null;
        return (
          <Strip key={line.segment_id} ticket={line.audio} text={line.source_text} who={entry ? entry.speaker ?? "Konuşan belirsiz" : "Öneri yok"} color={entry?.speaker ? `var(--v${speakers.indexOf(entry.speaker) % 8})` : "var(--muted)"} open={open === line.segment_id} picked={picked.has(line.segment_id)} lang={line.language}
            onPick={(on) => setPicked((old) => { const next = new Set(old); if (on) next.add(line.segment_id); else next.delete(line.segment_id); return next; })}
            info={entry && <><span>{state.director.kinds[entry.kind]}</span>{entry.emotion && <span>{state.director.emotions[entry.emotion]}</span>}{entry.delivery !== "normal" && <span>{state.director.deliveries[entry.delivery]}</span>}{entry.confidence < 0.7 && line.status === "suggested" && <span className="warn">Emin değil</span>}{line.outdated && <span className="bad">Metin öneriden sonra değişti</span>}</>}
            side={<>{tone && <span className={tone[1]}>{tone[0]}</span>}<button type="button" className="btn quiet" aria-expanded={open === line.segment_id} onClick={() => setOpen(open === line.segment_id ? 0 : line.segment_id)}>Düzenle</button></>}>
            <Entry key={JSON.stringify(entry)} line={line} speakers={speakers} busy={busy} act={act} />
          </Strip>
        );
      })}
    </>
  );
}

function Entry({ line, speakers, busy, act }: { line: Dict; speakers: string[]; busy: boolean; act(body: Dict, done?: string): Promise<any> }) {
  const { state } = useApp(), d = state.director, base = { speaker: d.narrator, kind: "narration", emotion: null, intensity: null, delivery: "normal", tempo: "normal", pause_after_ms: null, language: null, ...line.entry };
  const [value, setValue] = useState<Dict>(base), set = (change: Dict) => setValue({ ...value, ...change }), names = [...new Set([...speakers, base.speaker].filter(Boolean))] as string[];
  const changed = Object.fromEntries(["speaker", "kind", "emotion", "intensity", "delivery", "tempo", "pause_after_ms", "language"].filter((key) => value[key] !== base[key]).map((key) => [key, value[key]]));
  return (
    <div className="stack">
      {line.entry?.reason && <p className="muted">Gerekçe: {line.entry.reason}{line.entry.candidates?.length > 1 ? ` Adaylar: ${line.entry.candidates.join(", ")}.` : ""}</p>}
      <div className="row">
        <Select label="Konuşan" value={value.speaker ?? ""} onChange={(speaker) => set({ speaker, kind: speaker === d.narrator ? "narration" : value.kind === "narration" ? "dialogue" : value.kind })} options={[...(base.speaker ? [] : [["", "Belirsiz", true] as [string, string, boolean]]), ...names.map((n) => [n, n] as [string, string])]} />
        <Select label="Tür" value={value.kind} onChange={(kind) => set({ kind })} options={pairs(d.kinds)} />
        <Select label="Duygu" value={value.emotion ?? ""} onChange={(emotion) => set({ emotion: emotion || null, intensity: emotion ? value.intensity ?? 2 : null })} options={[["", "Belirtilmedi"], ...Object.entries(d.emotions as Record<string, string>)]} />
        <Select label="Yoğunluk" value={String(value.intensity ?? "")} disabled={!value.emotion} onChange={(v) => set({ intensity: v ? Number(v) : null })} options={[["", "Belirtilmedi"], ["1", "Hafif"], ["2", "Orta"], ["3", "Güçlü"]]} />
        <Select label="Söyleyiş" value={value.delivery} onChange={(delivery) => set({ delivery })} options={pairs(d.deliveries)} />
        <Select label="Tempo" value={value.tempo} onChange={(tempo) => set({ tempo })} options={pairs(d.tempos)} />
        <Field label="Sonraki duraklama (ms)"><input type="number" min={0} max={5000} step={50} value={value.pause_after_ms ?? ""} onChange={(e) => set({ pause_after_ms: e.target.value === "" ? null : Number(e.target.value) })} /></Field>
        <LanguageSelect value={value.language ?? ""} onChange={(language) => set({ language: language || null })} inherit="Projeninki" />
      </div>
      <div className="row">
        <button type="button" className="btn main" disabled={busy || !Object.keys(changed).length} onClick={() => act({ action: "edit", segment: line.segment_id, changes: changed }, "Plan kaydedildi")}>Planı kaydet</button>
        {line.entry?.pieces?.length > 1 && <button type="button" className="btn" disabled={busy} onClick={() => act({ action: "split", segment: line.segment_id }, "Satır bölündü")}>Konuşana göre böl</button>}
        {line.split_from && <button type="button" className="btn" disabled={busy} onClick={() => act({ action: "join", segment: line.segment_id }, "Satır birleştirildi")}>Bölmeyi geri birleştir</button>}
      </div>
    </div>
  );
}
