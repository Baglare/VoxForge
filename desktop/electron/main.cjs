// VoxForge masaüstü kabuğu. Yerel servisi başlatır, belirteci isteklere kendisi ekler ve
// pencere kapanınca servisi (dolayısıyla motorları) kapatır. Sayfaya Node, kabuk veya yol verilmez.
const { app, BrowserWindow, dialog, ipcMain, Menu, session, shell } = require("electron");
const { spawn } = require("node:child_process");
const { randomBytes } = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");

const PACKAGED = fs.existsSync(path.join(process.resourcesPath, "core", "voxforge"));
const CORE = PACKAGED ? path.join(process.resourcesPath, "core") : path.resolve(__dirname, "..", "..");
const HOME = PACKAGED ? path.dirname(process.execPath) : null;
const token = randomBytes(32).toString("hex");
let origin = null, service = null, window = null, closing = false, microphoneUntil = 0;

function settings() {
  if (!HOME) return {};
  try {
    return JSON.parse(fs.readFileSync(path.join(HOME, "voxforge.json"), "utf8"));
  } catch {
    return {};
  }
}

// Boş: depodaki klasörler. Taşınabilir sürümde her şey programın yanında durur.
const dataFolder = (chosen = settings()) => process.env.VOXFORGE_DATA || chosen.data || (HOME && path.join(HOME, "data"));

function launchPlan() {
  const chosen = settings();
  const python = [chosen.python, HOME && path.join(HOME, "runtime", "python.exe"), path.join(CORE, ".venv", "Scripts", "python.exe")].find((item) => item && fs.existsSync(item));
  if (!python) throw new Error("Python ortamı bulunamadı. docs/DESKTOP.md içindeki kurulum adımlarını uygulayın.");
  const data = dataFolder(chosen);
  const args = ["-X", "utf8", "-m", "voxforge.api", "--parent", "--static", path.join(__dirname, "..", "dist")];
  if (data) args.push("--data", data);
  return { python, args };
}

function startService() {
  return new Promise((resolve, reject) => {
    const { python, args } = launchPlan();
    const env = Object.fromEntries(Object.entries(process.env).filter(([name]) => !name.toUpperCase().startsWith("PYTHON")));
    service = spawn(python, args, { cwd: CORE, env: { ...env, VOXFORGE_API_TOKEN: token, PYTHONIOENCODING: "utf-8", PYTHONNOUSERSITE: "1", PYTHONDONTWRITEBYTECODE: "1" }, stdio: ["pipe", "pipe", "pipe"], windowsHide: true });
    let out = "", problem = "";
    const late = setTimeout(() => reject(new Error("VoxForge servisi 60 saniyede açılmadı.")), 60_000);
    service.stdout.on("data", (chunk) => {
      out += chunk;
      const line = out.split("\n").find((item) => item.startsWith('{"port"'));
      if (line && !origin) { clearTimeout(late); origin = `http://127.0.0.1:${JSON.parse(line).port}`; resolve(); }
    });
    service.stderr.on("data", (chunk) => { problem = (problem + chunk).slice(-3000); });
    service.on("error", reject);
    service.on("exit", (code) => {
      clearTimeout(late);
      service = null;
      const text = `VoxForge servisi kapandı (kod ${code}).\n\n${problem.trim()}`;
      if (!origin) reject(new Error(text));
      else if (!closing && window) { origin = null; void splash(`${text}\n\nPencereyi kapatıp yeniden açın.`); }
    });
  });
}

function stopService() {
  const child = service;
  if (!child) return Promise.resolve();
  return new Promise((resolve) => {
    const late = setTimeout(() => { child.kill(); resolve(); }, 20_000); // yalnız bu uygulamanın başlattığı süreç
    child.once("exit", () => { clearTimeout(late); resolve(); });
    child.stdin.end();
  });
}

const splash = (text = "") => window.loadFile(path.join(__dirname, "splash.html"), text ? { hash: encodeURIComponent(text) } : undefined);
const ours = (url) => Boolean(origin) && url.startsWith(`${origin}/`);

