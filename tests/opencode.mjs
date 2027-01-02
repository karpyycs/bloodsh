// OpenCode's bloodsh plugin (agent/opencode/plugin.js) with a stand-in MCP process: node --test tests/opencode.mjs
import assert from 'node:assert/strict'
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { test } from 'node:test'
import { pathToFileURL } from 'node:url'

const root = resolve(import.meta.dirname, '..')
const pluginPath = join(root, 'agent/opencode/plugin.js')
const plugin = (await import(pathToFileURL(pluginPath).href)).default

// A small MCP server over stdio: answers initialize and echoes what tools/call was given.
const fake = `
let buf = ''
let dies = 0
const send = (o) => process.stdout.write(JSON.stringify(o) + '\\n')
process.stdin.setEncoding('utf8')
process.stdin.on('data', (chunk) => {
  buf += chunk
  for (let i; (i = buf.indexOf('\\n')) >= 0;) {
    const line = buf.slice(0, i); buf = buf.slice(i + 1)
    if (!line.trim()) continue
    const m = JSON.parse(line)
    if (m.method === 'initialize') { send({ jsonrpc: '2.0', id: m.id, result: { protocolVersion: '2025-06-18', capabilities: { tools: {} }, serverInfo: { name: 'fake', version: '1' } } }); continue }
    if (m.method !== 'tools/call') { send({ jsonrpc: '2.0', id: m.id, error: { code: -32601, message: 'unknown' } }); continue }
    const a = m.params.arguments
    if (m.params.name === 'run' && a.cmd === 'fail') { send({ jsonrpc: '2.0', id: m.id, result: { content: [{ type: 'text', text: 'boom' }], isError: true } }); continue }
    if (m.params.name === 'run' && a.cmd === 'crash') { process.exit(3) }
    if (m.params.name === 'run' && a.cmd === 'slow') { setTimeout(() => send({ jsonrpc: '2.0', id: m.id, result: { content: [{ type: 'text', text: 'slow:' + a.cmd }] } }), 40); continue }
    if (m.params.name === 'run') { send({ jsonrpc: '2.0', id: m.id, result: { content: [{ type: 'text', text: 'run:' + a.cmd + '|' + a.cwd + '|' + (a.timeout_ms ?? '') + '|' + (a.keep ?? '') }] } }); continue }
    if (m.params.name === 'run_batch') {
      const items = a.cmds.map((c) => typeof c === 'string' ? 's:' + c : 'o:' + c.cmd + '@' + (c.cwd ?? '') + '#' + (c.timeout_ms ?? '')).join(',')
      send({ jsonrpc: '2.0', id: m.id, result: { content: [{ type: 'text', text: 'batch:' + a.cwd + '|' + items }] } })
    }
  }
})
process.stdin.on('end', () => process.exit(0))
`
const dir = mkdtempSync(join(tmpdir(), 'bloodsh-oc-plugin-'))
const fakePath = join(dir, 'fake-mcp.mjs')
writeFileSync(fakePath, fake)
const ctx = { directory: 'C:\\work\\project' }

test('the plugin module loads without OpenCode and exposes both tools', async () => {
  assert.equal(typeof plugin, 'function')
  const hooks = await plugin({ directory: ctx.directory }, { exe: process.execPath, args: [fakePath] })
  assert.deepEqual(Object.keys(hooks.tool).sort(), ['bloodsh_run', 'bloodsh_run_batch'])
  assert.match(hooks.tool.bloodsh_run.description, /run_batch/)
  assert.match(hooks.tool.bloodsh_run_batch.description, /parallel/)
  assert.equal(typeof hooks.dispose, 'function')
  await hooks.dispose()
})

test('config hook drops the duplicate bloodsh MCP server, leaving the rest', async () => {
  const hooks = await plugin({ directory: ctx.directory }, { exe: process.execPath, args: [fakePath] })
  const cfg = { mcp: { bloodsh: { type: 'local' }, other: { type: 'remote' } }, model: 'x' }
  await hooks.config(cfg)
  assert.deepEqual(cfg.mcp, { other: { type: 'remote' } })
  assert.equal(cfg.model, 'x')
  const untouched = { model: 'y' }
  await hooks.config(untouched)
  assert.deepEqual(untouched, { model: 'y' })
  await hooks.dispose()
})

test('tools talk to the persistent MCP process and default cwd to the session folder', async () => {
  const hooks = await plugin({ directory: ctx.directory }, { exe: process.execPath, args: [fakePath] })
  const one = await hooks.tool.bloodsh_run.execute({ cmd: 'echo hi' }, ctx)
  assert.equal(one, 'run:echo hi|C:\\work\\project||')
  const two = await hooks.tool.bloodsh_run.execute({ cmd: 'pwd', cwd: 'C:\\other', timeout_ms: 5000, keep: true }, ctx)
  assert.equal(two, 'run:pwd|C:\\other|5000|true')
  const batch = await hooks.tool.bloodsh_run_batch.execute({ cmds: ['a', { cmd: 'b', cwd: 'C:\\x', timeout_ms: 9 }] }, ctx)
  assert.equal(batch, 'batch:C:\\work\\project|s:a,o:b@C:\\x#9')
  assert.equal(await hooks.tool.bloodsh_run_batch.execute({ cmds: ['a'], cwd: 'C:\\b', timeout_ms: 7 }, ctx), 'batch:C:\\b|s:a')
  await hooks.dispose()
})

test('concurrent calls, tool errors and a crashed worker recover on the next call', async () => {
  const hooks = await plugin({ directory: ctx.directory }, { exe: process.execPath, args: [fakePath] })
  const [a, b] = await Promise.all([
    hooks.tool.bloodsh_run.execute({ cmd: 'slow' }, ctx),
    hooks.tool.bloodsh_run.execute({ cmd: 'quick' }, ctx),
  ])
  assert.deepEqual([a, b], ['slow:slow', 'run:quick|C:\\work\\project||'])
  await assert.rejects(() => hooks.tool.bloodsh_run.execute({ cmd: 'fail' }, ctx), /boom/)
  await assert.rejects(() => hooks.tool.bloodsh_run.execute({ cmd: 'crash' }, ctx), /bloodsh: /)
  const again = await hooks.tool.bloodsh_run.execute({ cmd: 'after' }, ctx)
  assert.equal(again, 'run:after|C:\\work\\project||')
  await hooks.dispose()
})

test('a missing bloodsh.exe says what to do, and dispose is safe twice', async () => {
  const hooks = await plugin({ directory: ctx.directory }, { exe: join(dir, 'nope.exe') })
  await assert.rejects(() => hooks.tool.bloodsh_run.execute({ cmd: 'echo hi' }, ctx), /is missing.*bloodsh-setup/)
  await hooks.dispose()
  await hooks.dispose()
})

test('the plugin file stays free of npm dependencies and dashes', () => {
  const text = readFileSync(pluginPath, 'utf8')
  assert.ok(!/\u2013|\u2014/.test(text))
  assert.ok(!/\bbloodharness\b/i.test(text))
  assert.ok(!existsSync(join(root, 'agent/opencode/package.json')))
})

test.after(() => rmSync(dir, { recursive: true, force: true }))
