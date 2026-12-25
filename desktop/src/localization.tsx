import { useMemo, useState } from "react";
import { api, form, task, type Dict } from "./api";
import { Field, FileButton, Finished, LanguageSelect, Lazy, Loading, Problem, Select, useAction, useApp, useView } from "./ui";

const TONE: Record<string, string> = { removed: "bad", missing: "warn", outdated: "warn", no_character: "warn", no_line: "info", text_changed: "warn", stale_audio: "warn", waiting: "muted", ready: "good" };
const RESULT: Record<string, [string, string]> = { new: ["Yeni", "good"], changed: ["Değişecek", "warn"], same: ["Aynı", "muted"], error: ["Alınmaz", "bad"] };

/** A table with several languages, a Unity Localization CSV or an Unreal String Table. Looks first, writes after approval. */
export function LocalizedImport({ slug, language, done }: { slug: string; language: string; done(): Promise<void> }) {
  const { busy, run } = useAction(), [file, setFile] = useState<File | null>(null), [plan, setPlan] = useState<Dict | null>(null), [where, setWhere] = useState({ source_language: language, language: "", namespace: "", mark_removed: false });
  const look = (table: File, at = where) => run(async () => { setFile(table); setPlan(await api(`loc/${slug}/import`, form({ table, ...at }))); });
  const set = (change: Partial<typeof where>) => { const at = { ...where, ...change }; setWhere(at); if (file) void look(file, at); };
  return (
    <section className="stack">
      <p className="muted" style={{ maxWidth: "80ch" }}>Her satırda birden çok dil bulunan CSV veya JSON, Unity Localization CSV ya da Unreal String Table CSV. Anahtarlar korunur; dosyanız değişmez.</p>
      <div className="row end">
        <LanguageSelect label="Kaynak dil" value={where.source_language} onChange={(source_language) => set({ source_language })} />
        <LanguageSelect label="Tek dilli dosyanın dili" value={where.language} onChange={(code) => set({ language: code })} inherit="Kaynak dil" />
        <Field label="Tablo adı (Unity ve Unreal)"><input value={where.namespace} onChange={(e) => setWhere({ ...where, namespace: e.target.value })} onBlur={() => file && void look(file)} /></Field>
        <FileButton main={!plan} label="Çeviri tablosu seç" accept=".csv,.json" disabled={busy} onFile={(table) => void look(table)} />
      </div>
      {plan && <>
        <p>{plan.format_label}: {plan.counts.new} yeni, {plan.counts.changed} değişen, {plan.counts.same} aynı, <span className={plan.counts.error ? "bad" : ""}>{plan.counts.error} hatalı</span></p>
        {plan.warnings.map((text: string) => <p key={text} className="warn">{text}</p>)}
        {plan.removed.length > 0 && <label className="check"><input type="checkbox" checked={where.mark_removed} onChange={(e) => setWhere({ ...where, mark_removed: e.target.checked })} />Dosyada olmayan {plan.removed.length} anahtarı «silinmiş» diye işaretle (sesleri silinmez)</label>}
        <div className="row"><button type="button" className="btn main" disabled={busy || !file || !(plan.counts.new + plan.counts.changed || (where.mark_removed && plan.removed.length))} onClick={() => run(async () => { await api(`loc/${slug}/import`, form({ table: file, token: plan.token, ...where })); setPlan(null); setFile(null); await done(); }, "Çeviri tablosu alındı")}>Değişiklikleri al</button></div>
        <div className="scroll"><table><thead><tr><th>Satır</th><th>Sonuç</th><th>Kimlik</th>{plan.languages.map((code: string) => <th key={code}>{code.toUpperCase()}</th>)}</tr></thead><tbody>
          {plan.rows.slice(0, 300).map((row: Dict) => <tr key={row.row}><td>{row.row}</td><td className={RESULT[row.action]![1]}>{RESULT[row.action]![0]}{row.errors.map((text: string) => <div key={text}>{text}</div>)}</td><td>{row.line_id}{row.variant ? ` (${row.variant})` : ""}</td>{plan.languages.map((code: string) => <td key={code} className="spoken">{row.texts[code]}</td>)}</tr>)}
        </tbody></table></div>
      </>}
    </section>
  );
}

