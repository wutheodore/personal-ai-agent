const { contextBridge, ipcRenderer } = require('electron')

contextBridge.exposeInMainWorld('agentDesktop', Object.freeze({
  getConnection: () => ipcRenderer.invoke('desktop:connection'),
}))