function lockDown() {
  const web = session.defaultSession;
  // Her izin kapalı. Tek istisna: kayıt düğmesi basılıyken yalnız kendi sayfamıza, yalnız ses.
  const microphone = (permission, url, types) => permission === "media" && Date.now() < microphoneUntil && ours(url ?? "") && types.length > 0 && types.every((type) => type === "audio");
  web.setPermissionRequestHandler((contents, permission, answer, details) => answer(microphone(permission, details?.requestingUrl ?? contents.getURL(), details?.mediaTypes ?? [])));
  web.setPermissionCheckHandler((_contents, permission, from, details) => microphone(permission, details?.requestingUrl ?? `${from}/`, [details?.mediaType].filter(Boolean)));
  web.webRequest.onBeforeRequest((details, answer) => answer({ cancel: !(ours(details.url) || details.url.startsWith("file:///") || details.url.startsWith("devtools:") || details.url.startsWith("data:")) }));
  web.webRequest.onBeforeSendHeaders((details, answer) => answer({ requestHeaders: ours(details.url) ? { ...details.requestHeaders, "X-VoxForge-Token": token } : details.requestHeaders }));
  app.on("web-contents-created", (_event, contents) => {
    contents.setWindowOpenHandler(() => ({ action: "deny" }));
    contents.on("will-navigate", (event, url) => { if (!ours(url)) event.preventDefault(); });
    contents.on("will-attach-webview", (event) => event.preventDefault());
  });
}

function handle(name, work) {
  ipcMain.handle(name, (event, ...args) => {
    if (!ours(event.senderFrame?.url ?? "")) throw new Error("İstek kabul edilmedi.");
    return work(...args);
  });
}

handle("voxforge:microphone", (on) => { microphoneUntil = on === true ? Date.now() + 15_000 : 0; }); // izin penceresi 15 sn; açılan kayıt düğmeyle biter
handle("voxforge:choose-folder", async (title) => {
  const result = await dialog.showOpenDialog(window, { title: String(title || "Klasör seçin").slice(0, 80), properties: ["openDirectory"] });
  return result.canceled ? null : result.filePaths[0];
});
handle("voxforge:reveal", async (ticket) => {
  if (!/^[0-9a-f]{40}$/.test(ticket)) throw new Error("Dosya bulunamadı.");
  const reply = await fetch(`${origin}/api/reveal/${ticket}`, { headers: { "X-VoxForge-Token": token } });
  const body = await reply.json();
  if (!reply.ok) throw new Error(body.error);
  shell.showItemInFolder(body.path); // yalnız gösterir, çalıştırmaz
});

async function open() {
  lockDown();
  Menu.setApplicationMenu(null);
  window = new BrowserWindow({
    width: 1440, height: 900, minWidth: 720, minHeight: 560, show: false, backgroundColor: "#16231f", title: "VoxForge", icon: path.join(__dirname, "icon.png"),
    webPreferences: { preload: path.join(__dirname, "preload.cjs"), contextIsolation: true, sandbox: true, nodeIntegration: false, webviewTag: false, spellcheck: false },
  });
  window.once("ready-to-show", () => (process.env.VOXFORGE_SHOW_INACTIVE ? window.showInactive() : window.show()));
  window.on("closed", () => { window = null; });
  await splash();
  try {
    await startService();
    await window?.loadURL(`${origin}/`);
  } catch (problem) {
    if (window) await splash(problem.message);
  }
}

if (dataFolder()) app.setPath("userData", path.join(dataFolder(), "window"));
if (!app.requestSingleInstanceLock()) app.quit();
else {
  app.on("second-instance", () => { if (window) { if (window.isMinimized()) window.restore(); window.focus(); } });
  app.whenReady().then(open);
  app.on("window-all-closed", () => app.quit());
  app.on("before-quit", (event) => {
    if (closing) return;
    closing = true;
    event.preventDefault();
    void stopService().then(() => app.quit());
  });
}
