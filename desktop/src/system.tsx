import { useState } from "react";
import { api, bytes, task, type Dict } from "./api";
import { Field, Head, Loading, Problem, Select, useAction, useApp, useView } from "./ui";

const TONE: Record<string, string> = { REAL_MODEL_PASS: "good", READY_FOR_MODEL_TEST: "info", WAITING_MODEL: "muted", WAITING_RUNTIME: "warn", BLOCKED: "muted", INVALID: "bad" };
const ROLES: [string, string[]][] = [["Kullanılan motorlar", ["final", "legacy"]], ["Eklenebilir adaylar", ["candidate", "preview"]], ["Araştırma ve eş kayıtlar", ["research", "duplicate"]]];
const CAPS: Record<string, string> = { clone: "Ses kopyalama", ultimate_clone: "Metinli kopyalama", voice_design: "Ses tasarımı", style_control: "Stil yönergesi", word_timestamps: "Kelime zamanı", streaming: "Akış" };

const USE: Record<string, string> = { UNVERIFIED: "Ticari kullanım doğrulanmadı", NON_COMMERCIAL: "Ticari kullanıma kapalı", RESEARCH_ONLY: "Yalnız araştırma" };
const license = (l: Dict) => [["Kod", l.code], ["ağırlık", l.weights], ["ses çözücü", l.codec]].filter(([, name]) => name).map(([part, name]) => `${part} ${name}`).join(", ") + `. ${USE[l.commercial_status] ?? l.commercial_status ?? "Belirtilmedi"}. ${l.note ?? ""}`;

export function Models() {
  const { view, error, reload } = useView("models"), { state } = useApp(), { busy, run } = useAction();
  if (error && !view) return <Problem text={error} retry={reload} />;
  if (!view) return <Loading />;
  return (
    <>
      <Head title="Modeller" text={`VoxForge hiçbir modeli kendisi indirmez. Dosyaları klasöre koyun, sonra denetleyin. Boş alan: ${bytes(view.disk_free)}.`}>
        <button type="button" className="btn" disabled={busy || !state.worker.engine} onClick={() => run(async () => { await api("engine/unload", {}); }, "Model bellekten çıkarıldı")}>Bellekteki modeli kapat</button>
      </Head>
      {ROLES.map(([title, roles]) => { const items = view.models.filter((m: Dict) => roles.includes(m.role) || (!m.role && title === "Eklenebilir adaylar")); return items.length > 0 && <section key={title} style={{ marginBottom: 28 }}><h2 style={{ marginBottom: 10 }}>{title}</h2><div className="stack" style={{ gap: 6 }}>{items.map((m: Dict) => <Model key={m.engine_variant} model={m} reload={reload} loaded={state.worker.engine === m.engine_variant} />)}</div></section>; })}
      <p className="muted">Ana model klasörü: {view.folder}</p>
    </>
  );
}

