const assert = require('node:assert/strict')
const { EventEmitter } = require('node:events')
const { test } = require('node:test')
const { OllamaLifecycle } = require('./ollama.cjs')

function fakeChild() {
  const child = new EventEmitter()
  child.exitCode = null
  child.killed = false
  child.kill = () => {
    child.killed = true
    child.exitCode = 0
    child.emit('exit', 0, null)
    return true
  }
  return child
}

test('reuses a healthy local Ollama without taking ownership', async () => {
  let spawnCount = 0
  const lifecycle = new OllamaLifecycle({
    probe: async () => true,
    spawnProcess: () => { spawnCount += 1 },
  })
  assert.deepEqual(await lifecycle.ensureRunning(), { status: 'reused' })
  assert.equal(spawnCount, 0)
  assert.equal(lifecycle.stopOwnedProcess(), false)
})

test('leaves a busy unhealthy local port untouched', async () => {
  let spawnCount = 0
  const lifecycle = new OllamaLifecycle({
    probe: async () => false,
    portAvailable: async () => false,
    findExecutable: () => 'C:\\Ollama\\ollama.exe',
    spawnProcess: () => { spawnCount += 1 },
  })
  await assert.rejects(lifecycle.ensureRunning(), /occupied.*left untouched/)
  assert.equal(spawnCount, 0)
})

test('does not download or launch when no installed executable is found', async () => {
  let spawnCount = 0
  const lifecycle = new OllamaLifecycle({
    probe: async () => false,
    portAvailable: async () => true,
    findExecutable: () => null,
    spawnProcess: () => { spawnCount += 1 },
  })
  await assert.rejects(lifecycle.ensureRunning(), /Install or start Ollama manually/)
  assert.equal(spawnCount, 0)
})

test('starts on loopback only and stops only the owned child', async () => {
  const child = fakeChild()
  let probes = 0
  let spawned
  const lifecycle = new OllamaLifecycle({
    env: { LOCALAPPDATA: 'C:\\Users\\fixture\\AppData\\Local' },
    probe: async () => ++probes >= 3,
    portAvailable: async () => true,
    findExecutable: () => 'C:\\Ollama\\ollama.exe',
    spawnProcess: (file, args, options) => {
      spawned = { file, args, options }
      return child
    },
    delay: async () => undefined,
    timeoutMs: 20,
    intervalMs: 1,
  })
  assert.deepEqual(await lifecycle.ensureRunning(), { status: 'started' })
  assert.equal(spawned.file, 'C:\\Ollama\\ollama.exe')
  assert.deepEqual(spawned.args, ['serve'])
  assert.equal(spawned.options.shell, false)
  assert.equal(spawned.options.windowsHide, true)
  assert.equal(spawned.options.env.OLLAMA_HOST, '127.0.0.1:11434')
  assert.equal(lifecycle.stopOwnedProcess(), true)
  assert.equal(child.killed, true)
  assert.equal(lifecycle.stopOwnedProcess(), false)
})

test('terminates only its child if startup never becomes healthy', async () => {
  const child = fakeChild()
  const lifecycle = new OllamaLifecycle({
    probe: async () => false,
    portAvailable: async () => true,
    findExecutable: () => 'C:\\Ollama\\ollama.exe',
    spawnProcess: () => child,
    timeoutMs: 0,
    intervalMs: 1,
  })
  await assert.rejects(lifecycle.ensureRunning(), /did not become ready/)
  assert.equal(child.killed, true)
  assert.equal(lifecycle.stopOwnedProcess(), false)
})