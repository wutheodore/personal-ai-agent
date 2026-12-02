const fs = require('node:fs')
const http = require('node:http')
const net = require('node:net')
const path = require('node:path')
const { spawn } = require('node:child_process')

const OLLAMA_HOST = '127.0.0.1'
const OLLAMA_PORT = 11434
const OLLAMA_ORIGIN = `http://${OLLAMA_HOST}:${OLLAMA_PORT}`

function probeOllama(timeoutMs = 1200) {
  return new Promise(resolve => {
    const request = http.get(`${OLLAMA_ORIGIN}/api/version`, response => {
      response.resume()
      resolve(response.statusCode === 200)
    })
    request.setTimeout(timeoutMs, () => request.destroy())
    request.on('error', () => resolve(false))
  })
}

function portAvailable(port = OLLAMA_PORT, host = OLLAMA_HOST) {
  return new Promise((resolve, reject) => {
    const server = net.createServer()
    server.once('error', error => {
      if (error.code === 'EADDRINUSE' || error.code === 'EACCES') resolve(false)
      else reject(error)
    })
    server.listen(port, host, () => {
      server.close(error => error ? reject(error) : resolve(true))
    })
  })
}

function getInstalledModels(timeoutMs = 5000) {
  return new Promise((resolve, reject) => {
    const request = http.get(`${OLLAMA_ORIGIN}/api/tags`, response => {
      const chunks = []
      response.on('data', chunk => chunks.push(chunk))
      response.on('end', () => {
        if (response.statusCode !== 200) return reject(new Error('Could not read the Ollama model list.'))
        try {
          const payload = JSON.parse(Buffer.concat(chunks).toString('utf8'))
          resolve(Array.isArray(payload.models) ? payload.models.map(model => model.name).filter(name => typeof name === 'string') : [])
        } catch {
          reject(new Error('Ollama returned an invalid model list.'))
        }
      })
    })
    request.setTimeout(timeoutMs, () => request.destroy(new Error('Ollama model check timed out.')))
    request.on('error', reject)
  })
}

function isFile(file) {
  try { return fs.statSync(file).isFile() } catch { return false }
}

function findOllamaExecutable(env = process.env, platform = process.platform) {
  const override = typeof env.AGENT_OLLAMA_EXECUTABLE === 'string'
    ? env.AGENT_OLLAMA_EXECUTABLE.trim()
    : ''
  if (override) return path.isAbsolute(override) && isFile(override) ? override : null
  if (platform !== 'win32') return null

  const candidates = []
  if (env.LOCALAPPDATA) candidates.push(path.join(env.LOCALAPPDATA, 'Programs', 'Ollama', 'ollama.exe'))
  if (env.PROGRAMFILES) candidates.push(path.join(env.PROGRAMFILES, 'Ollama', 'ollama.exe'))
  return candidates.find(isFile) || null
}

class OllamaLifecycle {
  constructor(options = {}) {
    this.probe = options.probe || probeOllama
    this.portAvailable = options.portAvailable || portAvailable
    this.findExecutable = options.findExecutable || findOllamaExecutable
    this.spawnProcess = options.spawnProcess || spawn
    this.delay = options.delay || (ms => new Promise(resolve => setTimeout(resolve, ms)))
    this.env = options.env || process.env
    this.timeoutMs = options.timeoutMs ?? 30000
    this.intervalMs = options.intervalMs ?? 500
    this.ownedProcess = null
  }

  async ensureRunning() {
    if (await this.probe()) return { status: 'reused' }
    if (this.ownedProcess && this.ownedProcess.exitCode === null) {
      throw new Error('The Ollama process started by this app is still running but not ready.')
    }
    if (!await this.portAvailable()) {
      throw new Error('Ollama port 11434 is occupied but its local API is not healthy; the existing process was left untouched.')
    }
    const executable = this.findExecutable(this.env)
    if (!executable) {
      throw new Error('A local Ollama service is unavailable and no installed Ollama executable was found. Install or start Ollama manually; the desktop app will not download software.')
    }

    const child = this.spawnProcess(executable, ['serve'], {
      cwd: path.dirname(executable),
      env: { ...this.env, OLLAMA_HOST: `${OLLAMA_HOST}:${OLLAMA_PORT}` },
      shell: false,
      windowsHide: true,
      stdio: 'ignore',
    })
    this.ownedProcess = child
    let spawnError = null
    child.once('error', error => { spawnError = error })

    try {
      for (let elapsed = 0; elapsed <= this.timeoutMs; elapsed += this.intervalMs) {
        if (spawnError) throw new Error(`The installed Ollama process could not start: ${spawnError.message}`)
        if (child.exitCode !== null) throw new Error('The Ollama process stopped before becoming ready.')
        if (await this.probe()) return { status: 'started' }
        if (elapsed < this.timeoutMs) await this.delay(this.intervalMs)
      }
      throw new Error('The local Ollama API did not become ready within 30 seconds.')
    } catch (error) {
      if (this.ownedProcess === child) {
        this.ownedProcess = null
        if (child.exitCode === null) child.kill()
      }
      throw error
    }
  }

  async missingModels(requiredModels) {
    const installed = new Set(await getInstalledModels())
    return requiredModels.filter(model => !installed.has(model))
  }

  stopOwnedProcess() {
    const child = this.ownedProcess
    this.ownedProcess = null
    if (!child || child.exitCode !== null) return false
    child.kill()
    return true
  }
}

module.exports = { OllamaLifecycle, findOllamaExecutable, portAvailable, probeOllama }
