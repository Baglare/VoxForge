// Sayfaya açılan tek kapı: klasör seçimi, biten dosyayı Gezgin'de gösterme ve kayıt düğmesinin mikrofon izni.
const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("voxforge", {
  desktop: true,
  chooseFolder: (title) => ipcRenderer.invoke("voxforge:choose-folder", String(title ?? "")),
  microphone: (on) => ipcRenderer.invoke("voxforge:microphone", on === true),
  reveal: (ticket) => ipcRenderer.invoke("voxforge:reveal", String(ticket)),
});
