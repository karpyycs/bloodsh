/**
 * bloodsh for OpenCode (Windows).
 *
 * OpenCode runs plugins in its own server process. This plugin adds `bloodsh_run` and
 * `bloodsh_run_batch` and talks newline-delimited JSON-RPC to one persistent
 * `bloodsh.exe` (its MCP server) over stdio. That skips spawning a shell process for
 * every tool call and keeps bloodsh's warm Bash pool, caches and compact output.
 *
 * It replaces OpenCode's own MCP client for bloodsh when both are installed: the
 * config hook drops the `bloodsh` MCP server from the live config, so the tools are
 * listed once. The MCP entry in opencode.json stays as a fallback for older OpenCode
 * versions or if this plugin is removed.
 *
 * No npm dependencies: `@opencode-ai/plugin` (and its zod) come from OpenCode's loader;
 * the small fallback only keeps plain Node tests and unusual loaders working.
 */
import { spawn } from 'node:child_process'
import { existsSync } from 'node:fs'
import { join } from 'node:path'

let tool
try {
  const mod = await import('@opencode-ai/plugin')
  tool = mod.tool
} catch {
  const chain = (o) => {
    o.describe = () => o
    o.optional = () => o
    o.int = () => o
    o.default = () => o
    return o
  }
  const field = (type) => chain({ type })
  const z = {
    string: () => field('string'),
    number: () => field('number'),
    boolean: () => field('boolean'),
    array: (items) => chain({ type: 'array', items }),
    union: (anyOf) => chain({ anyOf }),
    object: (shape) => chain({ type: 'object', properties: shape, required: Object.keys(shape) }),
  }
  tool = (def) => def
  tool.schema = z
}
const z = tool.schema

function defaultExe() {
  const home = process.env.USERPROFILE || process.env.HOME || ''
  return join(home, '.bloodsh', 'bloodsh.exe')
}

function textOf(result) {
  const content = Array.isArray(result?.content) ? result.content : []
  return content.map((c) => (c && typeof c.text === 'string' ? c.text : '')).join('')
}

/** One persistent bloodsh.exe MCP process, started lazily and restarted if it ends. */
class Worker {
  constructor(exe, args) {
    this.exe = exe
    this.args = args
    this.child = null
    this.ready = null
    this.next = 1
    this.buf = ''
    this.pending = new Map()
    this.dead = null
  }

  start() {
    if (this.child) return
    if (!existsSync(this.exe)) throw new Error(`bloodsh: ${this.exe} is missing. Run bloodsh-setup.exe again.`)
    const child = spawn(this.exe, this.args, { stdio: ['pipe', 'pipe', 'ignore'], windowsHide: true })
    this.child = child
    this.buf = ''
    child.stdout.setEncoding('utf8')
    child.stdout.on('data', (chunk) => {
      this.buf += chunk
      for (let i; (i = this.buf.indexOf('\n')) >= 0;) {
        const line = this.buf.slice(0, i).trim()
        this.buf = this.buf.slice(i + 1)
        if (!line) continue
        let msg
        try { msg = JSON.parse(line) } catch { continue }
        if (msg.id === undefined || msg.id === null) continue
        const p = this.pending.get(msg.id)
        if (!p) continue
        this.pending.delete(msg.id)
        p.resolve(msg)
      }
    })
    const fail = (why) => {
      if (this.child !== child) return
      this.child = null
      this.ready = null
      for (const p of this.pending.values()) p.reject(new Error(`bloodsh: ${why}`))
      this.pending.clear()
    }
    child.on('error', (e) => fail(e?.message || 'could not start'))
    child.on('exit', (code) => fail(`stopped (exit ${code})`))
    this.ready = this.send('initialize', {
      protocolVersion: '2025-06-18',
      capabilities: {},
      clientInfo: { name: 'opencode', version: '1' },
    })
    this.ready.catch(() => {})
  }

  send(method, params) {
    if (!this.child) throw new Error('bloodsh: not started')
    const id = this.next++
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject })
      try {
        this.child.stdin.write(JSON.stringify({ jsonrpc: '2.0', id, method, params }) + '\n')
      } catch (e) {
        this.pending.delete(id)
        reject(new Error(`bloodsh: ${e?.message || 'write failed'}`))
      }
    })
  }

  async call(name, args) {
    this.start()
    if (this.ready) await this.ready
    const msg = await this.send('tools/call', { name, arguments: args })
    if (msg.error) throw new Error(`bloodsh: ${msg.error.message || 'request failed'}`)
    const result = msg.result || {}
    const text = textOf(result)
    if (result.isError) throw new Error(text || 'bloodsh: tool failed')
    return text || '(no output)'
  }

  stop() {
    const child = this.child
    this.child = null
    this.ready = null
    for (const p of this.pending.values()) p.reject(new Error('bloodsh: stopped'))
    this.pending.clear()
    if (!child) return
    try { child.stdin.end() } catch {}
    const timer = setTimeout(() => { try { child.kill() } catch {} }, 400)
    if (timer && typeof timer.unref === 'function') timer.unref()
  }
}

export default async function plugin(input, options) {
  const exe = options?.exe || process.env.BLOODSH_EXE || defaultExe()
  const args = Array.isArray(options?.args) ? options.args.map(String) : []
  const worker = new Worker(exe, args)
  if (existsSync(exe)) {
    try { worker.start() } catch {}
  }

  const call = (name, args) => worker.call(name, args)

  return {
    config: async (config) => {
      if (config && config.mcp && typeof config.mcp === 'object' && config.mcp.bloodsh) delete config.mcp.bloodsh
    },
    dispose: async () => {
      worker.stop()
    },
    tool: {
      bloodsh_run: tool({
        description:
          'Run one bash command through bloodsh (Git Bash on Windows, compact output). Fresh shell each call; no stdin, pass flags like -y. Reading and searching are fast; never start another program once per file. For 2+ independent commands use bloodsh_run_batch; chain dependent steps with && in one command.',
        args: {
          cmd: z.string().describe('bash command'),
          cwd: z.string().optional().describe('absolute project folder'),
          timeout_ms: z.number().int().optional().describe('default 120000'),
          keep: z.boolean().optional().describe('leave it running at timeout_ms and reply with output so far: dev servers, or logins the user finishes (short timeout_ms, show them the code or link)'),
        },
        execute: async (a, ctx) => {
          const args = { ...a, cwd: a.cwd || ctx?.directory }
          for (const k of Object.keys(args)) if (args[k] === undefined) delete args[k]
          return call('run', args)
        },
      }),
      bloodsh_run_batch: tool({
        description:
          'Run independent bash commands in parallel in one call, all results in one reply. Use for every read, search and check you can foresee; if one needs another result, join them with && in one command. Each item is a string, or {cmd, cwd?, timeout_ms?}. Same rules as bloodsh_run.',
        args: {
          cmds: z
            .array(
              z.union([
                z.string(),
                z.object({
                  cmd: z.string(),
                  cwd: z.string().optional(),
                  timeout_ms: z.number().int().optional(),
                }),
              ]),
            )
            .describe('commands to run at the same time'),
          cwd: z.string().optional().describe('absolute project folder'),
          timeout_ms: z.number().int().optional().describe('default 120000'),
        },
        execute: async (a, ctx) => {
          const args = { cmds: a.cmds, cwd: a.cwd || ctx?.directory, timeout_ms: a.timeout_ms }
          for (const k of Object.keys(args)) if (args[k] === undefined) delete args[k]
          return call('run_batch', args)
        },
      }),
    },
  }
}
