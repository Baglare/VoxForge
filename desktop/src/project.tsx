import { useEffect, useMemo, useState, type CSSProperties, type KeyboardEvent } from "react";
import { api, bytes, clock, task, type Dict } from "./api";
import { Check, Field, Finished, FolderPick, go, Head, hue, LanguageSelect, Lazy, Loading, Mark, PlayButton, Problem, seconds, Select, Steps, TONES, useAction, useApp, useView, Wave, type Step } from "./ui";

/* ---- the six steps every project shares ------------------------------------------------------------ */
export const STEPS = ["ice-aktar", "karakter", "plan", "uret", "incele", "aktar"] as const;
const next = (plan: Dict) => (!plan.total ? "ice-aktar" : plan.blocked ? "karakter" : plan.running ? "uret" : plan.ready === 0 ? "plan" : plan.todo ? "uret" : plan.accepted < plan.total ? "incele" : "aktar");

/** Where the project stands. Opening a project without a step lands on the step that has work left. */
export function useProject(base: string, slug: string, step: string | undefined) {
  const plan = useView(`plan/${slug}`, (v) => v.running), known = STEPS.includes(step as any), now = known ? step! : plan.view ? next(plan.view) : "";
  useEffect(() => { if (!known && now) location.replace(`#/${base}/${encodeURIComponent(slug)}/${now}`); }, [known, now]);
  return { plan: plan.view, error: plan.error, reload: plan.reload, now };
}

export function ProjectSteps({ base, slug, now, plan }: { base: string; slug: string; now: string; plan: Dict }) {
  const share = (part: number) => (plan.total ? part / plan.total : 0), n = (value: number) => value.toLocaleString("tr");
  const items: Step[] = [
    { key: "ice-aktar", label: "İçe aktar", share: plan.total ? 1 : 0, note: plan.total ? `${n(plan.total)} satır` : "Dosya bekliyor" },
    { key: "karakter", label: "Karakter ve dil", share: plan.total ? 1 - share(plan.blocked) : 0, note: plan.blocked ? `${n(plan.blocked)} satırın sesi yok` : plan.total ? "Sesler seçili" : "Önce satırlar", warn: plan.blocked > 0 },
    { key: "plan", label: "Plan", share: plan.total && !plan.blockers.length ? 1 : 0, note: plan.blockers.length ? `${plan.blockers.length} engel` : plan.todo ? `${n(plan.todo)} satır üretilecek` : "Üretilecek iş yok", warn: plan.blockers.length > 0 },
    { key: "uret", label: "Üret", share: share(plan.ready), note: `${n(plan.ready)} / ${n(plan.total)} hazır${plan.failed ? `, ${plan.failed} hata` : ""}`, warn: plan.failed > 0 },
    { key: "incele", label: "İncele", share: share(plan.accepted), note: plan.attention ? `${n(plan.attention)} şüpheli satır` : `${n(plan.accepted)} onaylı`, warn: plan.attention > 0 },
    { key: "aktar", label: "Dışa aktar", share: plan.published ? 1 : 0, note: plan.published ? `Sürüm ${plan.published} klasörde` : plan.builds ? `${plan.builds} sürüm hazır` : "Henüz aktarılmadı" },
  ];
  return <Steps base={`${base}/${encodeURIComponent(slug)}`} now={now} items={items} />;
}

export function RunButtons({ slug, view, reload, start, label = "Eksikleri üret", disabled }: { slug: string; view: { running: boolean; counts?: Dict; failed?: number }; reload(): Promise<unknown>; start(): Promise<unknown>; label?: string; disabled?: boolean }) {
  const { busy, run } = useAction(), act = (action: string, done?: string) => run(async () => { await api(`projects/${slug}/run`, { action }); await reload(); }, done);
  if (view.running) return <><button type="button" className="btn" disabled={busy} onClick={() => act("pause", "Bu satırdan sonra duracak")}>Duraklat</button><button type="button" className="btn danger" disabled={busy} onClick={() => act("stop", "Sıra boşaltıldı")}>Durdur</button></>;
  return <>{view.counts?.queued ? <button type="button" className="btn" disabled={busy} onClick={() => act("resume")}>Kaldığı yerden sür</button> : null}<button type="button" className="btn main" disabled={busy || disabled} onClick={() => run(async () => { await start(); await reload(); })}>{label}</button></>;
}

