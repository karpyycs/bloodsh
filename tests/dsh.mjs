// DSH's shell plugin, agent/dsh, with stand-ins for the parts of DSH it touches: node --test tests/dsh.mjs
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { test } from 'node:test'
import { DENIED, IDLE_MS, apply, bashPath, boxed, executorFrom, inject, name, settingsOf, swapTools } from '../agent/dsh/index.js'

const root = resolve(import.meta.dirname, '..')
class Base {
  constructor(ctx) { this.ctx = ctx }
  async execute(spec) { return spec }
  async confine() { throw new Error('ours comes first') }
  resolve() {}
}
const fiberOf = (callback, uid = 1) => ({
  uid, runtime: { callback },
  _runner: { ctx: 'its ctx', config: { a: 1 }, resolveConfig: (c) => ({ ...c, b: 2 }), execute() { return callback(this.ctx, this.config) } },
})

test('package.json is what DSH needs, with the version of bloodsh', () => {
  const p = JSON.parse(readFileSync(join(root, 'agent/dsh/package.json'), 'utf8'))
  const version = /^const VERSION: str = "(.*)"/m.exec(readFileSync(join(root, 'main.blood'), 'utf8'))[1]
  assert.deepEqual([p.name, p.version, p.type, p.main], ['bloodsh-dsh-shell', version, 'module', 'index.js'])
  assert.equal(p.dependencies, undefined)
})

test('it is a plugin, and bash.exe is beside its folder', () => {
  assert.equal(name, 'bloodsh-shell')
  assert.equal(typeof apply, 'function')
  assert.ok(inject.includes('loader') && inject.includes('sandbox'))
  assert.equal(bashPath, join(root, 'agent', 'sh', 'bash.exe'))
})

test('the executor starts bloodsh, and tells DSH that it is a Bash', async () => {
  const seen = []
  const ctx = { sandbox: { confine: async (...a) => { seen.push(a); return { argv: ['boxed'], denialSignatures: ['access is denied'] } } } }
  const shell = new (executorFrom(Base, 'B:\\bash.exe'))(ctx)
  assert.deepEqual(shell.program, { dialect: 'bash', executable: 'B:\\bash.exe' })
  const made = await shell.confine('echo "a b"; exit 3', 'policy', 'signal')
  assert.deepEqual(seen, [[['B:\\bash.exe', '-c', 'echo "a b"; exit 3'], 'policy', 'signal']])
  assert.deepEqual(made, { argv: ['boxed'], denialSignatures: ['access is denied', ...DENIED] })
  for (const d of DENIED) assert.equal(d, d.toLowerCase())
})

test('a command in the sandbox never reaches the daemon outside', async () => {
  const shell = new (executorFrom(Base, 'b'))({})
  let shared
  for (const mode of ['workspace-write', 'read-only', 'a new one', undefined]) {
    const spec = { env: { MINE: '1', LANG: 'en_US.UTF-8', LC_ALL: 'de_DE.UTF-8', LANGUAGES: 'x', BLOODSH_PIPE: 'shared', BLOODSH_NOBASH: '0' }, sandboxPolicy: mode && { mode } }
    const a = await shell.execute(spec), b = await shell.execute(spec)
    assert.match(a.env.BLOODSH_PIPE, /^bloodsh-dsh-[0-9a-f-]{36}$/)
    // One worker for the whole executor: its commands share the same sandbox daemon.
    assert.equal(a.env.BLOODSH_PIPE, b.env.BLOODSH_PIPE)
    if (shared === undefined) shared = a.env.BLOODSH_PIPE
    assert.equal(a.env.BLOODSH_PIPE, shared)
    assert.deepEqual([a.env.MINE, a.env.BLOODSH_NOBASH, a.env.LANG, a.env.LC_ALL, a.env.LANGUAGES], ['1', '1', '', '', 'x'])
    assert.equal(a.env.BLOODSH_IDLE_MS, IDLE_MS)
    assert.equal(spec.env.BLOODSH_PIPE, 'shared')
  }
  const other = new (executorFrom(Base, 'b'))({})
  const c = await other.execute({ env: { MINE: '1' }, sandboxPolicy: { mode: 'read-only' } })
  assert.notEqual(c.env.BLOODSH_PIPE, shared)
  const free = { env: { MINE: '1' }, sandboxPolicy: { mode: 'danger-full-access' } }
  assert.equal(await shell.execute(free), free)
  assert.deepEqual(Object.keys(boxed({})).sort(), ['BLOODSH_IDLE_MS', 'BLOODSH_NOBASH', 'BLOODSH_PIPE'])
  assert.equal(boxed({}, 'bloodsh-dsh-fixed').BLOODSH_PIPE, 'bloodsh-dsh-fixed')
})

test('another DSH is refused with a reason', () => {
  assert.throws(() => executorFrom(class {}), /this version of DSH/)
  assert.throws(() => executorFrom(undefined), /this version of DSH/)
  const pwsh = { apply() {} }
  const ctx = { registry: new Map([[pwsh, { fibers: [{ runtime: { callback: pwsh.apply } }] }]]), on: () => () => {} }
  assert.throws(() => swapTools(ctx, pwsh, { apply() {} }), /this version of DSH/)
})

test('each pwsh tool becomes bash, no other plugin does, and back', () => {
  const pwsh = { apply: (c, o) => ['pwsh', c, o] }, bash = { apply: (c, o) => ['bash', c, o] }, other = { apply: () => 'other' }
  let listen, options
  const early = fiberOf(pwsh.apply), late = fiberOf(pwsh.apply), foreign = fiberOf(other.apply)
  const ctx = { registry: new Map([[pwsh, { fibers: [early] }]]), on: (event, f, o) => { assert.equal(event, 'internal/plugin'); listen = f; options = o; return () => { listen = undefined } } }
  const undo = swapTools(ctx, pwsh, bash)
  assert.deepEqual(options, { global: true })
  listen(late); listen(late); listen(foreign)
  for (const f of [early, late]) assert.deepEqual(f._runner.execute(), ['bash', 'its ctx', { a: 1, b: 2 }])
  assert.equal(foreign._runner.execute(), 'other')
  undo()
  assert.equal(listen, undefined)
  for (const f of [early, late]) assert.equal(f._runner.execute()[0], 'pwsh')
})

test('the settings of its PowerShell count for this one', () => {
  const entry = (name, config) => ({ options: { name, config } })
  const loader = (...e) => ({ entries: () => e.values() })
  assert.deepEqual(settingsOf(loader(entry('x', 1), entry('@deepseek-ai/dsh-pwsh-sandbox', { timeoutMs: 5 }))), { timeoutMs: 5 })
  assert.equal(settingsOf(loader(entry('x', 1))), undefined)
})

test('without bash.exe it says what to do', { skip: process.platform !== 'win32' }, async () => {
  await assert.rejects(apply({}), /bash\.exe is missing.*bloodsh-setup/)
})
