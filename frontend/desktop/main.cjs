const { app, BrowserWindow, clipboard, dialog, ipcMain, Menu, Notification, shell, Tray, nativeImage } = require('electron')
const { createMenuTemplate, createTrayMenu, trayIconDataUrl } = require('./native_ui.cjs')
const crypto = require('node:crypto')
const fs = require('node:fs')
const http = require('node:http')
const net = require('node:net')
const path = require('node:path')
const { spawn } = require('node:child_process')
const { OllamaLifecycle } = require('./ollama.cjs')

const projectRoot = app.isPackaged ? app.getPath('userData') : path.resolve(__dirname, '..', '..')
const backendRoot = app.isPackaged ? path.join(process.resourcesPath, 'backend') : projectRoot
const frontendRoot = path.resolve(__dirname, '..')
const distRoot = path.join(frontendRoot, 'dist')
const pythonPath = app.isPackaged
  ? path.join(process.resourcesPath, 'python', 'python.exe')
  : path.join(projectRoot, '.venv', 'Scripts', 'python.exe')
const apiToken = crypto.randomBytes(32).toString('hex')
const ollama = new OllamaLifecycle()
let backendProcess
let uiServer
let backendPort
let uiPort
let mainWindow
let tray
let shuttingDown = false
const hasSingleInstanceLock = app.requestSingleInstanceLock()

if (!hasSingleInstanceLock) app.quit()

function availablePort() {
  return new Promise((resolve, reject) => {
    const probe = net.createServer()
    probe.once('error', reject)
    probe.listen(0, '127.0.0.1', () => {
      const port = probe.address().port
      probe.close(error => error ? reject(error) : resolve(port))
    })
  })
}