/* ---- plan: a dry run in one sentence ------------------------------------------------------------------ */
export function PlanStep({ base, slug, plan, reload, start }: { base: string; slug: string; plan: Dict; reload(): Promise<unknown>; start(): Promise<unknown> }) {
  const { state } = useApp(), e = plan.estimate, here = `#/${base}/${encodeURIComponent(slug)}`;
  return (
    <div className="split">
      <section className="stack">
        <h2>{plan.todo ? `${plan.todo.toLocaleString("tr")} satır seslendirilecek, ${plan.ready.toLocaleString("tr")} satıra dokunulmayacak` : plan.total ? "Bütün satırların sesi hazır" : "Projede henüz satır yok"}</h2>
        {plan.stale > 0 && <p className="warn">{plan.stale} satırın metni veya sesi değişti; ellerindeki kayıt eski hâline ait.</p>}
        {plan.blockers.map((b: Dict) => <p key={b.text} className="note row"><span className="grow">{b.text}</span><a className="btn" href={b.step === "modeller" ? "#/modeller" : `${here}/${b.step}`}>{b.step === "modeller" ? "Modelleri yönet" : b.step === "karakter" ? "Ses seç" : "Satır ekle"}</a></p>)}
        {plan.groups.length > 0 && <div className="scroll"><table><thead><tr><th>Konuşan</th><th>Dil</th><th>Ses</th><th>Hazır</th><th>Üretilecek</th></tr></thead><tbody>{plan.groups.map((g: Dict) => <tr key={`${g.character}|${g.language}`}><td>{g.character}</td><td>{state.languages[g.language] ?? g.language}</td><td className={g.blocked ? "warn" : ""}>{g.voice ?? (plan.mock ? "Deneme sesi" : g.blocked ? "Seçilmedi" : "Anlatıcı")}</td><td>{g.ready}</td><td>{g.todo}{g.failed ? <span className="bad"> ({g.failed} hatalı)</span> : ""}</td></tr>)}</tbody></table></div>}
      </section>
      <aside className="panel stack">
        <dl className="facts">
          <dt>Model</dt><dd className={plan.mock || plan.model.runnable === false ? "warn" : ""}>{plan.model.label}</dd><dt>Lisans</dt><dd>{plan.license}</dd>
          <dt>Ses süresi</dt><dd>{seconds(e.speech_seconds)}</dd><dt>Üretim süresi</dt><dd>{seconds(e.work_seconds)}</dd><dt>Disk</dt><dd>{e.bytes === null ? "ölçülmedi" : `yaklaşık ${bytes(e.bytes)}`}, {bytes(plan.disk_free)} boş</dd>
        </dl>
        <p className="muted">{e.note}</p>
        {plan.mock && <p className="warn">Bu projede deneme sesi seçili. Bip üretir, gerçek konuşma değildir.</p>}
        <div className="row"><RunButtons slug={slug} view={plan as any} reload={reload} label="Üretimi başlat" disabled={!plan.todo || plan.blockers.length > 0} start={async () => { await start(); go(`${base}/${encodeURIComponent(slug)}/uret`); }} /></div>
        <p className="muted">Bu sayfa yalnız hesap yapar. Düğmeye basana kadar hiçbir şey üretilmez.</p>
      </aside>
    </div>
  );
}

/* ---- review: the script itself is the map ------------------------------------------------------------- */
const BY: Record<string, (line: Dict) => string> = { character: (l) => `${l.character}|${l.language}`, chapter: (l) => l.chapter, language: (l) => l.language };
const SURE: Record<string, string> = { high: "Kanıt güçlü", medium: "Kanıt orta", low: "Kanıt zayıf, dinleyerek karar verin" };

