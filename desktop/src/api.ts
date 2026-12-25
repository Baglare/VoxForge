/** Everything goes to the local VoxForge process that served this page. */
export type Dict = Record<string, any>;

declare global {
  interface Window {
    voxforge?: { desktop: true; chooseFolder(title?: string): Promise<string | null>; reveal(ticket: string): Promise<void>; microphone(on: boolean): Promise<void> };
  }
}

let token = "";

/** Desktop shell adds the token itself. In a browser the one-time code in the address buys it. */
export async function connect(): Promise<void> {
  if (window.voxforge) return;
  const code = /^#code=([\w-]+)$/.exec(location.hash)?.[1];
  token = sessionStorage.getItem("voxforge") ?? "";
  if (!code) return;
  history.replaceState(null, "", "#/");
  const reply = await fetch("/api/session", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ code }) });
  if (reply.ok) sessionStorage.setItem("voxforge", (token = (await reply.json()).token));
}

export async function api<T = any>(path: string, body?: Dict | FormData, method = body ? "POST" : "GET"): Promise<T> {
  const headers: Record<string, string> = token ? { "X-VoxForge-Token": token } : {};
  const form = body instanceof FormData;
  if (body && !form) headers["Content-Type"] = "application/json";
  let reply: Response;
  try {
    reply = await fetch(`/api/${path}`, { method, headers, body: form ? body : body && JSON.stringify(body) });
  } catch {
    throw new Error("VoxForge servisine ulaşılamıyor. Uygulamayı kapatıp yeniden açın.");
  }
  const data = await reply.json().catch(() => ({ error: `Sunucu yanıtı okunamadı (${reply.status}).` }));
  if (!reply.ok) throw new Error(data.error ?? "İşlem tamamlanamadı.");
  return data as T;
}

export function form(values: Dict): FormData {
  const data = new FormData();
  for (const [key, value] of Object.entries(values)) if (value !== null && value !== undefined) data.append(key, value instanceof File ? value : String(value));
  return data;
}

const wait = (ms: number) => new Promise((done) => setTimeout(done, ms));

/** Follow a background task or export until it ends. */
export async function follow(path: string, seen?: (view: Dict) => void): Promise<any> {
  for (let pause = 250; ; pause = Math.min(1500, pause * 1.3)) {
    const view = await api(path);
    seen?.(view);
    if (view.state === "done") return view.result;
    if (view.state === "cancelled") return null;
    if (view.state !== "running") throw new Error(view.error ?? "İşlem tamamlanamadı.");
    await wait(pause);
  }
}

export const task = (view: Dict) => follow(`tasks/${view.id}`);
export const mediaUrl = (ticket: string, download = false) => `/media/${ticket}${download ? "?download=1" : ""}`;

export function clock(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) return "";
  const total = Math.max(0, seconds), hours = Math.floor(total / 3600), minutes = Math.floor((total % 3600) / 60);
  if (total < 60) return `${total.toFixed(1).replace(".", ",")} sn`;
  const rest = String(Math.floor(total % 60)).padStart(2, "0");
  return hours ? `${hours}:${String(minutes).padStart(2, "0")}:${rest}` : `${minutes}:${rest}`;
}

export function bytes(value: number | null | undefined): string {
  if (value === null || value === undefined) return "bilinmiyor";
  return value >= 1e9 ? `${(value / 1e9).toFixed(1).replace(".", ",")} GB` : `${Math.max(1, Math.round(value / 1e6))} MB`;
}

export const STATES: Record<string, [string, string]> = {
  done: ["Hazır", "good"], pending: ["Üretilmedi", "muted"], queued: ["Sırada", "muted"], running: ["Üretiliyor", "warn"], failed: ["Üretilemedi", "bad"], cancelled: ["Durduruldu", "muted"],
};
