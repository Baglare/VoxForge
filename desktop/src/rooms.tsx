import { useState } from "react";
import { api, form, type Dict } from "./api";
import { Check, Empty, EngineSelect, Field, FileButton, Finished, go, Head, LanguageSelect, Loading, PlayButton, Problem, Rate, Select, Tabs, useAction, useApp, useView, Wave } from "./ui";

export function Rooms({ path }: { path: string[] }) { return path[0] ? <Room key={path[0]} id={path[0]} /> : <Lobby />; }

/** Library voices and character versions under one name. */
export function voiceChoices(view: Dict | null, state: Dict): [string, string][] {
  return [...(view?.voices ?? []).map((v: Dict) => [v.key, v.name] as [string, string]), ...(view?.characters ?? []).flatMap((c: Dict) => c.versions.map((v: Dict) => [`version:${c.id}:${v.id}`, `${c.name}, ${state.languages[v.language] ?? v.language}, ${state.styles[v.style]}`] as [string, string]))];
}

function Lobby() {
  const { view, error, reload } = useView("rooms"), [tab, setTab] = useState("casting");
  return (
    <>
      <Head title="Dinleme odası" text="Sesler harflerle ve karışık sırada gelir. Hangisinin hangisi olduğunu puanladıktan sonra görürsünüz; böylece ada değil sese karar verirsiniz." />
      <div className="split">
        <section>
          <h2>Karşılaştırmalar</h2>
          {error ? <Problem text={error} retry={reload} /> : !view ? <Loading /> : view.items.length ? view.items.map((r: Dict) => (
            <a key={r.id} className="project" href={`#/dinleme/${r.id}`}><b>{r.title}</b><span className={r.state === "closed" ? "good" : "warn"}>{r.state === "closed" ? (r.decision ? `Karar: ${r.decision.name ?? "hiçbiri"}` : "Adlar açıldı") : r.state === "listening" ? `${r.rated} / ${r.total} puanlandı` : "Sesler hazırlanıyor"}</span><span className="muted">{r.kind_label}{r.mock ? ", test sesi" : ""}, {new Date(r.created_at).toLocaleDateString("tr")}</span></a>
          )) : <Empty title="Henüz karşılaştırma yok">Sağdan iki ses seçin ve aynı cümleyi ikisinden dinleyin.</Empty>}
        </section>
        <aside className="panel stack">
          <h2>Yeni karşılaştırma</h2>
          <Tabs value={tab} onChange={setTab} items={[["casting", "Ses seçimi"], ["calibration", "Karakter ayarı"], ["scene", "Sahne"]]} />
          {tab === "casting" ? <Casting /> : tab === "calibration" ? <Calibration steps={view?.steps ?? {}} limit={view?.limit ?? 12} /> : <Scene />}
        </aside>
      </div>
    </>
  );
}

const usable = (state: Dict) => (state.engines.find((e: Dict) => e.id === state.default_engine)?.runnable ? state.default_engine : "mock") as string;