export function ReviewStep({ base, slug, onChange }: { base: string; slug: string; onChange(): void }) {
  const { state } = useApp(), { view, error, reload } = useView(`quality/${slug}`, (v) => v.running), { busy, run } = useAction();
  const [by, setBy] = useState("character"), [only, setOnly] = useState(""), [picked, setPicked] = useState(0), [offer, setOffer] = useState<Dict | null>(null), [limit, setLimit] = useState("2"), [minutes, setMinutes] = useState("10");
  const lines = (view?.lines ?? []) as Dict[], line = lines.find((item) => item.id === picked), names = useMemo(() => [...new Set(lines.map((l) => l.character as string))], [view]);
  const groups = useMemo(() => {
    const found = new Map<string, Dict[]>();
    for (const item of lines) if (!only || item.state === only) { const key = BY[by]!(item); found.set(key, [...(found.get(key) ?? []), item]); }
    return [...found];
  }, [view, by, only]);
  const both = async () => { await reload(); onChange(); };
  const accept = (ids: number[], accepted: boolean) => run(async () => { const result = await api(`quality/${slug}`, { action: "accept", segments: ids, accepted }); await both(); return result; }, accepted ? "Onayınız kaydedildi" : "Onay kaldırıldı");
  const move = (event: KeyboardEvent) => {
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
    if (!step || !(event.target as HTMLElement).dataset.line) return;
    event.preventDefault();
    const flat = groups.flatMap(([, items]) => items), at = flat.findIndex((item) => item.id === picked), to = flat[Math.min(flat.length - 1, Math.max(0, at + step))];
    if (to) { setPicked(to.id); (document.querySelector(`[data-line="${to.id}"]`) as HTMLElement | null)?.focus(); }
  };
  if (error && !view) return <Problem text={error} retry={reload} />;
  if (!view) return <Loading />;
  if (!lines.length) return <p className="muted">İncelenecek satır yok.</p>;
  const first = groups[0]?.[1][0]?.id, risky = view.counts.problem + view.counts.suspect;
  return (
    <div className="split review">
      <section className="stack">
        <p><b>{view.ready} / {view.total}</b> satırın sesi hazır, <b>{view.counts.accepted}</b> satırı siz onayladınız. <span className="muted">Otomatik denetim insan onayı sayılmaz.</span></p>
        <div className="legend" role="group" aria-label="Duruma göre süz">
          {Object.entries(view.states as Record<string, string>).filter(([key]) => view.counts[key] > 0).map(([key, label]) => <button key={key} type="button" className={`chip ${TONES[key]![0]}`} aria-pressed={only === key} onClick={() => setOnly(only === key ? "" : key)}><Mark state={key} />{label} <b>{view.counts[key]}</b></button>)}
        </div>
        <div className="row end">
          <Select label="Sırala" value={by} onChange={setBy} options={[["character", "Konuşana göre"], ["chapter", "Bölüme göre"], ["language", "Dile göre"]]} />
          <button type="button" className="btn" disabled={busy || view.running || !view.ready} title="Aynı konuşanın satırlarını ses kimliği, perde, düzey ve hız yönünden karşılaştırır" onClick={() => run(async () => { const result = await task(await api(`quality/${slug}`, { action: "measure" })); await reload(); return result; }, "Tutarlılık ölçüldü")}>{busy ? "Çalışıyor…" : view.continuity.waiting ? `Tutarlılığı ölç (${view.continuity.waiting})` : "Tutarlılık ölçüldü"}</button>
          <button type="button" className="btn" disabled={busy || view.running || !risky} onClick={() => run(async () => setOffer(await api(`quality/${slug}`, { action: "plan", limit: Number(limit), minutes: Number(minutes) })))}>Şüphelilere alternatif öner</button>
        </div>
        {offer && <div className="note stack">
          <p>{offer.lines.length ? `${offer.lines.length} satır için en çok ${offer.limit} yeni kayıt üretilecek, yaklaşık ${clock(offer.estimate_seconds)}.` : "Bu sınırlarla üretilecek satır yok."}{offer.left_out ? ` ${offer.left_out} satır süreye sığmadı.` : ""} Kullanılan kayıtlar değişmez; seçimi siz yaparsınız.{offer.measured_speed ? "" : " Süre tahmindir."}</p>
          <div className="row end"><Select label="Satır başına" value={limit} onChange={(v) => { setLimit(v); setOffer(null); }} options={[["1", "1 kayıt"], ["2", "2 kayıt"], ["3", "3 kayıt"]]} /><Select label="En çok süre" value={minutes} onChange={(v) => { setMinutes(v); setOffer(null); }} options={[["5", "5 dk"], ["10", "10 dk"], ["30", "30 dk"], ["60", "60 dk"]]} />
            <button type="button" className="btn main" disabled={busy || !offer.lines.length} onClick={() => run(async () => { await api(`quality/${slug}`, { action: "improve", token: offer.token, limit: offer.limit, minutes: offer.minutes }); setOffer(null); }, "Alternatifler sıraya girdi. İlerleme İşler panelinde.")}>Üretimi başlat</button><button type="button" className="btn quiet" onClick={() => setOffer(null)}>Vazgeç</button></div>
        </div>}
        <div className="script" onKeyDown={move}>
          {groups.map(([key, items]) => {
            const who = items[0]!, title = by === "language" ? state.languages[key] ?? key : by === "chapter" ? key : who.character;
            return (
              <section key={key} style={{ "--hue": hue(names, who.character) } as CSSProperties}>
                <h3>{title}{by === "character" && <span className="muted"> {state.languages[who.language] ?? who.language}</span>}<span className="muted"> {items.length} satır</span></h3>
                <Lazy items={items} size={120} height={14} render={(item) => (
                  <button key={item.id} type="button" data-line={item.id} className={`brick ${TONES[item.state]![0]}`} style={{ "--w": Math.min(26, 2.9 + item.text.length * 0.44) } as CSSProperties} aria-pressed={picked === item.id} tabIndex={item.id === (picked || first) ? 0 : -1}
                    aria-label={`${item.name}, ${view.states[item.state]}: ${item.text}`} title={`${view.states[item.state]}: ${item.text}`} onClick={() => setPicked(item.id)}><Mark state={item.state} /><span lang={item.language}>{item.text}</span></button>)} />
              </section>
            );
          })}
        </div>
        {view.running && <p className="warn">Üretim sürüyor; harita kendiliğinden yenilenir.</p>}
      </section>
      <aside className="panel stack sticky" aria-live="polite">
        {!line ? <><h2>Bir satır seçin</h2><p className="muted">Her tuğla bir satırdır, eni metnin uzunluğudur. Renk ve simge durumunu söyler. Ok tuşlarıyla gezebilirsiniz.</p></> : <>
          <div className="row"><PlayButton ticket={line.audio} text={line.text} who={line.character} /><div className="grow"><b>{line.character}</b><p className="muted">{line.name}, {state.languages[line.language]}, {seconds(line.duration_s, "süre yok")}</p></div></div>
          <p className="spoken" lang={line.language}>{line.text}</p>
          {line.audio && <Wave fit solid ticket={line.audio} text={line.text} who={line.character} />}
          <p className={`row ${TONES[line.state]![0]}`}><Mark state={line.state} /><b>{view.states[line.state]}</b></p>
          <ul className="reasons">{line.reasons.map((text: string) => <li key={text}>{text}</li>)}</ul>
          {line.confidence && <p className="muted">{SURE[line.confidence]}.</p>}
          {line.acceptance_outdated && <p className="warn">Önceki onayınız eski kayda aitti.</p>}
          {line.continuity.status !== "check" && <p className="muted">{line.continuity.note}</p>}
          {line.continuity.findings?.map((f: Dict) => <p key={f.measure} className="muted">{f.advice_text}</p>)}
          <div className="row">
            {line.state === "accepted" ? <button type="button" className="btn" disabled={busy} onClick={() => accept([line.id], false)}>Onayı kaldır</button> : <button type="button" className="btn main" disabled={busy || !line.audio || ["stale", "working"].includes(line.state) || view.mock} title={view.mock ? "Deneme sesi onaylanmaz" : undefined} onClick={() => accept([line.id], true)}>Dinledim, onaylıyorum</button>}
            <a className="btn" href={`#/${base}/${encodeURIComponent(slug)}/uret/${line.id}`}>Satıra git</a>
          </div>
          {line.audio && <Takes key={`${line.id}|${line.cache_key}|${line.selected_take}`} slug={slug} line={line} reload={both} />}
        </>}
      </aside>
    </div>
  );
}

