// window_check.py'nin sayfa tarafı: tıklar, yazar, bekler, görüntü alır. Bağımlılığı yoktur (Node 22+).
const fs = require("node:fs");
const path = require("node:path");
const [port, steps, out] = process.argv.slice(2);
const sleep = (ms) => new Promise((done) => setTimeout(done, ms));

const HELPERS = `(() => { if (window.__t) return; const seen = (e) => e && e.getClientRects().length > 0; const norm = (s) => (s || "").replace(/\\s+/g, " ").trim();
  const all = (css, root) => [...(root || document).querySelectorAll(css)].filter(seen);
  const label = (e) => norm(e.getAttribute("aria-label") || e.textContent);
  const button = (text, nth = 0, root) => { const list = all("button, a, summary, [role=tab]", root).filter((e) => label(e) === text || norm(e.textContent) === text); const part = list.length ? list : all("button, a, summary, [role=tab]", root).filter((e) => norm(e.textContent).startsWith(text)); return part[nth]; };
  const field = (text) => { const f = all(".field").find((e) => norm(e.querySelector("span")?.textContent) === text) || all("label").find((e) => norm(e.textContent).startsWith(text)); return f && f.querySelector("input, textarea, select"); };
  window.__t = {
    click: (text, nth) => { const e = button(text, nth); if (!e) throw new Error("Düğme yok: " + text); if (e.disabled) throw new Error("Düğme kapalı: " + text); e.scrollIntoView({ block: "center" }); e.click(); return true; },
    enabled: (text) => { const e = button(text); return Boolean(e && !e.disabled); },
    fill: (text, value) => { const e = field(text); if (!e) throw new Error("Alan yok: " + text); if (e.type === "checkbox") { if (e.checked !== value) e.click(); return true; } const proto = e.tagName === "TEXTAREA" ? HTMLTextAreaElement : e.tagName === "SELECT" ? HTMLSelectElement : HTMLInputElement; if (e.tagName === "SELECT") { const o = [...e.options].find((x) => x.value === value || norm(x.textContent) === value || norm(x.textContent).startsWith(value)); if (!o) throw new Error("Seçenek yok: " + value); value = o.value; } Object.getOwnPropertyDescriptor(proto.prototype, "value").set.call(e, value); e.dispatchEvent(new Event(e.tagName === "SELECT" ? "change" : "input", { bubbles: true })); return true; },
    text: () => norm(document.querySelector("main")?.innerText || document.body.innerText),
    has: (text) => norm(document.body.innerText).includes(text),
    overflow: () => { const m = document.querySelector("main"); return [document.documentElement.scrollWidth - innerWidth, m ? m.scrollWidth - m.clientWidth : 0]; },
  }; })()`;

async function main() {
  let target;
  for (let i = 0; i < 240 && !target; i++) {
    const list = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
    target = list.find((item) => item.type === "page" && item.url.startsWith("http://127.0.0.1"));
    if (!target) await sleep(250);
  }
  if (!target) throw new Error("Uygulama sayfası açılmadı.");
  const socket = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((done, fail) => { socket.onopen = done; socket.onerror = fail; });
  let id = 0;
  const waiting = new Map(), errors = [];
  socket.onmessage = (event) => {
    const data = JSON.parse(event.data);
    if (data.id) { waiting.get(data.id)?.(data); waiting.delete(data.id); }
    else if (data.method === "Runtime.exceptionThrown") errors.push(data.params.exceptionDetails.exception?.description ?? data.params.exceptionDetails.text);
    else if (data.method === "Log.entryAdded" && data.params.entry.level === "error") errors.push(`${data.params.entry.text} ${data.params.entry.url ?? ""}`);
  };
  const send = (method, params = {}) => new Promise((done, fail) => { const mine = ++id; waiting.set(mine, (data) => (data.error ? fail(new Error(data.error.message)) : done(data.result))); socket.send(JSON.stringify({ id: mine, method, params })); });
  await send("Runtime.enable"); await send("Log.enable"); await send("Page.enable"); await send("DOM.enable");
  const run = async (code) => {
    await send("Runtime.evaluate", { expression: HELPERS });
    const reply = await send("Runtime.evaluate", { expression: `(async () => { ${code.includes("return ") ? code : `return (${code})`} })()`, awaitPromise: true, returnByValue: true });
    if (reply.exceptionDetails) throw new Error(reply.exceptionDetails.exception?.description?.split("\n")[0] ?? reply.exceptionDetails.text);
    return reply.result.value;
  };
  const J = JSON.stringify;
  const page = {
    run, send, sleep, errors, log: (...text) => console.log(...text),
    until: async (code, seconds = 30, what = code) => { for (const end = Date.now() + seconds * 1000; Date.now() < end; await sleep(200)) { if (await run(code).catch(() => false)) return true; } throw new Error(`Beklenen olmadı (${seconds} sn): ${what}\nSayfa: ${(await run("__t.text()")).slice(0, 700)}`); },
    click: async (text, nth = 0) => { for (let i = 0; ; i++) { try { await run(`__t.click(${J(text)}, ${nth})`); break; } catch (problem) { if (i >= 50) throw problem; await sleep(200); } } await sleep(250); },
    fill: async (label, value) => { for (let i = 0; ; i++) { try { await run(`__t.fill(${J(label)}, ${J(value)})`); break; } catch (problem) { if (i >= 25) throw problem; await sleep(200); } } await sleep(120); },
    go: async (route) => { await run(`location.hash = ${J(`#/${route}`)}; return 1`); await sleep(700); },
    has: (text, seconds = 20) => page.until(`__t.has(${J(text)})`, seconds, text),
    api: (url, body) => run(`const r = await fetch(${J(`/api/${url}`)}, ${body === undefined ? "{}" : `{ method: "POST", headers: { "Content-Type": "application/json" }, body: ${J(J(body))} }`}); return await r.json()`),
    file: async (css, file) => { const { root } = await send("DOM.getDocument"); const { nodeId } = await send("DOM.querySelector", { nodeId: root.nodeId, selector: css }); if (!nodeId) throw new Error(`Dosya alanı yok: ${css}`); await send("DOM.setFileInputFiles", { nodeId, files: [path.resolve(file)] }); await sleep(400); },
    size: async (width, height) => { await send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: false }); await sleep(350); },
    shot: async (name) => { const { data } = await send("Page.captureScreenshot", { format: "png" }); fs.writeFileSync(path.join(out, `${name}.png`), Buffer.from(data, "base64")); },
  };
  let code = 0;
  try {
    await page.until("Boolean(document.querySelector('.shell'))", 60, "uygulama kabuğu");
    await require(steps)(page);
    if (errors.length) { console.log("Sayfa hataları:", errors.slice(0, 5)); code = 1; }
  } catch (problem) {
    console.log("KALDI:", problem.message);
    await page.shot("hata").catch(() => undefined);
    code = 1;
  }
  process.exitCode = code; // kapanan pencere yanıt vermeyebilir; sonuç yine de kaybolmaz
  await send("Browser.close").catch(() => undefined);
  process.exit(code);
}
main().catch((problem) => { console.log("KALDI:", problem.message); process.exit(1); });