function Casting() {
  const { state } = useApp(), voices = useView("voices"), { busy, run } = useAction(), engine = usable(state);
  const [title, setTitle] = useState(""), [texts, setTexts] = useState([{ text: "Beni dinle, vaktimiz az. Kapı kapanmadan çıkmalıyız.", language: "tr" }]), [items, setItems] = useState([{ engine, voice: "" }, { engine, voice: "" }]);
  const choices = voiceChoices(voices.view, state), name = (item: Dict, i: number) => choices.find(([key]) => key === item.voice)?.[1] ?? `Aday ${i + 1}`, needs = (item: Dict) => state.engines.find((e: Dict) => e.id === item.engine)?.needs_reference;
  const change = (at: number, part: Dict) => setItems(items.map((item, i) => (i === at ? { ...item, ...part } : item)));
  return (
    <>
      <Field label="Başlık"><input value={title} placeholder="Kaptanın sesi" onChange={(e) => setTitle(e.target.value)} /></Field>
      {texts.map((item, i) => <div key={i} className="stack" style={{ gap: 6 }}><Field label={`${i + 1}. cümle`}><textarea className="spoken" value={item.text} onChange={(e) => setTexts(texts.map((x, j) => (j === i ? { ...x, text: e.target.value } : x)))} /></Field><LanguageSelect value={item.language} onChange={(language) => setTexts(texts.map((x, j) => (j === i ? { ...x, language } : x)))} /></div>)}
      <div className="row">{texts.length < 3 && <button type="button" className="btn quiet" onClick={() => setTexts([...texts, { text: "", language: "en" }])}>Cümle ekle</button>}{texts.length > 1 && <button type="button" className="btn quiet" onClick={() => setTexts(texts.slice(0, -1))}>Son cümleyi çıkar</button>}</div>
      {voices.view && !choices.length && items.some(needs) && <p className="note">Kütüphanede ses yok. Önce <a href="#/sesler/studyo">Kayıt stüdyosunda</a> bir ses kaydedin ya da adayların modelini Deneme sesi yapın.</p>}
      {items.map((item, i) => <fieldset key={i} className="plain"><legend>{i + 1}. aday</legend><EngineSelect label="Model" value={item.engine} onChange={(next) => change(i, { engine: next })} />{item.engine !== "mock" && <Select label="Ses" value={item.voice} onChange={(voice) => change(i, { voice })} options={[["", "Ses seçin"], ...choices]} />}</fieldset>)}
      <div className="row">{items.length < 4 && (items.length + 1) * texts.length <= 12 && <button type="button" className="btn quiet" onClick={() => setItems([...items, { engine, voice: "" }])}>Aday ekle</button>}{items.length > 2 && <button type="button" className="btn quiet" onClick={() => setItems(items.slice(0, -1))}>Son adayı çıkar</button>}</div>
      <div><button type="button" className="btn main" disabled={busy || !title.trim() || texts.some((x) => !x.text.trim()) || items.some((x) => needs(x) && !x.voice)} onClick={() => run(async () => { const made = await api("rooms", { kind: "casting", title, texts, candidates: items.map((x, i) => ({ name: name(x, i), engine: x.engine, voice: x.voice || null, seed: x.engine === "mock" ? i + 1 : null })) }); go(`dinleme/${made.room}`); })}>{items.length * texts.length} kısa ses üret</button></div>
      <p className="muted">Bu, hiçbir projedeki sesi değiştirmez.</p>
    </>
  );
}

function Calibration({ steps, limit }: { steps: Record<string, string>; limit: number }) {
  const { state } = useApp(), voices = useView("voices"), { busy, run } = useAction(), [voice, setVoice] = useState(""), [picked, setPicked] = useState<string[]>(["cfg_low"]), [languages, setLanguages] = useState<string[]>(["tr"]);
  const ready = state.engines.find((e: Dict) => e.id === "voxcpm2")?.runnable;
  return (
    <>
      <p className="muted">Bir sesin şimdiki ayarını en çok iki değişiklikle karşılaştırır. Metinler hazırdır, toplam {limit} sesi geçmez.</p>
      <Select label="Ses" value={voice} onChange={setVoice} options={[["", "Ses seçin"], ...voiceChoices(voices.view, state)]} />
      <fieldset className="plain"><legend>Denenecek değişiklik</legend>{Object.entries(steps).filter(([key]) => key !== "current").map(([key, label]) => <Check key={key} label={label} checked={picked.includes(key)} disabled={!picked.includes(key) && picked.length > 1} onChange={(on) => setPicked(on ? [...picked, key] : picked.filter((x) => x !== key))} />)}</fieldset>
      <fieldset className="plain"><legend>Dil</legend>{Object.entries(state.languages as Record<string, string>).filter(([key]) => ["tr", "en"].includes(key)).map(([key, label]) => <Check key={key} label={label} checked={languages.includes(key)} onChange={(on) => setLanguages(on ? [...languages, key] : languages.filter((x) => x !== key))} />)}</fieldset>
      {!ready && <p className="note">Ayar karşılaştırması VoxCPM2 ister. Model hazır olunca açılır.</p>}
      <div><button type="button" className="btn main" disabled={busy || !ready || !voice || !picked.length || !languages.length} onClick={() => run(async () => { const made = await api("rooms", { kind: "calibration", title: `${voiceChoices(voices.view, state).find(([key]) => key === voice)?.[1]} için ayar`, engine: "voxcpm2", voice, controls: {}, seed: 1234, choices: ["current", ...picked], languages }); go(`dinleme/${made.room}`); })}>Karşılaştırmayı hazırla</button></div>
      <p className="muted">Beğenilen ayar kendiliğinden varsayılan olmaz.</p>
    </>
  );
}

