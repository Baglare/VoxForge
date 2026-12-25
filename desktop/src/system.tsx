import { useEffect, useState } from "react";
import { api, bytes, task, type Dict } from "./api";
import { t } from "./lang";
import { Check, Field, FolderPick, Head, Loading, pairs, Problem, Select, useAction, useApp, useView } from "./ui";

const TONE: Record<string, string> = { REAL_MODEL_PASS: "good", READY_FOR_MODEL_TEST: "info", WAITING_MODEL: "muted", WAITING_RUNTIME: "warn", BLOCKED: "muted", INVALID: "bad" };
const ROLES: [string, string[]][] = [["Kullanılan motorlar", ["final", "legacy"]], ["Eklenebilir adaylar", ["candidate", "preview"]], ["Araştırma ve eş kayıtlar", ["research", "duplicate"]]];
const CAPS: Record<string, string> = { clone: "Ses kopyalama", ultimate_clone: "Metinli kopyalama", voice_design: "Ses tasarımı", style_control: "Stil yönergesi", word_timestamps: "Kelime zamanı", streaming: "Akış" };

const USE: Record<string, string> = { UNVERIFIED: "Ticari kullanım doğrulanmadı", NON_COMMERCIAL: "Ticari kullanıma kapalı", RESEARCH_ONLY: "Yalnız araştırma" };
const license = (l: Dict) => [["Kod", l.code], ["ağırlık", l.weights], ["ses çözücü", l.codec]].filter(([, name]) => name).map(([part, name]) => `${part} ${name}`).join(", ") + `. ${USE[l.commercial_status] ?? l.commercial_status ?? "Belirtilmedi"}. ${l.note ?? ""}`;