function Model({ model, reload, loaded }: { model: Dict; reload(): Promise<void>; loaded: boolean }) {
  const { state } = useApp(), { busy, run } = useAction(), [folder, setFolder] = useState(model.folder ?? ""), [report, setReport] = useState<Dict | null>(null);
  const caps = Object.entries(CAPS).filter(([key]) => model.capabilities?.[key]).map(([, name]) => name), off = Object.entries(CAPS).filter(([key]) => !model.capabilities?.[key]).map(([, name]) => name);
  const gone = model.problems?.filter((text: string) => text.startsWith("Eksik: ")) ?? [];
  const pick = (next: string | null) => run(async () => { setReport(await api(`models/${model.engine_variant}`, { action: "folder", folder: next })); await reload(); }, "Klasör kaydedildi");
  return (
    <details className="panel">
      <summary style={{ padding: 0 }}><span className="row" style={{ display: "inline-flex", width: "calc(100% - 24px)" }}><b className="grow" style={{ color: "var(--text)" }}>{model.label}</b>{loaded && <span className="warn">Bellekte</span>}<span className={TONE[model.status] ?? "muted"}>{model.status_label}</span></span></summary>
      <div className="split" style={{ marginTop: 12 }}>
        <div className="stack">
          {gone.length > 0 && <p className="warn">{gone.length} dosya eksik ({bytes(model.missing_bytes)}). Adları aşağıda, Dosyalar bölümünde.</p>}
          {model.problems?.filter((text: string) => !text.startsWith("Eksik: ")).map((text: string) => <p key={text} className={model.status === "INVALID" ? "bad" : "warn"}>{text}</p>)}
          {model.notes?.map((text: string) => <p key={text} className="muted">{text}</p>)}
          <dl className="facts">
            <dt>Kaynak</dt><dd>{model.source_url ?? "belirtilmedi"}</dd><dt>Sürüm</dt><dd>{model.revision ?? "belirtilmedi"}{model.quantization ? `, ${model.quantization}` : ""}</dd>
            <dt>Lisans</dt><dd>{license(model.license ?? {})}</dd>
            <dt>Diller</dt><dd>{model.languages?.map((key: string) => state.languages[key] ?? key).join(", ") || "yok"}</dd>
            <dt>Disk</dt><dd>{bytes(model.disk_bytes)}{model.missing_bytes ? `, eksik ${bytes(model.missing_bytes)}` : ""}</dd><dt>VRAM (tahmin)</dt><dd>{model.vram_estimate_mb ? `yaklaşık ${(model.vram_estimate_mb / 1024).toFixed(1).replace(".", ",")} GB, ölçülmedi` : "bilinmiyor"}</dd>
            <dt>Yapabildiği</dt><dd>{caps.join(", ") || "yok"}</dd><dt>Yapamadığı</dt><dd className="muted">{off.join(", ") || "yok"}</dd>
          </dl>
          {model.setup?.length > 0 && <details><summary>Elle kurulum adımları</summary><pre>{model.setup.join("\n")}</pre></details>}
          {(report?.files ?? model.files)?.length > 0 && <details><summary>Dosyalar</summary><div className="scroll"><table><tbody>{(report?.files ?? model.files).map((f: Dict) => <tr key={f.name}><td>{f.name}</td><td>{bytes(f.expected_size)}</td><td className={f.state === "missing" ? "muted" : f.state?.startsWith("wrong") ? "bad" : ""}>{f.state === "missing" ? "Yok" : f.state === "wrong_size" ? "Boyutu yanlış" : f.state === "wrong_hash" ? "İçeriği yanlış" : f.hash === "verified" ? "Doğrulandı" : f.hash === "unknown" ? "Var, resmî özeti yok" : "Var, özeti denetlenmedi"}</td></tr>)}</tbody></table></div></details>}
        </div>
        <div className="stack">
          {!model.builtin && <><Field label="Model klasörü"><input value={folder} onChange={(e) => setFolder(e.target.value)} /></Field>
            <div className="row">{window.voxforge && <button type="button" className="btn" disabled={busy} onClick={async () => { const chosen = await window.voxforge!.chooseFolder(); if (chosen) { setFolder(chosen); void pick(chosen); } }}>Klasör seç</button>}<button type="button" className="btn" disabled={busy || folder === model.folder} onClick={() => pick(folder)}>Klasörü kaydet</button><button type="button" className="btn quiet" disabled={busy} onClick={() => pick(null)}>Varsayılana dön</button></div></>}
          {model.device_options?.length > 1 && <Select label="Çalışacağı yer" value={model.device} onChange={(device) => run(async () => { await api(`models/${model.engine_variant}`, { action: "device", device }); await reload(); }, "Cihaz değişti")} options={model.device_options.map((d: string) => [d, d === "cuda" ? "Ekran kartı (CUDA)" : d === "cpu" ? "İşlemci" : d])} />}
          <div><button type="button" className="btn main" disabled={busy || model.status === "BLOCKED"} onClick={() => run(async () => { setReport(await task(await api(`models/${model.engine_variant}`, { action: "check" }))); await reload(); }, "Denetim bitti")}>{busy ? "Dosyalar okunuyor…" : "Dosyaları denetle"}</button></div>
          {model.last_run ? <p className="good">Bu bilgisayarda gerçek üretim yaptı.</p> : <p className="muted">Bu bilgisayarda gerçek üretimle henüz denenmedi.</p>}
        </div>
      </div>
    </details>
  );
}

