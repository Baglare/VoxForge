import { useState } from "react";
import { api, clock, form, task, type Dict } from "./api";
import { Inspection, RecordingStudio } from "./recording";
import { Check, Empty, Field, FileButton, Head, LanguageSelect, Loading, pairs, Problem, Select, Strip, Tabs, useAction, useApp, useView, VoiceSelect } from "./ui";

export function Voices({ path }: { path: string[] }) {
  const view = useView("voices"), [tab, setTab] = useState(path[0] ?? "kayitlar");
  return (
    <>
      <Head title="Ses kütüphanesi" text="Yalnız kendi sesinizi, izinli veya lisanslı bir sesi ekleyin. Sesler bu bilgisayardan çıkmaz." />
      <Tabs value={tab} onChange={setTab} items={[["kayitlar", "Kayıtlı sesler"], ["studyo", "Kayıt stüdyosu"], ["tasarim", "Ses tasarla"], ["karakterler", "Karakterler"]]} />
      {view.error ? <Problem text={view.error} retry={view.reload} /> : !view.view ? <Loading />
        : tab === "studyo" ? <RecordingStudio characters={view.view.characters} reload={view.reload} /> : tab === "tasarim" ? <Design reload={view.reload} /> : tab === "karakterler" ? <Characters view={view.view} reload={view.reload} /> : <Saved view={view.view} reload={view.reload} />}
    </>
  );
}

function Saved({ view, reload }: { view: Dict; reload(): Promise<void> }) {
  const { busy, run } = useAction(), [name, setName] = useState(""), [ok, setOk] = useState(false), [open, setOpen] = useState("");
  return (
    <div className="split">
      <section>
        {view.voices.map((item: Dict, i: number) => (
          <Strip key={item.key} ticket={item.audio} text={item.name} who={item.kind === "design" ? "Tasarım" : "Kayıt"} color={`var(--v${i % 8})`} open={open === item.key}
            info={<><span>{clock(item.seconds)}</span>{item.warning && <span className="warn">{item.warning}</span>}{item.description && <span>{item.description}</span>}</>}
            side={<button type="button" className="btn quiet" aria-expanded={open === item.key} onClick={() => setOpen(open === item.key ? "" : item.key)}>Düzenle</button>}>
            <Edit item={item} reload={async () => { setOpen(""); await reload(); }} />
          </Strip>
        ))}
        {!view.voices.length && <Empty title="Kütüphane boş">Sağdan temiz, tek kişilik bir kayıt ekleyin. 10–30 saniye yeterli.</Empty>}
        {view.broken > 0 && <p className="warn" style={{ marginTop: 12 }}>{view.broken} ses profili eksik dosya yüzünden listelenmedi.</p>}
      </section>
      <aside className="panel stack">
        <h2>Ses ekle</h2>
        <Field label="Ad"><input value={name} onChange={(e) => setName(e.target.value)} /></Field>
        <Check label="Bu ses bana ait veya kullanma iznim var" checked={ok} onChange={setOk} />
        <FileButton main label={busy ? "Hazırlanıyor…" : "Kayıt dosyası seç"} accept=".wav,.mp3,.flac,.m4a,.ogg" disabled={busy || !ok || !name.trim()} onFile={(audio) => run(async () => { await api("voices", form({ name, permission: ok, audio })); setName(""); setOk(false); await reload(); }, "Ses eklendi")} />
        <p className="muted">Müzik, yankı ve başka konuşan olmasın. Özgün dosya saklanır.</p>
      </aside>
    </div>
  );
}