export function Models() {
  const { view, error, reload } = useView("models"), extra = useView("experimental"), { state } = useApp(), { busy, run } = useAction();
  if (error && !view) return <Problem text={error} retry={reload} />;
  if (!view) return <Loading />;
  return (
    <>
      <Head title="Modeller" text={`VoxForge hiçbir modeli kendisi indirmez. Dosyaları klasöre koyun, sonra denetleyin. Boş alan: ${bytes(view.disk_free)}.`}>
        <button type="button" className="btn" disabled={busy || !state.worker.engine} onClick={() => run(async () => { await api("engine/unload", {}); }, "Model bellekten çıkarıldı")}>Bellekteki modeli kapat</button>
      </Head>
      {ROLES.map(([title, roles]) => { const items = view.models.filter((m: Dict) => roles.includes(m.role) || (!m.role && title === "Eklenebilir adaylar")); return items.length > 0 && <section key={title} style={{ marginBottom: 28 }}><h2 style={{ marginBottom: 10 }}>{title}</h2><div className="stack" style={{ gap: 6 }}>{items.map((m: Dict) => <Model key={m.engine_variant} model={m} reload={reload} loaded={state.worker.engine === m.engine_variant} />)}</div></section>; })}
      {extra.view && <section className="stack" style={{ marginBottom: 28 }}><h2>Bekleyen yetenekler</h2>
        <div className="panel stack"><div className="row"><b className="grow">Dudak hareketi için fonem hizalama</b><span className="muted">{state.settings.pro ? extra.view.aligner.status : "Eksik model"}</span></div><p className="muted">Hizalayıcı kurulu değil. Şimdilik oyun projelerinde yalnız kaba ağız zamanlaması aktarılır.</p></div>
        <div className="panel stack"><div className="row"><b className="grow">Konuşmadan konuşmaya (kendi oyunculuğunuzu başka sese aktarma)</b><span className="muted">{state.settings.pro ? extra.view.s2s.status : "Eksik model"}</span></div><p className="muted">{extra.view.s2s.note}</p></div></section>}
      <p className="muted">Ana model klasörü: {view.folder}. Hangi dosyanın nereye konacağı her modelin «Elle kurulum adımları» bölümünde yazar.</p>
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
            <div className="row">{window.voxforge && <button type="button" className="btn" disabled={busy} onClick={async () => { const chosen = await window.voxforge!.chooseFolder("Model klasörünü seçin"); if (chosen) { setFolder(chosen); void pick(chosen); } }}>Klasör seç</button>}<button type="button" className="btn" disabled={busy || folder === model.folder} onClick={() => pick(folder)}>Klasörü kaydet</button><button type="button" className="btn quiet" disabled={busy} onClick={() => pick(null)}>Varsayılana dön</button></div></>}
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
      <div className="stack" style={{ maxWidth: 720, gap: 26 }}>
        <Select label="Çalışma biçimi" value={settings.pro ? "pro" : "basic"} onChange={(v) => save({ pro: v === "pro" })} options={[["basic", "Basit"], ["pro", "Profesyonel"]]} hint="Profesyonel biçim okunuşu, tohumu, ölçümleri ve Geliştirici sayfasını gösterir." />
        <Select label="Görünüm" value={settings.theme} onChange={(v) => save({ theme: v as "dark" | "light" })} options={[["dark", "Koyu"], ["light", "Açık"]]} />
        <Select label="Yazı ve düğme boyutu" value={String(settings.scale)} onChange={(v) => save({ scale: Number(v) })} options={[["100", "%100"], ["110", "%110"], ["125", "%125"], ["150", "%150"]]} />
        <Select label="Arayüz dili" value={settings.language} onChange={(v) => save({ language: v as "tr" | "en" })} options={[["tr", "Türkçe"], ["en", "English"]]} hint="İngilizce çeviri ana gezinme ve temel düğmelerle sınırlıdır; kalan metin Türkçe görünür." />
        <Access />
        <section className="stack"><h2>{t("Gizlilik ve yedek")}</h2>
          <p>Metinler, sesler ve projeler yalnız bu bilgisayarda durur. VoxForge internete bağlanmaz, model veya güncelleme indirmez. Mikrofon yalnız Kayıt stüdyosunda siz başlatınca açılır.</p>
          <p>Yedek için projede Dışa aktar adımını açın, «Projeyi yedekle» düğmesini kullanın. Yedeği Kitap ve dublaj sayfasından geri yüklersiniz.</p></section>
        <section className="stack"><h2>{t("Klasörler")}</h2>{dev.view && <dl className="facts">{Object.entries(dev.view.folders as Record<string, string>).map(([name, path]) => <div key={name} style={{ display: "contents" }}><dt>{name}</dt><dd>{path}</dd></div>)}</dl>}<p className="muted">Boş alan {bytes(state.disk_free)}. Model klasörlerini <a href="#/modeller">Modeller</a> sayfasında değiştirirsiniz.</p></section>
        <section className="stack"><h2>{t("Klavye")}</h2><dl className="facts"><dt>Boşluk</dt><dd>Çal veya duraklat</dd><dt>Alt+1 … Alt+9</dt><dd>Sayfalar arasında geçiş</dd><dt>Ok tuşları</dt><dd>Kalite haritasında ve çizelgede gezin</dd><dt>Ctrl+Z, Ctrl+Y</dt><dd>Editörde geri al ve yinele</dd><dt>Esc</dt><dd>İşler panelini kapat</dd></dl></section>
        <p className="muted">VoxForge {state.version}. Bu bir sürüm adayıdır ve imzalanmamıştır.</p>
      </div>
    </>
  );
}

const OUTCOME: Record<string, string> = { ok: "Yapıldı", refused: "Reddedildi", error: "Hata" };