export function SettingsPage() {
  const { settings, save, state } = useApp(), dev = useView("developer");
  return (
    <>
      <Head title="Ayarlar" />
      <div className="stack" style={{ maxWidth: 620, gap: 20 }}>
        <Select label="Çalışma biçimi" value={settings.pro ? "pro" : "basic"} onChange={(v) => save({ pro: v === "pro" })} options={[["basic", "Basit"], ["pro", "Profesyonel"]]} hint="Profesyonel biçim okunuşu, tohumu, motor değerlerini ve ölçümleri gösterir." />
        <Select label="Görünüm" value={settings.theme} onChange={(v) => save({ theme: v as "dark" | "light" })} options={[["dark", "Koyu"], ["light", "Açık"]]} />
        <Select label="Yazı ve düğme boyutu" value={String(settings.scale)} onChange={(v) => save({ scale: Number(v) })} options={[["100", "%100"], ["110", "%110"], ["125", "%125"], ["150", "%150"]]} />
        <section className="stack"><h2>Klasörler</h2>{dev.view && <dl className="facts">{Object.entries(dev.view.folders as Record<string, string>).map(([name, path]) => <div key={name} style={{ display: "contents" }}><dt>{name}</dt><dd>{path}</dd></div>)}</dl>}<p className="muted">Boş alan {bytes(state.disk_free)}. Sesler, projeler ve modeller yalnız bu bilgisayarda durur.</p></section>
        <section className="stack"><h2>Klavye</h2><dl className="facts"><dt>Boşluk</dt><dd>Çal veya duraklat</dd><dt>Alt+1 … Alt+0</dt><dd>Sayfalar arasında geçiş</dd><dt>Ctrl+Z, Ctrl+Y</dt><dd>Editörde geri al ve yinele</dd><dt>Sol ve sağ ok</dt><dd>Çizelgede imleci taşı</dd></dl></section>
        <p className="muted">VoxForge {state.version}. Bu bir sürüm adayıdır ve imzalanmamıştır.</p>
      </div>
    </>
  );
}

export function Developer() {
  const { view, error, reload } = useView("developer");
  if (error && !view) return <Problem text={error} retry={reload} />;
  if (!view) return <Loading />;
  return (
    <>
      <Head title="Geliştirici" text="Hata ararken bakılacak yerel bilgiler."><button type="button" className="btn" onClick={() => void reload()}>Yenile</button></Head>
      <div className="stack" style={{ maxWidth: 980, gap: 20 }}>
        <dl className="facts"><dt>Uygulama</dt><dd>{view.version}</dd><dt>Python</dt><dd>{view.python}</dd>{Object.entries(view.tools as Record<string, boolean>).map(([name, there]) => <div key={name} style={{ display: "contents" }}><dt>{name}</dt><dd className={there ? "good" : "warn"}>{there ? "Var" : "Yok"}</dd></div>)}</dl>
        <section className="stack"><h2>Motor süreci</h2><pre>{JSON.stringify(view.worker, null, 2)}</pre></section>
        <section className="stack"><h2>Günlükler</h2>{view.logs.length ? view.logs.map((log: Dict) => <details key={log.name}><summary>{log.name}</summary><pre>{log.tail}</pre></details>) : <p className="muted">Henüz günlük yok.</p>}</section>
        <p className="muted">Komut satırı ve Gradio arayüzü yedek olarak duruyor: run_voice_playground.ps1</p>
      </div>
    </>
  );
}
