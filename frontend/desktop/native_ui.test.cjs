const assert = require('node:assert/strict')
const { test } = require('node:test')
const { createMenuTemplate, createTrayMenu, trayIconDataUrl } = require('./native_ui.cjs')

const noop = () => undefined
const handlers = { showWindow: noop, hideWindow: noop, quit: noop, reload: noop, toggleDevTools: noop, about: noop }

test('native menus expose show, hide, reload, about and explicit quit actions', () => {
  const menu = createMenuTemplate({ isPackaged: true, ...handlers })
  const labels = menu.flatMap(group => group.submenu.map(item => item.label))
  assert.deepEqual(labels, [
    'Show Personal AI Agent', 'Hide to Tray', undefined, 'Quit',
    'Reload', 'Minimize', 'Close to Tray', 'About Personal AI Agent',
  ])
  assert.equal(menu[0].submenu[0].accelerator, 'CmdOrCtrl+1')
  assert.equal(menu[0].submenu[3].accelerator, 'CmdOrCtrl+Q')
  assert.equal(menu[1].submenu[0].accelerator, 'CmdOrCtrl+R')
  assert.equal(menu[1].submenu.some(item => item.label === 'Developer Tools'), false)
})

test('developer tools are available only in an unpackaged build', () => {
  const menu = createMenuTemplate({ isPackaged: false, ...handlers })
  assert.equal(menu[1].submenu.at(-1).label, 'Developer Tools')
})

test('tray offers only show and explicit quit actions', () => {
  const menu = createTrayMenu({ showWindow: noop, quit: noop })
  assert.deepEqual(menu.map(item => item.label), ['Show Personal AI Agent', undefined, 'Quit'])
})

test('tray icon is a self-contained SVG data URL', () => {
  const icon = trayIconDataUrl()
  assert.match(icon, /^data:image\/svg\+xml;base64,/)
  assert.match(Buffer.from(icon.split(',')[1], 'base64').toString(), /<svg /)
})
