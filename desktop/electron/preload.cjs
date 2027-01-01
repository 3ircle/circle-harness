const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('circleDesktop', {
  isElectron: true,
  platform: process.platform,
  pickFolder: () => ipcRenderer.invoke('dialog:pickFolder'),
  getConfig: () => ipcRenderer.invoke('app:getConfig'),
  openExternal: (url) => ipcRenderer.invoke('shell:openExternal', url),
  setTitleBarTheme: (payload) => ipcRenderer.invoke('window:setTitleBarTheme', payload),
});
