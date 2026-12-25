import { api, clock, type Dict } from "./api";
import type { Notice } from "./main";
import { Loading, Meter, Problem, useAction, useApp, useView } from "./ui";

const PAGE: Record<string, string> = { game: "oyun", book: "kitap", dub: "kitap" };
const ago = (at: number) => { const s = Math.max(0, Date.now() / 1000 - at); return s < 60 ? "az önce" : s < 3600 ? `${Math.floor(s / 60)} dk önce` : `${Math.floor(s / 3600)} sa önce`; };

/** One place for everything that runs, waits, failed or just finished. */
export function Jobs({ notices, close }: { notices: Notice[]; close(): void }) {
  const { state } = useApp(), { view, error, reload } = useView("jobs", (v) => v.queues.some((q: Dict) => q.running) || v.tasks.some((x: Dict) => x.state === "running") || v.exports.some((x: Dict) => x.state === "running"));
  const { busy, run } = useAction(), queue = (slug: string, action: string, done?: string) => run(async () => { await api(`projects/${slug}/run`, { action }); await reload(); }, done);
  const link = (item: Dict) => (item.project?.startsWith("dinleme/") ? `#/${item.project}` : null);
  const ended = view?.tasks.filter((x: Dict) => x.state !== "running") ?? [], live = view?.tasks.filter((x: Dict) => x.state === "running") ?? [];
  return (
    <aside className="drawer" aria-label="İşler ve bildirimler">
      <div className="row"><h2 className="grow">İşler</h2><button type="button" className="btn quiet" onClick={close}>Kapat</button></div>
      {error && <Problem text={error} retry={reload} />}
      {!view ? <Loading /> : <div className="stack">
        <p className="muted">Ekran kartında aynı anda tek ses üretilir. Üretim sürerken metin düzenleyebilir, ses dinleyebilir ve sayfa değiştirebilirsiniz.</p>
        {view.queues.map((q: Dict) => (
          <article key={q.slug} className="job">
            <div className="row"><a className="grow" href={`#/${PAGE[q.kind] ?? "kitap"}/${encodeURIComponent(q.slug)}/uret`}>{q.name}</a><span className={q.running ? "warn" : q.counts.failed ? "bad" : "muted"}>{q.running ? "Üretiliyor" : q.counts.failed ? `${q.counts.failed} satır üretilemedi` : "Duraklatıldı"}</span></div>
            <Meter counts={q.counts} total={q.total} />
            <p className="muted">{q.counts.done ?? 0} / {q.total} hazır{q.counts.queued ? `, ${q.counts.queued} sırada` : ""}</p>
            {q.error && <p className="bad">{q.error}</p>}
            <div className="row">{q.running ? <><button type="button" className="btn" disabled={busy} onClick={() => queue(q.slug, "pause", "Bu satırdan sonra duracak")}>Duraklat</button><button type="button" className="btn danger" disabled={busy} onClick={() => queue(q.slug, "stop", "Sıra boşaltıldı")}>Durdur</button></>
              : q.counts.queued ? <button type="button" className="btn" disabled={busy} onClick={() => queue(q.slug, "resume")}>Kaldığı yerden sür</button> : null}
              {!q.running && q.counts.failed ? <button type="button" className="btn" disabled={busy} onClick={() => queue(q.slug, "start")}>Yeniden dene</button> : null}</div>
          </article>))}
        {live.map((x: Dict) => (
          <article key={x.id} className="job">
            <div className="row"><b className="grow">{x.label}</b>{link(x) && <a href={link(x)!}>Aç</a>}{x.can_stop && <button type="button" className="btn" disabled={busy} onClick={() => run(async () => { await api(`tasks/${x.id}/stop`, {}); await reload(); }, "Şu anki adım bitince duracak")}>Durdur</button>}</div>
            {x.progress === null ? <progress aria-label={x.label} /> : <progress value={x.progress} max={1} aria-label={x.label} />}
            <p className="muted">{x.stopping ? "Şu anki adım bitince duracak." : x.progress === null ? "Sürüyor; bu işin ortası ölçülemez." : `%${Math.round(x.progress * 100)}`}</p>
          </article>))}
        {view.exports.filter((x: Dict) => x.state === "running").map((x: Dict) => <article key={x.id} className="job"><div className="row"><b className="grow">Dışa aktarma</b><button type="button" className="btn" onClick={() => run(async () => { await api(`exports/${x.id}/cancel`, {}); await reload(); }, "Dışa aktarma iptal edildi")}>Durdur</button></div><progress value={x.progress} max={1} aria-label="Dışa aktarma" /></article>)}
        {!view.queues.length && !live.length && <p>Şu an çalışan iş yok.{state.worker.engine ? "" : " Bellekte model de yok."}</p>}
        {ended.length > 0 && <><h3>Bitenler</h3>{ended.map((x: Dict) => <div key={x.id} className="done-job"><span className={x.state === "failed" ? "bad" : x.state === "cancelled" ? "warn" : "good"}>{x.state === "failed" ? "Olmadı" : x.state === "cancelled" ? "Durduruldu" : "Bitti"}</span><span>{x.label}{x.error && <span className="bad">: {x.error}</span>}{link(x) && <> <a href={link(x)!}>Aç</a></>}</span><span className="muted">{ago(x.at)}</span></div>)}</>}
        {notices.length > 0 && <><h3>Bildirimler</h3>{notices.map((n) => <div key={n.id} className="done-job"><span className={n.bad ? "bad" : "muted"}>{clock((Date.now() - n.at) / 1000)}</span><span>{n.text}</span></div>)}</>}
      </div>}
    </aside>
  );
}