function reject(response, status, message) {
  response.writeHead(status, { 'Content-Type': 'text/plain; charset=utf-8', 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff' })
  response.end(message)
}

function validToken(value) {
  if (typeof value !== 'string' || !value.startsWith('Bearer ')) return false
  const candidate = Buffer.from(value.slice(7))
  const expected = Buffer.from(apiToken)
  return candidate.length === expected.length && crypto.timingSafeEqual(candidate, expected)
}

function mimeType(file) {
  const extension = path.extname(file).toLowerCase()
  return ({
    '.html': 'text/html; charset=utf-8',
    '.js': 'text/javascript; charset=utf-8',
    '.css': 'text/css; charset=utf-8',
    '.svg': 'image/svg+xml',
    '.png': 'image/png',
    '.jpg': 'image/jpeg',
    '.jpeg': 'image/jpeg',
    '.webp': 'image/webp',
    '.ico': 'image/x-icon',
    '.woff2': 'font/woff2',
  })[extension] || 'application/octet-stream'
}

function proxyApi(request, response) {
  const origin = 'http://127.0.0.1:' + uiPort
  if (request.headers.host !== '127.0.0.1:' + uiPort || (request.headers.origin && request.headers.origin !== origin)) {
    return reject(response, 403, 'Local desktop origin required.')
  }
  const isHealth = request.url === '/health' && request.method === 'GET'
  if (!isHealth && !validToken(request.headers.authorization)) {
    return reject(response, 401, 'Desktop API token required.')
  }

  const headers = { ...request.headers, host: '127.0.0.1:' + backendPort, connection: 'close' }
  const upstream = http.request({
    hostname: '127.0.0.1',
    port: backendPort,
    method: request.method,
    path: request.url,
    headers,
  }, upstreamResponse => {
    response.writeHead(upstreamResponse.statusCode || 502, upstreamResponse.headers)
    upstreamResponse.pipe(response)
  })
  upstream.on('error', () => {
    if (!response.headersSent) reject(response, 503, 'Local AI backend unavailable.')
    else response.destroy()
  })
  request.on('aborted', () => upstream.destroy())
  request.pipe(upstream)
}

function serveStatic(request, response) {
  if (request.method !== 'GET' && request.method !== 'HEAD') return reject(response, 405, 'Method not allowed.')
  if (request.headers.host !== '127.0.0.1:' + uiPort) return reject(response, 403, 'Local desktop host required.')

  let pathname
  try {
    pathname = decodeURIComponent(new URL(request.url, 'http://' + request.headers.host).pathname)
  } catch {
    return reject(response, 400, 'Invalid path.')
  }
  const relative = pathname === '/' ? 'index.html' : pathname.replace(/^\/+/, '')
  const target = path.resolve(distRoot, relative)
  if (target !== distRoot && !target.startsWith(distRoot + path.sep)) return reject(response, 403, 'Path denied.')

  fs.stat(target, (error, info) => {
    if (error || !info.isFile()) return reject(response, 404, 'Desktop asset not found. Run the desktop build first.')
    const headers = {
      'Content-Type': mimeType(target),
      'Content-Length': info.size,
      'Cache-Control': path.basename(target) === 'index.html' ? 'no-store' : 'public, max-age=31536000, immutable',
      'X-Content-Type-Options': 'nosniff',
      'Referrer-Policy': 'no-referrer',
      'Content-Security-Policy': "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'",
    }
    response.writeHead(200, headers)
    if (request.method === 'HEAD') return response.end()
    fs.createReadStream(target).pipe(response)
  })
}

function startUiServer() {
  uiServer = http.createServer((request, response) => {
    if (request.url === '/health' || request.url.startsWith('/api/')) return proxyApi(request, response)
    if (request.url === '/api') return proxyApi(request, response)
    serveStatic(request, response)
  })
  return new Promise((resolve, rejectPromise) => {
    uiServer.once('error', rejectPromise)
    uiServer.listen(0, '127.0.0.1', () => {
      uiPort = uiServer.address().port
      uiServer.removeListener('error', rejectPromise)
      resolve()
    })
  })
}

function probeBackend() {
  return new Promise(resolve => {
    const request = http.get('http://127.0.0.1:' + backendPort + '/health', response => {
      response.resume()
      resolve(response.statusCode === 200)
    })
    request.setTimeout(1000, () => request.destroy())
    request.on('error', () => resolve(false))
  })
}

async function startBackend() {
  if (!fs.existsSync(pythonPath)) throw new Error('The bundled Python runtime was not found.')
  if (!fs.existsSync(path.join(backendRoot, 'app', 'api', 'server.py'))) throw new Error('The Briseis backend files were not found.')

  for (const folder of ['data', 'data/edit_backups', 'knowledge_base', 'coding_workspace', 'backups']) {
    fs.mkdirSync(path.join(projectRoot, folder), { recursive: true })
  }

  backendPort = await availablePort()
  backendProcess = spawn(pythonPath, [
    '-m', 'uvicorn', 'app.api.server:app',
    '--host', '127.0.0.1',
    '--port', String(backendPort),
    '--workers', '1',
    '--no-proxy-headers',
  ], {
    cwd: backendRoot,
    env: { ...process.env, AGENT_PROJECT_ROOT: projectRoot, AGENT_API_TOKEN: apiToken, AGENT_OLLAMA_URL: 'http://127.0.0.1:11434/api/chat', AGENT_OLLAMA_EMBEDDING_URL: 'http://127.0.0.1:11434/api/embed' },
    windowsHide: true,
    stdio: 'ignore',
  })
  backendProcess.once('error', error => {
    if (!shuttingDown) dialog.showErrorBox('Briseis', 'The local backend could not start: ' + error.message)
  })

  for (let attempt = 0; attempt < 180; attempt += 1) {
    if (backendProcess.exitCode !== null) throw new Error('The local backend stopped during startup. Check the bundled runtime and backend files.')
    if (await probeBackend()) return
    await new Promise(resolve => setTimeout(resolve, 500))
  }
  throw new Error('The local backend did not become ready within 90 seconds. Check that the bundled runtime files are complete.')
}

function showWindow() {
  if (!mainWindow) return
  if (mainWindow.isMinimized()) mainWindow.restore()
  mainWindow.show()
  mainWindow.focus()
}

function hideWindow() {
  if (mainWindow) mainWindow.hide()
}

function installNativeMenu() {
  const template = createMenuTemplate({
    isPackaged: app.isPackaged,
    showWindow,
    hideWindow,
    quit: () => app.quit(),
    reload: () => mainWindow?.webContents.reload(),
    toggleDevTools: () => mainWindow?.webContents.toggleDevTools(),
    about: () => dialog.showMessageBox(mainWindow, {
      type: 'info',
      title: 'About Briseis',
      message: 'Briseis Desktop',
      detail: `Version ${app.getVersion()}\nLocal workspace application`,
    }),
  })
  Menu.setApplicationMenu(Menu.buildFromTemplate(template))
}

function installTray() {
  if (tray) return
  tray = new Tray(nativeImage.createFromDataURL(trayIconDataUrl()))
  tray.setToolTip('Briseis')
  tray.setContextMenu(Menu.buildFromTemplate(createTrayMenu({ showWindow, quit: () => app.quit() })))
  tray.on('click', showWindow)
  tray.on('double-click', showWindow)
}

function notifyReady() {
  if (!Notification.isSupported()) return
  const notification = new Notification({
    title: 'Briseis',
    body: 'Your local workspace is ready.',
  })
  notification.on('click', showWindow)
  notification.show()
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1440,
    height: 940,
    minWidth: 960,
    minHeight: 650,
    show: false,
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      sandbox: true,
      nodeIntegration: false,
      webviewTag: false,
    },
  })
  const trustedOrigin = 'http://127.0.0.1:' + uiPort
  mainWindow.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
  mainWindow.webContents.on('will-navigate', (event, targetUrl) => {
    try { if (new URL(targetUrl).origin !== trustedOrigin) event.preventDefault() } catch { event.preventDefault() }
  })
  mainWindow.webContents.session.setPermissionRequestHandler((_contents, _permission, callback) => callback(false))
  mainWindow.webContents.session.setPermissionCheckHandler(() => false)

  ipcMain.handle('desktop:connection', event => {
    if (!mainWindow || event.sender !== mainWindow.webContents || !event.senderFrame || event.senderFrame !== mainWindow.webContents.mainFrame || new URL(event.senderFrame.url).origin !== trustedOrigin) {
      throw new Error('Untrusted desktop frame.')
    }
    return { token: apiToken }
  })
  mainWindow.once('ready-to-show', () => mainWindow.show())
  mainWindow.on('closed', () => { mainWindow = undefined })
  mainWindow.on('close', event => { if (!shuttingDown) { event.preventDefault(); mainWindow.hide() } })
  return mainWindow.loadURL(trustedOrigin)
}