function Edit({ item, reload }: { item: Dict; reload(): Promise<void> }) {
  const { busy, run } = useAction(), [name, setName] = useState(item.name as string), [ask, setAsk] = useState<Dict | null>(null), [typed, setTyped] = useState(""), [force, setForce] = useState(false), [report, setReport] = useState<Dict | null>(null);
  return (
    <div className="stack">
      <div className="row end"><Field label="Ad"><input value={name} onChange={(e) => setName(e.target.value)} /></Field><button type="button" className="btn" disabled={busy || !name.trim() || name === item.name} onClick={() => run(async () => { await api("voices/rename", { key: item.key, name }); await reload(); }, "Ad değişti")}>Adı kaydet</button></div>
      {item.text && <p className="muted">Örnek metin: <span style={{ fontFamily: "var(--spoken)" }}>{item.text}</span></p>}
      <div><button type="button" className="btn" disabled={busy} onClick={() => run(async () => setReport(await api("inspect", { voice: item.key })))}>{busy ? "Ölçülüyor…" : "Kaydın uygunluğunu ölç"}</button></div>
      {report && <Inspection report={report} />}
      {!ask ? <div><button type="button" className="btn danger" onClick={() => run(async () => setAsk(await api("voices/usages", { key: item.key })))}>Sesi kaldır</button></div> : (
        <div className="stack note">
          <p>Ses VoxForge çöp klasörüne taşınır; projelerdeki kopyalar kalır.{ask.text && ` Kullanıldığı yer: ${ask.text}.`}</p>
          <Field label={`Onaylamak için ${ask.token} yazın`}><input value={typed} onChange={(e) => setTyped(e.target.value)} /></Field>
          {ask.text && <Check label="Bağlı projelere rağmen kaldır" checked={force} onChange={setForce} />}
          <div className="row"><button type="button" className="btn danger" disabled={busy || typed.trim() !== ask.token} onClick={() => run(async () => { await api("voices/delete", { key: item.key, confirmation: typed, force }); await reload(); }, "Ses çöp klasörüne taşındı")}>Kaldır</button><button type="button" className="btn quiet" onClick={() => setAsk(null)}>Vazgeç</button></div>
        </div>
      )}
    </div>
  );
}

function Design({ reload }: { reload(): Promise<void> }) {
  const { state } = useApp(), { busy, run } = useAction(), ready = state.engines.find((item: Dict) => item.id === "voxcpm2")?.runnable;
  const [description, setDescription] = useState(""), [text, setText] = useState("Rüzgâr dindi. Şimdi beni iyi dinle."), [seed, setSeed] = useState(42), [made, setMade] = useState<Dict[]>([]), [name, setName] = useState("");
  return (
    <div className="split">
      <section className="stack">
        {!ready && <p className="note">Ses tasarımı VoxCPM2 ister. Model hazır olunca bu ekran çalışır.</p>}
        <Field label="Nasıl bir ses?" hint="Yaş, ton ve tavrı yazın. Gerçek bir kişinin adını yazmayın."><input value={description} placeholder="Orta yaşlı, alçak ve sakin bir kadın sesi" onChange={(e) => setDescription(e.target.value)} /></Field>
        <Field label="Deneme sözü"><textarea className="spoken" value={text} onChange={(e) => setText(e.target.value)} /></Field>
        <div className="row"><button type="button" className="btn main" disabled={busy || !ready || !description.trim() || !text.trim()} onClick={() => run(async () => { const result = await task(await api("design", { description, text, seed })); setMade([{ ...result, text }, ...made]); setSeed(seed + 1); }, "Örnek hazır")}>{busy ? "Üretiliyor…" : "Örnek üret"}</button><span className="muted">Her deneme farklı bir ses verir.</span></div>
        {made.map((item) => <Strip key={item.id} ticket={item.audio} text={item.text} who={`Örnek ${item.seed}`} color="var(--v3)" side={<button type="button" className="btn" disabled={busy || !name.trim()} onClick={() => run(async () => { await api(`design/${item.id}`, { name }); setName(""); await reload(); }, "Tasarım kaydedildi")}>Kaydet</button>} />)}
      </section>
      <aside className="panel stack"><h2>Beğendiğiniz örneği adlandırın</h2><Field label="Ad"><input value={name} onChange={(e) => setName(e.target.value)} /></Field><p className="muted">Kaydedilen ses sabittir. Aynı ses oyunda, kitapta ve dublajda kullanılır.</p></aside>
    </div>
  );
}

