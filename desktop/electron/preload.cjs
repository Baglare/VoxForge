// Sayfaya açılan tek kapı: klasör seçimi ve biten dosyayı Gezgin'de gösterme.
const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("voxforge", {
  desktop: true,
  chooseFolder: () => ipcRenderer.invoke("voxforge:choose-folder"),
  reveal: (ticket) => ipcRenderer.invoke("voxforge:reveal", String(ticket)),
});
