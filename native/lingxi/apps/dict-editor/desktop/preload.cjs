const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("lingxiStudio", {
  open: (kind) => ipcRenderer.invoke("studio:open", kind),
  workbench: (action, data) => ipcRenderer.invoke("studio:rule-workspace", action, data),
  chooseSave: (kind, name) => ipcRenderer.invoke("studio:choose-save", kind, name),
  write: (token, text) => ipcRenderer.invoke("studio:write", token, text),
  readRevision: (mode, key) => ipcRenderer.invoke("studio:read-revision", mode, key),
  saveRevision: (mode, key, text, revision) => ipcRenderer.invoke("studio:save-revision", mode, key, text, revision)
});