function Scene() {
  const { state } = useApp(), { busy, run } = useAction(), projects = useView<Dict[]>("projects"), [engine, setEngine] = useState(usable(state)), [slug, setSlug] = useState(""), [from, setFrom] = useState(0);
  const ready = (projects.view ?? []).filter((p) => p.counts?.done > 0);
  return (
    <>
      <p className="muted">Çok karakterli bir bölümü üç hâliyle dinleyin: ham kayıtlar, şimdiki düzenleme ve editörde seçtiğiniz ses sonu işlemi.</p>
      <Select label="Proje" value={slug} onChange={setSlug} options={[["", ready.length ? "Seçin" : "Sesi hazır proje yok"], ...ready.map((p) => [p.slug, p.name] as [string, string])]} />
      <Field label="Başlangıç (saniye)"><input type="number" min={0} step={5} value={from} onChange={(e) => setFrom(Math.max(0, Number(e.target.value)))} /></Field>
      <div><button type="button" className="btn main" disabled={busy || !slug} onClick={() => run(async () => { const length = (await api(`editor/${slug}`)).length_ms as number, start = Math.min(from * 1000, Math.max(0, length - 1000)); const made = await api(`scene/${slug}/room`, { start_ms: start, end_ms: Math.min(length, start + 90_000) }); go(`dinleme/${made.room}`); })}>90 saniyeye kadar dinle</button></div>
      <details><summary>Hazır sahne dosyası al</summary><div className="stack"><p className="muted">Rolleri, replikleri ve duraklamaları içeren JSON yeni bir oyun projesi açar. Örnek: examples/scene/gozlemevi_tr.json</p><EngineSelect value={engine} onChange={setEngine} /><FileButton label="Sahne dosyası seç" accept=".json" disabled={busy} onFile={(scene) => run(async () => go(`oyun/${encodeURIComponent((await api("scene", form({ scene, engine }))).slug)}`), "Sahne projesi açıldı")} /></div></details>
    </>
  );
}

function Room({ id }: { id: string }) {
  const { state } = useApp(), { view, error, reload } = useView(`rooms/${id}`, (v) => v.state === "planned"), { busy, run } = useAction(), [notes, setNotes] = useState<Record<string, string>>({}), [why, setWhy] = useState(""), [sheet, setSheet] = useState<{ name: string; ticket: string } | null>(null);
  if (error && !view) return <Problem text={error} retry={reload} />;
  if (!view) return <Loading />;
  const working = state.tasks.find((x: Dict) => x.project === `dinleme/${id}`), closed = view.state === "closed", waiting = !closed && view.state !== "listening";
  const rate = (clip: Dict, scores: Dict, note = notes[clip.id] ?? clip.note) => run(async () => { await api(`rooms/${id}`, { action: "rate", clip: clip.id, scores: { ...clip.scores, ...scores }, note }); await reload(); });
  return (
    <>
      <Head title={view.title} text={closed ? "Adlar açıldı. Puanlar artık değişmez." : waiting ? "Sesler sırayla üretiliyor; bitince burada açılır." : `${view.rated} / ${view.total} ses puanlandı. Hepsi bitince adları açabilirsiniz.`}>
        <a className="btn" href="#/dinleme">Bütün karşılaştırmalar</a>
        {closed && (sheet ? <Finished {...sheet} /> : <button type="button" className="btn" disabled={busy} onClick={() => run(async () => setSheet(await api(`rooms/${id}`, { action: "sheet" })))} title="Ayarlar, tohumlar, dosya özetleri ve puanlar">Dökümü al</button>)}
        {!closed && !waiting && <button type="button" className="btn main" disabled={busy || view.rated < view.total} title={view.rated < view.total ? "Önce bütün sesleri puanlayın" : undefined} onClick={() => run(async () => { await api(`rooms/${id}`, { action: "close" }); await reload(); }, "Adlar açıldı")}>Adları aç</button>}
      </Head>
      {view.mock && <p className="warn" style={{ marginBottom: 14 }}>Bu sesler deneme bipidir. Buradaki karar insan kabulü sayılmaz.</p>}
      {waiting && (working ? <progress value={working.progress ?? undefined} max={1} aria-label="Sesler hazırlanıyor" /> : <div className="row"><p className="muted">{view.total} sesin bir bölümü eksik.</p><button type="button" className="btn main" disabled={busy} onClick={() => run(async () => { await api(`rooms/${id}`, { action: "make" }); await reload(); }, "Eksik sesler üretiliyor")}>Kaldığı yerden sür</button></div>)}
      {closed && <Result view={view} busy={busy} why={why} setWhy={setWhy} decide={(candidate) => run(async () => { await api(`rooms/${id}`, { action: "decide", candidate, note: why }); await reload(); }, "Karar kaydedildi")} />}
      {view.texts.map((text: Dict) => (
        <section key={text.id} className="blind">
          <p className="spoken" lang={text.language}>{text.text}</p>
          <div className="booths">{text.clips.map((clip: Dict) => (
            <article key={clip.id} className={clip.scores ? "booth done" : "booth"}>
              <header><b className="letter" aria-label={`Ses ${clip.letter}`}>{clip.letter}</b><PlayButton ticket={clip.audio} text={`Ses ${clip.letter}`} who={view.title} label={`Ses ${clip.letter} dinle`} />{closed && <span className="info">{clip.candidate}</span>}</header>
              <Wave fit solid ticket={clip.audio} text={`Ses ${clip.letter}`} who={view.title} />
              {!closed ? <>{Object.entries(view.score_labels as Record<string, string>).map(([key, label]) => <Rate key={key} name={`${clip.id}-${key}`} label={label} value={clip.scores?.[key]} onChange={(value) => void rate(clip, { [key]: value })} />)}
                <Field label="Not"><input value={notes[clip.id] ?? clip.note ?? ""} onChange={(e) => setNotes({ ...notes, [clip.id]: e.target.value })} onBlur={() => clip.scores && notes[clip.id] !== undefined && notes[clip.id] !== clip.note && void rate(clip, {})} /></Field></>
                : <p className="muted">{Object.entries(clip.scores ?? {}).map(([key, value]) => `${view.score_labels[key]} ${value}`).join(", ")}{clip.note ? `. ${clip.note}` : ""}</p>}
            </article>
          ))}</div>
        </section>
      ))}
    </>
  );
}