/** Which local programs may ask VoxForge for something, and about which projects. */
function Access() {
  const { view, error, reload } = useView("access"), projects = useView<Dict[]>("projects"), { busy, run } = useAction();
  if (error && !view) return <Problem text={error} retry={reload} />;
  if (!view) return <Loading />;
  const change = (body: Dict, done: string) => run(async () => { await api("access", body); await reload(); }, done);
  return (
    <section className="stack"><h2>{t("Yerel erişim")}</h2>
      <p className="muted">Bu bilgisayardaki başka araçlar komut satırından (voxforge.cli) VoxForge'a soru sorabilir. Başlangıçta kapalıdır. Ağdan erişim yoktur; model indirme, silme ve ses profili değiştirme hiçbir düzeyde açılmaz.</p>
      <Select label="Erişim düzeyi" value={view.mode} disabled={busy} onChange={(mode) => change({ mode }, "Erişim düzeyi değişti")} options={pairs(view.modes)} hint={view.mode === "write" ? "Her işlem önce deneme olarak gösterilir; ayrıca onay ister." : undefined} />
      {view.mode !== "off" && <>
        <fieldset className="plain"><legend>Erişilebilen projeler</legend>{projects.view?.filter((p) => !["broken", "upgrade"].includes(p.kind)).map((p) => <Check key={p.slug} label={p.name} checked={view.projects.includes(p.slug)} disabled={busy} onChange={(on) => change({ projects: on ? [...view.projects, p.slug] : view.projects.filter((slug: string) => slug !== p.slug) }, "Proje izni değişti")} />)}{projects.view?.length === 0 && <p className="muted">Henüz proje yok.</p>}</fieldset>
        <p className="muted">Tablo okunabilecek klasörler: {view.folders.length ? view.folders.join(", ") : "yok"}</p>
        <div className="row"><FolderPick label="Okuma klasörü ekle" value="" disabled={busy} onPick={(folder) => change({ folders: [...new Set([...view.folders, folder])] }, "Klasör eklendi")} />{view.folders.length > 0 && <button type="button" className="btn quiet" disabled={busy} onClick={() => change({ folders: [] }, "Klasör izinleri kaldırıldı")}>Klasör izinlerini kaldır</button>}</div>
      </>}
      <p>MCP: <span className={view.mcp.version ? "good" : "muted"}>{view.mcp.label}</span>. <span className="muted">Paket kurulunca aynı izinlerle çalışır; kurulum belgesi docs/OTOMASYON.md.</span></p>
      {view.log.length > 0 && <details><summary>Son istekler</summary><div className="scroll"><table><tbody>{[...view.log].reverse().map((item: Dict, i: number) => <tr key={i}><td>{new Date(item.at).toLocaleString("tr")}</td><td>{item.command ?? item.name}</td><td>{OUTCOME[item.outcome] ?? item.outcome}</td></tr>)}</tbody></table></div></details>}
    </section>
  );
}

/** Three short routes. Opened by choice, never forced. */
export function Guide() {
  const { save, state } = useApp(), main = state.engines.find((e: Dict) => e.id === state.default_engine);
  useEffect(() => { save({ guide_seen: true }); }, []);
  return (
    <>
      <Head title="Rehber" text="En çok kullanılan üç iş, model ekleme ve iki ses türünün farkı." />
      <div className="guide">
        <section><h2>Tek cümleyi dinlemek</h2><ol className="how"><li><a href="#/hizli">Hızlı ses</a> sayfasında metni yazın.</li><li>Dil, ses ve modeli seçin.</li><li>Seslendir'e basın. Ses kendiliğinden çalar ve listede kalır.</li></ol></section>
        <section><h2>Oyun repliklerini seslendirmek</h2><ol className="how"><li><a href="#/oyun">Oyun seslendirme</a> sayfasında proje açın, CSV veya JSON tablonuzu alın.</li><li>Her karaktere ses seçin.</li><li>Plan adımında ne üretileceğini görün, sonra başlatın.</li><li>İncele adımında şüpheli satırları dinleyip onaylayın.</li><li>Dışa aktar adımında oyunun klasörünü seçip sürüm oluşturun. Metin değişirse yalnız o satırlar yenilenir.</li></ol></section>
        <section><h2>Kitap anlatmak veya dublaj yapmak</h2><ol className="how"><li><a href="#/kitap">Kitap ve dublaj</a> sayfasında metin, EPUB veya altyazı verin.</li><li>Anlatıcı sesini seçin; adım adım oyunla aynıdır.</li><li>Editörde seviye ve duraklamaları düzeltip WAV, FLAC veya MP3 alın.</li></ol></section>
        <section><h2>Model eklemek</h2><ol className="how"><li><a href="#/modeller">Modeller</a> sayfasında modeli açın, «Elle kurulum adımları»nı okuyun.</li><li>Dosyaları kendiniz indirip yazan klasöre koyun. VoxForge indirme yapmaz.</li><li>Dosyaları denetle'ye basın. «Kurulu» yazınca model listelerde seçilebilir.</li></ol></section>
        <section><h2>Test sesi ve gerçek ses</h2><p><b className="warn">Deneme sesi (TEST)</b> bip üretir. Model gerektirmez; akışı öğrenmek ve tabloları denemek içindir. Oyuna son paket olarak verilemez.</p><p style={{ marginTop: 8 }}><b className="good">Gerçek ses</b> kurulu bir modelden gelir. Şu an varsayılan model {main?.label}: {main?.status_label}.</p></section>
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
