function createMenuTemplate({ isPackaged, showWindow, hideWindow, quit, reload, toggleDevTools, about }) {
  const view = [
    { label: 'Reload', accelerator: 'CmdOrCtrl+R', click: reload },
  ]
  if (!isPackaged) {
    view.push({ label: 'Developer Tools', accelerator: 'CmdOrCtrl+Shift+I', click: toggleDevTools })
  }
  return [
    { label: 'File', submenu: [
      { label: 'Show Personal AI Agent', accelerator: 'CmdOrCtrl+1', click: showWindow },
      { label: 'Hide to Tray', click: hideWindow },
      { type: 'separator' },
      { label: 'Quit', accelerator: 'CmdOrCtrl+Q', click: quit },
    ] },
    { label: 'View', submenu: view },
    { label: 'Window', submenu: [
      { label: 'Minimize', role: 'minimize' },
      { label: 'Close to Tray', accelerator: 'CmdOrCtrl+W', click: hideWindow },
    ] },
    { label: 'Help', submenu: [
      { label: 'About Personal AI Agent', click: about },
    ] },
  ]
}

function createTrayMenu({ showWindow, quit }) {
  return [
    { label: 'Show Personal AI Agent', click: showWindow },
    { type: 'separator' },
    { label: 'Quit', click: quit },
  ]
}

function trayIconDataUrl() {
  const svg = '<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 32 32"><rect x="1" y="1" width="30" height="30" rx="8" fill="#2563eb"/><path d="M8 17h3l2-6 4 12 2-6h5" fill="none" stroke="#fff" stroke-linecap="round" stroke-linejoin="round" stroke-width="2.5"/></svg>'
  return `data:image/svg+xml;base64,${Buffer.from(svg).toString('base64')}`
}

module.exports = { createMenuTemplate, createTrayMenu, trayIconDataUrl }