function Result({ view, busy, why, setWhy, decide }: { view: Dict; busy: boolean; why: string; setWhy(value: string): void; decide(candidate: number | null): void }) {
  const d = view.decision, project = view.about?.project as string | undefined;
  return (
    <section className="stack" style={{ marginBottom: 26 }}>
      <div className="scroll"><table><thead><tr><th>Aday</th>{Object.values(view.score_labels as Record<string, string>).map((label) => <th key={label}>{label}</th>)}<th /></tr></thead><tbody>{view.result.map((item: Dict) => <tr key={item.id}><td><b>{item.name}</b>{item.notes.map((note: string, i: number) => <div key={i} className="muted">{note}</div>)}</td>{Object.keys(view.score_labels).map((key) => <td key={key}>{item.averages[key]?.toLocaleString("tr") ?? "puan yok"}</td>)}<td><button type="button" className={d?.candidate === item.id ? "btn main" : "btn"} disabled={busy} onClick={() => decide(item.id)}>{d?.candidate === item.id ? "Seçildi" : "Bunu seç"}</button></td></tr>)}</tbody></table></div>
      <div className="row end"><Field label="Kararın nedeni"><input value={why} placeholder={d?.note || "İsteğe bağlı"} onChange={(e) => setWhy(e.target.value)} /></Field><button type="button" className="btn quiet" disabled={busy} onClick={() => decide(null)}>Hiçbiri olmadı</button></div>
      {d && <p className={d.human_accepted ? "good" : "muted"}>{d.candidate === null ? "Hiçbiri seçilmedi." : d.human_accepted ? `${d.name} dinlenerek seçildi.` : `${d.name} seçildi, fakat test sesi olduğu için kabul sayılmaz.`}{d.human_accepted && !d.enough_for_default ? " Varsayılan yapmak için dinlenen örnek sayısı az." : ""} Projeleriniz değişmedi.</p>}
      {d && view.kind === "pronunciation" && project && <p><a href={`#/oyun/${encodeURIComponent(project)}/karakter`}>Okunuşu projenin sözlüğüne ekleyin</a></p>}
      {d && view.kind === "casting" && <p className="muted">Bu sesi kullanmak için projenin Karakter ve dil adımında karaktere atayın.</p>}
    </section>
  );
}
