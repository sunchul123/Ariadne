const {contextBridge, ipcRenderer} = require('electron')
contextBridge.exposeInMainWorld('lumina', {
  command: name => ipcRenderer.send('desktop-command',name),
  inspectFolder: () => ipcRenderer.invoke('inspect-folder'),
  appearance: dark => ipcRenderer.send('appearance', Boolean(dark)),
  onShortcut: callback => {
    const handle = (_, command) => callback(command)
    ipcRenderer.on('shortcut', handle)
    return () => ipcRenderer.removeListener('shortcut', handle)
  }
})