/** Source and translations side by side, with the state of each sound. */
export function Translations({ slug, language, onChange }: { slug: string; language: string; onChange(): void }) {
  const { state } = useApp(), { view, error, reload } = useView(`loc/${slug}`), { busy, run } = useAction();
  const [target, setTarget] = useState(""), [only, setOnly] = useState(""), [text, setText] = useState<Record<number, string>>({}), [plan, setPlan] = useState<Dict | null>(null), [model, setModel] = useState(""), [offers, setOffers] = useState<Record<number, string>>({}), [format, setFormat] = useState("voxforge"), [made, setMade] = useState<Dict | null>(null);
  const codes = Object.keys(state.languages), source = view?.source_language ?? language, to = target || (view?.languages.find((code: string) => code !== source) ?? codes.find((code) => code !== source)!);
  const rows = useMemo(() => ((view?.entries ?? []) as Dict[]).filter((entry) => !only || (entry.removed_at ? "removed" : entry.cells[to]?.state ?? "missing") === only), [view, only, to]);
  if (error && !view) return <Problem text={error} retry={reload} />;
  if (!view) return <Loading />;
  const both = async () => { await reload(); onChange(); }, dirty = Object.keys(text).length, counts = view.counts[to] ?? {};
  if (!view.entries.length) return (
    <div className="stack" style={{ maxWidth: 720 }}>
      <p>Bu projede çeviri tablosu yok. İki yolla başlayabilirsiniz:</p>
      <div className="row"><button type="button" className="btn main" disabled={busy || !view.without_entry.length} onClick={() => run(async () => { await api(`loc/${slug}`, { action: "adopt", source_language: language }); await both(); }, "Replikler çeviri tablosuna eklendi")}>Eldeki {view.without_entry.length} replikten tablo oluştur</button><a className="btn" href={`#/oyun/${encodeURIComponent(slug)}/ice-aktar`}>Çeviri dosyası al</a></div>
    </div>
  );
  const missing = rows.filter((entry) => ["missing", "outdated"].includes(entry.cells[to]?.state ?? "missing") && !entry.removed_at);
  return (
    <section className="stack">
      <div className="row end">
        <Select label="Hedef dil" value={to} onChange={(code) => { setTarget(code); setText({}); setOffers({}); setPlan(null); }} options={codes.filter((code) => code !== source).map((code) => [code, state.languages[code]] as [string, string])} />
        <Select label="Durum" value={only} onChange={setOnly} options={[["", `Hepsi (${view.entries.length})`], ...Object.entries(view.states as Record<string, string>).filter(([key]) => counts[key]).map(([key, label]) => [key, `${label} (${counts[key]})`] as [string, string])]} />
        <button type="button" className={dirty ? "btn main" : "btn"} disabled={busy || !dirty} onClick={() => run(async () => { for (const [id, value] of Object.entries(text)) await api(`loc/${slug}`, { action: "edit", entry: Number(id), language: to, text: value, spoken: view.entries.find((e: Dict) => e.id === Number(id))?.cells[to]?.spoken ?? "", origin: offers[Number(id)] === value ? "model" : "manual" }); setText({}); await both(); }, "Çeviriler kaydedildi")}>{dirty ? `${dirty} çeviriyi kaydet` : "Çeviriler kayıtlı"}</button>
        <button type="button" className="btn" disabled={busy || dirty > 0} onClick={() => run(async () => setPlan(await api(`loc/${slug}`, { action: "plan", languages: [source, to] })))}>Ses satırlarını güncelle</button>
      </div>
      {plan && <div className="note stack"><p>{plan.counts.new} yeni ses satırı, {plan.counts.changed} değişen, {plan.counts.same} aynı. {plan.resynthesis} satır seslendirilecek, diğer seslere dokunulmaz.{plan.skipped.length ? ` ${plan.skipped.length} kayıt atlandı (çevirisi veya karakteri yok).` : ""}</p><div className="row"><button type="button" className="btn main" disabled={busy || !(plan.counts.new + plan.counts.changed)} onClick={() => run(async () => { await api(`loc/${slug}`, { action: "lines", languages: [source, to], token: plan.token }); setPlan(null); await both(); }, "Ses satırları güncellendi")}>Uygula</button><button type="button" className="btn quiet" onClick={() => setPlan(null)}>Vazgeç</button></div></div>}
      {view.same_voice_other_language.length > 0 && <p className="note">{view.same_voice_other_language.length} karakter başka dilde de aynı ses örneğini kullanıyor. Kimliğin diller arasında korunacağı garanti değildir; dinleyerek karar verin.</p>}
      <Lazy items={rows} height={92} render={(entry) => {
        const cell = entry.cells[to], key = entry.removed_at ? "removed" : cell?.state ?? "missing";
        return (
          <article key={entry.id} className="translation">
            <div className="muted"><b>{entry.character_id || "Karakter yok"}</b> {entry.line_id}{entry.variant ? ` (${entry.variant})` : ""} <span className={TONE[key]}>{view.states[key]}</span>{cell?.origin === "model" && <span className="warn"> Model önerisi, gözden geçirin</span>}</div>
            <p className="spoken" lang={source}>{entry.source_text}</p>
            <textarea className="spoken" lang={to} aria-label={`${entry.line_id} çevirisi`} disabled={Boolean(entry.removed_at)} value={text[entry.id] ?? cell?.text ?? ""} onChange={(e) => setText({ ...text, [entry.id]: e.target.value })} />
            {entry.context && <small className="muted">{entry.context}</small>}
            {offers[entry.id] && text[entry.id] !== offers[entry.id] && <p className="offer"><span className="spoken">{offers[entry.id]}</span> <button type="button" className="btn quiet" onClick={() => setText({ ...text, [entry.id]: offers[entry.id]! })}>Öneriyi al</button></p>}
          </article>
        );
      }} />
      {!rows.length && <p className="muted">Bu duruma uyan satır yok.</p>}
      <details><summary>Dosyaya aktar</summary><div className="row end"><Select label="Biçim" value={format} onChange={setFormat} options={Object.entries(view.formats as Record<string, string>)} /><button type="button" className="btn" disabled={busy} onClick={() => run(async () => setMade(await api(`loc/${slug}`, { action: "export", format, language: format === "unreal" ? to : "" })), "Tablo hazır")}>Tabloyu yaz</button>{made && <Finished name={made.name} ticket={made.ticket} />}</div></details>
      <details><summary>Yerel modelden çeviri önerisi (deneysel)</summary><div className="stack">
        <p className="muted">Bilgisayarınızdaki dil modeli kullanılır, metin dışarı gönderilmez. Öneriler siz almadan kaydedilmez.</p>
        <div className="row end"><Select label="Model" value={model} onChange={setModel} options={[["", view.models.length ? "Seçin" : "Bilgisayarda model yok"], ...view.models.map((name: string) => [name, name] as [string, string])]} />
          <button type="button" className="btn" disabled={busy || !model || !missing.length} onClick={() => run(async () => { const reply = await task(await api(`loc/${slug}`, { action: "suggest", model, language: to, entries: missing.slice(0, 20).map((entry) => entry.id) })); setOffers(Object.fromEntries(reply.map((item: Dict) => [item.id, item.text]))); }, "Öneriler geldi")}>{busy ? "Çalışıyor…" : `Eksik ${Math.min(20, missing.length)} satır için öneri al`}</button></div>
      </div></details>
    </section>
  );
}
