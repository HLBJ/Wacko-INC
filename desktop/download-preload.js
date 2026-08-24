const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("downloadAPI", {
  onProgress: (callback) => {
    ipcRenderer.on("download:progress", (_event, payload) => callback(payload));
  },
  onError: (callback) => {
    ipcRenderer.on("download:error", (_event, payload) => callback(payload));
  },
  retry: () => ipcRenderer.send("download:retry"),
  skip: () => ipcRenderer.send("download:skip"),
});