/** Alternatives side by side with the reasons behind each suggestion. */
function Takes({ slug, line, reload }: { slug: string; line: Dict; reload(): Promise<void> }) {
  const { settings } = useApp(), { busy, run } = useAction(), { view, reload: again } = useView(`quality/${slug}/${line.id}`);
  if (!view) return null;
  const act = (body: Dict, done: string) => run(async () => { const made = await api(`projects/${slug}/segments/${line.id}/takes`, { cache_key: view.cache_key, ...body }); if (made.id) await task(made); await again(); await reload(); }, done), pick = view.suggestion;
  return (
    <div className="stack">
      <h3>Kayıtlar</h3>
      {view.takes.map((take: Dict, i: number) => (
        <div key={take.id} className="take">
          <PlayButton ticket={take.audio} text={line.text} who={`Kayıt ${i + 1}`} />
          <div><b>Kayıt {i + 1}</b> {take.id === view.active && <span className="good">Kullanılan</span>} {take.id === pick.take && <span className="info">Önerilen</span>}
            {take.score.layers.filter((layer: Dict) => layer.points > 0).map((layer: Dict) => <p key={layer.key} className="muted">{layer.label}: {layer.reasons.map((r: Dict) => r.text).filter(Boolean).join(" ") || "bulgu var"}</p>)}
            {take.score.checked && !take.score.layers.some((layer: Dict) => layer.points > 0) && <p className="muted">Bulgu yok.</p>}
            {(!take.score.checked || !take.score.text_checked) && <p className="muted">{take.score.note}</p>}
            {settings.pro && take.score.checked && <p className="muted">Tohum {take.seed ?? "bilinmiyor"}, kusur puanı {take.score.points} (düşük olan iyi)</p>}</div>
          {take.id !== view.active && <button type="button" className="btn quiet" disabled={busy} onClick={() => act({ action: "choose", take: take.id }, "Kayıt değişti")}>Bunu kullan</button>}
        </div>
      ))}
      {view.takes.length > 1 && <p className={pick.take === null ? "muted" : "info"}>{pick.reason}</p>}
      <div className="row"><button type="button" className="btn" disabled={busy} onClick={() => act({ action: "new" }, "Yeni kayıt sıraya girdi")}>Yalnız bunu yeniden üret</button><button type="button" className="btn quiet" disabled={busy} onClick={() => act({ action: "check", take: view.active }, "Denetim bitti")}>Yeniden denetle</button></div>
    </div>
  );
}