const REQUIRED_OLLAMA_MODELS = ['qwen3:1.7b', 'nomic-embed-text:v1.5']

async function showOllamaSetupGuide({ missingModels = REQUIRED_OLLAMA_MODELS, ollamaMissing = false } = {}) {
  const commands = missingModels.map(model => 'ollama pull ' + model).join('\n')
  const detail = ollamaMissing
    ? 'Install Ollama from the official download page. After installation, open PowerShell and run:\n\n' + commands + '\n\nThen open Briseis again.'
    : 'Open PowerShell and run these commands to download the required models:\n\n' + commands + '\n\nWhen both downloads finish, open Briseis again.'
  const result = await dialog.showMessageBox({
    type: 'info',
    title: 'Set up Briseis',
    message: ollamaMissing ? 'Briseis needs Ollama before it can start.' : 'Briseis needs two local AI models before it can start.',
    detail,
    buttons: ollamaMissing ? ['Open Ollama download page', 'Copy model commands', 'Close'] : ['Copy model commands', 'Close'],
    defaultId: 0,
    cancelId: ollamaMissing ? 2 : 1,
    noLink: true,
  })
  if (ollamaMissing && result.response === 0) await shell.openExternal('https://ollama.com/download/windows')
  if ((ollamaMissing && result.response === 1) || (!ollamaMissing && result.response === 0)) clipboard.writeText(commands)
}

app.whenReady().then(async () => {
  if (!hasSingleInstanceLock) return
  try {
    if (!fs.existsSync(path.join(distRoot, 'index.html'))) throw new Error('The production website build is missing.')
    try {
      await ollama.ensureRunning()
    } catch (error) {
      if (error instanceof Error && error.message.includes('no installed Ollama executable was found')) {
        await showOllamaSetupGuide({ ollamaMissing: true })
        app.quit()
        return
      }
      throw error
    }
    const missingModels = await ollama.missingModels(REQUIRED_OLLAMA_MODELS)
    if (missingModels.length) {
      await showOllamaSetupGuide({ missingModels })
      app.quit()
      return
    }
    await startBackend()
    await startUiServer()
    installNativeMenu()
    installTray()
    await createWindow()
    notifyReady()
  } catch (error) {
    const message = error instanceof Error ? error.message : 'Unexpected desktop startup error.'
    dialog.showErrorBox('Briseis could not start', message)
    app.quit()
  }
})

app.on('second-instance', showWindow)
app.on('activate', showWindow)
app.on('window-all-closed', () => {})

app.on('before-quit', () => {
  shuttingDown = true
  ipcMain.removeHandler('desktop:connection')
  if (uiServer) uiServer.close()
  if (backendProcess && backendProcess.exitCode === null) backendProcess.kill()
  ollama.stopOwnedProcess()
  if (tray) { tray.destroy(); tray = undefined }
})