function Characters({ view, reload }: { view: Dict; reload(): Promise<void> }) {
  const { state } = useApp(), { busy, run } = useAction(), [name, setName] = useState(""), [open, setOpen] = useState(""), [used, setUsed] = useState<{ card: string; places: Dict[]; remove: boolean } | null>(null);
  const look = (card: Dict, remove: boolean) => run(async () => setUsed({ card: card.id, places: await api(`characters/${card.id}/usage`), remove }));
  return (
    <div className="split">
      <section className="stack">
        {view.characters.map((card: Dict, i: number) => (
          <article key={card.id} className="panel stack" style={{ "--hue": `var(--v${i % 8})` } as React.CSSProperties}>
            <div className="row"><h2 className="grow" style={{ color: "var(--hue)" }}>{card.name}</h2><button type="button" className="btn quiet" aria-expanded={open === card.id} onClick={() => setOpen(open === card.id ? "" : card.id)}>Ses sürümü ekle</button><button type="button" className="btn quiet" disabled={busy} onClick={() => look(card, false)}>Nerede kullanılıyor?</button><button type="button" className="btn quiet danger" disabled={busy} onClick={() => look(card, true)}>Arşivle</button></div>
            {used && used.card === card.id && <div className="note stack"><p>{used.places.length ? `Kullanan projeler: ${[...new Set(used.places.map((p) => p.project))].join(", ")}. Projelerdeki ses kopyaları aynen kalır.` : "Hiçbir projede kullanılmıyor."}</p><div className="row">{used.remove && <button type="button" className="btn danger" disabled={busy} onClick={() => run(async () => { await api("characters", { action: "archive", card: card.id }); setUsed(null); await reload(); }, "Karakter arşivlendi")}>Karakteri arşivle</button>}<button type="button" className="btn quiet" onClick={() => setUsed(null)}>Kapat</button></div></div>}
            {card.description && <p className="muted">{card.description}</p>}
            {card.versions.map((version: Dict) => (
              <Strip key={version.id} ticket={version.audio} text={version.transcript || `${state.styles[version.style]} ses`} who={card.name} color={`var(--v${i % 8})`} info={<><span>{state.languages[version.language] ?? version.language}</span><span>{state.styles[version.style]}</span><span>{state.permissions.voice[version.permission]}</span></>}
                side={card.preferred?.[version.language] === version.id ? <span className="good">Tercih edilen</span> : <button type="button" className="btn quiet" disabled={busy} onClick={() => run(async () => { await api("characters", { action: "prefer", card: card.id, language: version.language, version: version.id }); await reload(); }, "Tercih kaydedildi")}>Tercih et</button>} />
            ))}
            {open === card.id && <Version card={card} voices={view.voices} done={async () => { setOpen(""); await reload(); }} />}
          </article>
        ))}
        {!view.characters.length && <Empty title="Karakter kartı yok">Kart, bir karakterin farklı dil ve duygulardaki seslerini bir arada tutar. Yönetmen konuşanı bu kartlardan tanır.</Empty>}
      </section>
      <aside className="panel stack"><h2>Karakter aç</h2><Field label="Ad"><input value={name} onChange={(e) => setName(e.target.value)} /></Field><div><button type="button" className="btn main" disabled={busy || !name.trim()} onClick={() => run(async () => { await api("characters", { action: "create", name }); setName(""); await reload(); }, "Karakter açıldı")}>Karakter aç</button></div></aside>
    </div>
  );
}

function Version({ card, voices, done }: { card: Dict; voices: Dict[]; done(): Promise<void> }) {
  const { state } = useApp(), { busy, run } = useAction(), [value, setValue] = useState({ voice: "", language: "tr", style: "neutral", permission: "", source: "" });
  const set = (change: Partial<typeof value>) => setValue({ ...value, ...change });
  return (
    <div className="stack">
      <div className="row"><VoiceSelect value={value.voice} onChange={(voice) => set({ voice })} voices={voices} /><LanguageSelect value={value.language} onChange={(language) => set({ language })} /><Select label="Duygu" value={value.style} onChange={(style) => set({ style })} options={pairs(state.styles)} /></div>
      <div className="row"><Select label="Kullanım izni" value={value.permission} onChange={(permission) => set({ permission })} options={[["", "Seçin"], ...Object.entries(state.permissions.voice as Record<string, string>)]} /><Field label="Kaynak notu"><input value={value.source} onChange={(e) => set({ source: e.target.value })} placeholder="İzin veya lisansın kaydı" /></Field></div>
      <div><button type="button" className="btn main" disabled={busy || !value.voice || !value.permission} onClick={() => run(async () => { await api("characters", { action: "version", card: card.id, ...value }); await done(); }, "Ses sürümü eklendi")}>Sürümü ekle</button></div>
    </div>
  );
}