/* ---- versioned voice builds ----------------------------------------------------------------------------- */
const DAY = (at: string) => new Date(at).toLocaleString("tr", { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" });

export function Builds({ slug, languages, onChange }: { slug: string; languages: string[]; onChange(): void }) {
  const { state } = useApp(), { busy, run } = useAction(), [options, setOptions] = useState<Dict | null>(null), [view, setView] = useState<Dict | null>(null), [problem, setProblem] = useState(""), [open, setOpen] = useState(0), [diff, setDiff] = useState<Dict | null>(null), [edited, setEdited] = useState(false), [ticket, setTicket] = useState<string | null>(null);
  const load = (chosen: Dict | null = options) => api(`builds/${slug}`, { action: "view", options: chosen }).then((v) => { setView(v); setOptions(v.plan.options); setProblem(""); }, (e: Error) => setProblem(e.message));
  useEffect(() => { void load(null); }, [slug]);
  if (problem && !view) return <Problem text={problem} retry={() => void load()} />;
  if (!view || !options) return <Loading />;
  const plan = view.plan, n = plan.needs, set = (change: Dict) => { const chosen = { ...options, ...change }; setOptions(chosen); void load(chosen); }, waiting = n.synthesis + n.failed + n.voice + n.review, moved = plan.counts.new + plan.counts.changed + plan.counts.removed;
  const publish = (number: number) => run(async () => { const done = await task(await api(`builds/${slug}`, { action: "publish", number, overwrite_edited: edited })); setTicket(done.ticket); setEdited(false); await load(); onChange(); return done; }, `Sürüm ${number} klasöre yazıldı`);
  const create = (kind: "final" | "trial") => run(async () => { const made = await task(await api(`builds/${slug}`, { action: "create", kind, options })); await load(); onChange(); if (made && kind === "final" && view.published.folder) await publish(made.number); return made; }, kind === "final" ? "Sürüm hazır" : "Deneme sürümü hazır");
  return (
    <div className="split">
      <section className="stack">
        <h2>{view.builds.length ? (moved ? `Son sürümden beri ${plan.counts.new} yeni, ${plan.counts.changed} değişen${plan.counts.removed ? `, ${plan.counts.removed} kaldırılan` : ""} replik` : "Son sürümden beri değişen replik yok") : `İlk sürüm: ${plan.counts.new} replik`}</h2>
        <p className="muted">{plan.counts.same} replik aynı kalıyor. {n.render ? `${n.render} dosyada yalnız efekt veya mastering işlenecek, ses yeniden üretilmeyecek. ` : ""}{plan.estimate.bytes !== null && `Yaklaşık ${bytes(plan.estimate.bytes)} yer kaplar.`}</p>
        {plan.base_problem && <p className="warn">{plan.base_problem}</p>}
        {plan.final_blockers.map((text: string) => <p key={text} className="note">{text}</p>)}
        {waiting > 0 && <p className="warn">{[[n.synthesis, "replik üretilmemiş"], [n.failed, "replik hatalı"], [n.voice, "repliğin sesi seçilmemiş"], [n.review, "sorunlu replik onay bekliyor"]].filter(([count]) => count).map(([count, text]) => `${count} ${text}`).join(", ")}.</p>}
        <div className="row"><button type="button" className="btn main" disabled={busy || !plan.final_ready} onClick={() => create("final")}>{busy ? "Hazırlanıyor…" : view.published.folder ? "Sürüm oluştur ve klasöre yaz" : "Sürüm oluştur"}</button><button type="button" className="btn" disabled={busy || !plan.rows.length} onClick={() => create("trial")}>Deneme sürümü oluştur</button></div>
        <p className="muted">Deneme sürümü eksik veya test sesli olabilir; oyuna son dosya diye konmaz.</p>
        <details><summary>Replik replik fark ({plan.rows.length})</summary><div className="scroll"><table><thead><tr><th>Dosya</th><th>Durum</th><th>Yapılacak</th><th>Metin</th></tr></thead><tbody>{plan.rows.slice(0, 400).map((row: Dict) => <tr key={row.stem}><td>{row.stem}</td><td className={row.status === "same" ? "muted" : "warn"}>{plan.status_labels[row.status]}{row.reasons.length ? <div className="muted">{row.reasons.join(", ")}</div> : null}</td><td>{plan.need_labels[row.need]}</td><td className="spoken">{row.text}</td></tr>)}</tbody></table></div>{plan.rows.length > 400 && <p className="muted">İlk 400 satır gösteriliyor.</p>}</details>
        <h2>Sürümler</h2>
        {!view.builds.length && <p className="muted">Henüz sürüm yok.</p>}
        {view.builds.map((b: Dict, i: number) => (
          <article key={b.id} className="version">
            <div className="row"><h3 className="grow">Sürüm {b.id} <span className={b.kind === "final" ? "good" : "warn"}>{b.kind === "final" ? "Son paket" : "Deneme"}</span>{view.published.number === b.id && <span className="info"> Klasördeki sürüm</span>}</h3>
              <button type="button" className="btn" disabled={busy || !view.published.folder || view.published.number === b.id} title={view.published.folder ? undefined : "Önce klasör seçin"} onClick={() => publish(b.id)}>{view.published.number !== null && b.id < view.published.number ? "Bu sürüme dön" : "Klasöre yaz"}</button>
              <button type="button" className="btn quiet" aria-expanded={open === b.id} onClick={() => run(async () => { if (open === b.id) return setOpen(0); setDiff(i + 1 < view.builds.length ? await api(`builds/${slug}`, { action: "diff", old: view.builds[i + 1].id, new: b.id }) : null); setOpen(b.id); })}>Ayrıntı</button></div>
            <p className="muted">{DAY(b.created_at)}, {b.summary.lines} replik{b.summary.missing ? `, ${b.summary.missing} eksik` : ""}{b.summary.mock ? ", test sesli" : ""}{b.summary.options.master ? `, ${view.masters.find((m: Dict) => m.key === b.summary.options.master)?.label}` : ", temiz ses"}</p>
            {open === b.id && <div className="stack">
              {diff ? <><p>Sürüm {diff.old} ile fark: {diff.added.length} eklendi, {diff.removed.length} çıktı, {Object.keys(diff.changed).length} değişti. {diff.same_clean_audio} repliğin ham sesi aynı.</p>{Object.entries(diff.changed as Record<string, string[]>).slice(0, 12).map(([name, why]) => <p key={name} className="muted">{name}: {why.join(", ")}</p>)}</> : <p className="muted">Karşılaştırılacak daha eski sürüm yok.</p>}
              <div><button type="button" className="btn" disabled={busy} onClick={() => run(async () => { const check = await task(await api(`builds/${slug}`, { action: "verify", number: b.id })); if (!check.ok) throw new Error(`Bozuk dosyalar: ${check.broken.slice(0, 5).join(", ")}`); }, "Bütün dosyalar sağlam")}>Dosyaları denetle</button></div>
            </div>}
          </article>
        ))}
      </section>
      <aside className="panel stack">
        <h2>Sürüm ayarları</h2>
        <FolderPick label="Oyunun ses klasörünü seç" value={view.published.folder ?? ""} disabled={busy} onPick={(folder) => run(async () => { await api(`builds/${slug}`, { action: "target", folder }); await load(); }, "Klasör kaydedildi")} />
        {ticket && <Finished name="Ses paketi" ticket={ticket} />}
        <Select label="Ses sonu işlemi" value={options.master} onChange={(master) => set({ master })} options={[["", "Temiz ses (işlem yok)"], ...view.masters.map((m: Dict) => [m.key, m.label] as [string, string])]} hint={view.masters.find((m: Dict) => m.key === options.master)?.note} />
        {options.master && <Check label="Gürültü azaltmayı da uygula" checked={options.denoise} onChange={(denoise) => set({ denoise })} />}
        <Select label="Eşleme tablosu" value={options.mapping} onChange={(mapping) => set({ mapping })} options={Object.entries(view.mappings as Record<string, string>)} />
        <Select label="Kanal" value={String(options.channels)} onChange={(v) => set({ channels: Number(v) })} options={[["1", "Mono"], ["2", "Stereo"]]} />
        {languages.length > 1 && <fieldset className="plain"><legend>Diller</legend>{languages.map((code) => <Check key={code} label={state.languages[code] ?? code} checked={!options.languages.length || options.languages.includes(code)} onChange={(on) => { const now = options.languages.length ? options.languages : languages, chosen = on ? [...now, code] : now.filter((c: string) => c !== code); set({ languages: chosen.length === languages.length ? [] : chosen }); }} />)}{options.languages.length > 0 && <p className="note">Klasör her zaman tek sürümü gösterir. Bu sürüm klasöre yazılınca seçilmeyen dillerin VoxForge dosyaları oradan çıkar.</p>}</fieldset>}
        <Check label="Dışarıda değiştirilen dosyaların üzerine yaz" checked={edited} onChange={setEdited} />
        <p className="muted">Pakette temiz ve işlenmiş WAV, manifest, CSV, JSON ve altyazı bulunur. VoxForge klasördeki yabancı dosyalara dokunmaz.</p>
      </aside>
    </div>
  );
}

/* ---- pronunciation: hear first, then decide ------------------------------------------------------------- */
export function Lexicon({ slug, language, engine, onChange }: { slug: string; language: string; engine: string; onChange(): void }) {
  const { state } = useApp(), { view, error, reload } = useView(`lexicon/${slug}`), voices = useView("voices"), { busy, run } = useAction();
  const blank = { word: "", spoken: "", language, voice: "", case_sensitive: false }, [value, setValue] = useState<Dict>(blank), [found, setFound] = useState<Dict[]>([]), [change, setChange] = useState<Dict | null>(null), [ear, setEar] = useState("");
  const set = (part: Dict) => { setValue({ ...value, ...part }); setChange(null); }, look = (body: Dict) => run(async () => setChange({ ...body, ...(await api(`lexicon/${slug}`, { action: "preview", ...body })) }));
  if (error && !view) return <Problem text={error} retry={reload} />;
  if (!view) return <Loading />;
  const scope = (e: Dict) => [e.language ? state.languages[e.language] : "Her dil", e.voice ? `yalnız ${e.voice_name ?? "silinmiş ses"}` : "bütün proje"].join(", "), needs = state.engines.find((e: Dict) => e.id === engine)?.needs_reference;
  return (
    <div className="split">
      <section className="stack">
        <div className="row end">
          <Field label="Sözcük"><input value={value.word} placeholder="NATO" onChange={(e) => { set({ word: e.target.value }); setFound([]); }} /></Field>
          <LanguageSelect value={value.language} onChange={(code) => { set({ language: code }); setFound([]); }} inherit="Her dil" />
          <button type="button" className="btn" disabled={busy || !value.word.trim()} onClick={() => run(async () => setFound((await api(`lexicon/${slug}`, { action: "candidates", word: value.word, language: value.language || language })).candidates))}>Okunuş öner</button>
        </div>
        {found.length > 0 && <div className="row" role="group" aria-label="Okunuş adayları">{found.map((item) => <button key={item.spoken} type="button" className="btn spoken" aria-pressed={value.spoken === item.spoken} title={item.how} onClick={() => set({ spoken: item.spoken })}>{item.spoken}</button>)}</div>}
        <div className="row end">
          <Field label="Okunuş" hint="Motorun göreceği yazım. Metniniz değişmez."><input className="spoken" value={value.spoken} onChange={(e) => set({ spoken: e.target.value })} /></Field>
          <Select label="Nerede" value={value.voice} onChange={(voice) => set({ voice })} options={[["", "Bütün proje"], ...view.voices.map((v: Dict) => [v.key, `Yalnız ${v.name}`] as [string, string])]} />
        </div>
        <Check label="Büyük ve küçük harfi ayır" checked={value.case_sensitive} onChange={(case_sensitive) => set({ case_sensitive })} />
        <div className="row"><button type="button" className="btn main" disabled={busy || !value.word.trim() || !value.spoken.trim()} onClick={() => look({ put: [value] })}>Etkisini göster</button></div>
        {change && <div className="note stack">
          <p>{change.count} satırın okunuşu değişecek{change.audio ? `, ${change.audio} hazır ses eskiyecek` : ""}. {change.manual_kept ? `${change.manual_kept} satırdaki elle yazılmış okunuş korunur.` : ""}</p>
          {change.lines.slice(0, 5).map((l: Dict) => <p key={l.id} className="spoken"><span className="muted">{l.before}</span><br />{l.after}</p>)}
          {change.conflicts.map((c: Dict, i: number) => <p key={i} className="warn">{c.words.join(" ve ")}: {c.why}</p>)}
          <div className="row"><button type="button" className="btn main" disabled={busy} onClick={() => run(async () => { await api(`lexicon/${slug}`, { action: "apply", put: change.put, drop: change.drop, token: change.token }); setChange(null); setValue(blank); setFound([]); await reload(); onChange(); }, "Sözlük kaydedildi")}>Uygula</button><button type="button" className="btn quiet" onClick={() => setChange(null)}>Vazgeç</button></div>
        </div>}
        <h2>Bu projenin sözlüğü</h2>
        {view.conflicts.map((c: Dict, i: number) => <p key={i} className="warn">{c.words.join(" ve ")}: {c.why}</p>)}
        {view.entries.map((e: Dict) => <div key={`${e.word}|${e.language}|${e.voice}`} className="row line"><p className="grow"><b>{e.word}</b> <span className="spoken">{e.spoken}</span><br /><span className="muted">{scope(e)}, {e.used} satırda geçiyor</span></p><button type="button" className="btn quiet" disabled={busy} onClick={() => run(async () => { await api(`lexicon/${slug}`, { action: "share", put: [e] }); await reload(); }, "Ortak sözlüğe eklendi")}>Ortak sözlüğe ekle</button><button type="button" className="btn quiet" disabled={busy} onClick={() => look({ drop: [e] })}>Kaldır</button></div>)}
        {!view.entries.length && <p className="muted">Henüz kural yok.</p>}
        {view.shared.length > 0 && <><h2>Ortak sözlük</h2>{view.shared.map((e: Dict) => <div key={`${e.word}|${e.language}`} className="row line"><p className="grow"><b>{e.word}</b> <span className="spoken">{e.spoken}</span><br /><span className="muted">{e.state === "same" ? "Bu projede kullanılıyor" : e.state === "different" ? "Bu projede başka okunuş seçili" : `Bu projede yok, ${e.used} satırda geçiyor`}</span></p><button type="button" className="btn quiet" disabled={busy || e.state === "same"} onClick={() => look({ put: [e] })}>Projeye al</button><button type="button" className="btn quiet" disabled={busy} onClick={() => run(async () => { await api(`lexicon/${slug}`, { action: "unshare", drop: [e] }); await reload(); }, "Ortak sözlükten çıkarıldı")}>Ortaktan çıkar</button></div>)}</>}
      </section>
      <aside className="panel stack">
        <h2>Kulakla seçin</h2>
        <p className="muted">Adaylar aynı cümlede, adları gizli olarak seslendirilir. Dinleyip puanlar, sonra kuralı eklersiniz.</p>
        {needs && <Select label="Ses" value={ear} onChange={setEar} options={[["", "Ses seçin"], ...(voices.view?.voices ?? []).map((v: Dict) => [v.key, v.name] as [string, string])]} />}
        <div><button type="button" className="btn" disabled={busy || found.length < 2 || (needs && !ear)} onClick={() => run(async () => {
          const code = value.language || language, say = (spoken: string) => (code === "en" ? `Listen closely: ${spoken}. I will say it again: ${spoken}.` : `Şimdi dinle: ${spoken}. Bir daha söylüyorum: ${spoken}.`);
          const made = await api("rooms", { kind: "pronunciation", title: `${value.word} nasıl okunsun?`, texts: [{ text: say(value.word), language: code }], candidates: found.map((c) => ({ name: c.spoken, engine, voice: ear || null, text: say(c.spoken) })), about: { project: slug, word: value.word } });
          go(`dinleme/${made.room}`);
        })}>{found.length < 2 ? "Önce okunuş önerin" : `${found.length} okunuşu dinle`}</button></div>
        <p className="muted">{view.note}</p>
      </aside>
    </div>
  );
}

/* ---- splitting text: classic and by meaning ---------------------------------------------------------------- */
export function Segmentation({ slug }: { slug: string }) {
  const { busy, run } = useAction(), [plan, setPlan] = useState<Dict | null>(null), [name, setName] = useState("");
  return (
    <details><summary>Metni başka türlü böl (deneysel)</summary><div className="stack">
      <p className="muted">Anlam birimi, kısa cümleleri birlikte tutar ve uzun cümleyi doğal duraklarda böler. Sesin daha iyi olacağı henüz dinlenerek doğrulanmadı; bu yüzden ayrı bir kopyada denenir.</p>
      <div><button type="button" className="btn" disabled={busy} onClick={() => run(async () => setPlan(await api(`projects/${slug}/segmentation`, { mode: "semantic" })))}>Farkı göster</button></div>
      {plan && <>
        <p>{plan.lines} satır yerine {plan.lines_after} satır olur. {plan.kept} satır aynen kalır, {plan.kept_audio} hazır ses korunur, {plan.new_audio} satır yeniden üretilir.{plan.manual_readings_lost ? ` ${plan.manual_readings_lost} satırdaki elle okunuş taşınamaz.` : ""}</p>
        {plan.examples.slice(0, 4).map((e: Dict, i: number) => <div key={i} className="pair"><div>{e.before.map((text: string, j: number) => <p key={j} className="spoken">{text}</p>)}</div><div>{e.after.map((a: Dict, j: number) => <p key={j}><span className="spoken">{a.text}</span> <span className="muted">{a.reason}</span></p>)}</div></div>)}
        <div className="row end"><Field label="Kopyanın adı"><input value={name} onChange={(e) => setName(e.target.value)} /></Field><button type="button" className="btn main" disabled={busy || !name.trim()} onClick={() => run(async () => go(`kitap/${encodeURIComponent((await api(`projects/${slug}/segmentation`, { mode: "semantic", name })).slug)}`), "Kopya açıldı, asıl proje değişmedi")}>Kopyada dene</button></div>
      </>}
    </div></details>
  );
}

/* ---- project files: backup and the way back ------------------------------------------------------------------ */
export function ProjectFiles({ slug }: { slug: string }) {
  const { busy, run } = useAction(), info = useView(`projects/${slug}/upgrade`), [made, setMade] = useState<Dict | null>(null);
  return (
    <details><summary>Yedek ve proje sürümü</summary><div className="stack">
      <div className="row"><button type="button" className="btn" disabled={busy} onClick={() => run(async () => setMade(await task(await api(`projects/${slug}/backup`, {}))), "Yedek hazır")}>Projeyi yedekle</button>{made && <Finished name={made.name} ticket={made.ticket} />}</div>
      {info.view && <p className="muted">Proje klasörü: {info.view.folder}</p>}
      {info.view?.backups.length > 0 && <p><a href={`#/yukselt/${encodeURIComponent(slug)}`}>Yükseltme öncesi yedekler ({info.view!.backups.length})</a></p>}
    </div></details>
  );
}

/** Shown instead of a project made by an older VoxForge, and as the way back afterwards. */
export function UpgradePage({ path }: { path: string[] }) {
  const slug = path[0] ?? "", { view, error, reload } = useView(slug ? `projects/${slug}/upgrade` : null), { busy, run } = useAction(), [sure, setSure] = useState(0);
  if (error && !view) return <Problem text={error} retry={reload} />;
  if (!view) return <Loading />;
  const act = (body: Dict, done: string) => run(async () => { const result = await api(`projects/${slug}/upgrade`, body); await reload(); setSure(0); return result; }, done);
  return (
    <>
      <Head title={view.needed ? "Proje eski biçimde" : "Proje sürümü"} text={view.newer ? "Bu projeyi daha yeni bir VoxForge açmış. Bu sürüm onu değiştirmez." : view.needed ? "Açmadan önce ne olacağını okuyun. Siz onaylamadan dosyaya dokunulmaz." : `Proje bu VoxForge ile uyumlu (biçim ${view.version}).`} />
      <div className="stack" style={{ maxWidth: 760 }}>
        {view.needed && <>
          <ol className="how">
            <li><b>Önce yedek alınır.</b> Veritabanı aynı klasöre <code>{view.backup}</code> adıyla kopyalanır ({bytes(view.database_bytes)}).</li>
            <li><b>Sonra biçim {view.version} yerine {view.target} olur.</b> Satırlar, kayıtlar ve ses dosyaları aynen kalır.</li>
            <li><b>Eski VoxForge artık açamaz.</b> Gerekirse bu sayfadan yedeğe dönersiniz; yükseltmeden sonraki değişiklikler ayrı dosyada saklanır.</li>
          </ol>
          <div className="row"><button type="button" className="btn main" disabled={busy} onClick={() => run(async () => { await api(`projects/${slug}/upgrade`, { action: "upgrade" }); const kind = (await api(`plan/${slug}`)).kind; go(`${kind === "game" ? "oyun" : "kitap"}/${encodeURIComponent(slug)}`); }, "Yedek alındı, proje açıldı")}>Yedekle ve yükselt</button><a className="btn" href="#/">Şimdi değil</a></div>
        </>}
        <p className="muted">Klasör: {view.folder}</p>
        {view.backups.length > 0 && <section className="stack"><h2>Yedekler</h2>{view.backups.map((b: Dict) => <div key={b.version} className="row line"><p className="grow"><b>{b.name}</b><br /><span className="muted">{new Date(b.made_at * 1000).toLocaleString("tr")}, {bytes(b.bytes)}</span></p>{sure === b.version ? <><span className="warn">Bugünkü hâl ayrı dosyaya alınır.</span><button type="button" className="btn danger" disabled={busy} onClick={() => act({ action: "rollback", version: b.version }, "Yedeğe dönüldü")}>Evet, dön</button><button type="button" className="btn quiet" onClick={() => setSure(0)}>Vazgeç</button></> : <button type="button" className="btn" disabled={busy || view.version <= b.version} onClick={() => setSure(b.version)}>Bu yedeğe dön</button>}</div>)}</section>}
      </div>
    </>
  );
}

