/**
 * bloodsh as the shell of DSH (DeepSeek Harness) on Windows. bloodsh-setup.exe puts this into ~/.bloodsh/dsh and one row into
 * $DSH_HOME/cordis.patch.yml that names it.
 *
 * DSH has one shell for all, `ctx.shell`. On Windows that is PowerShell; this is DSH's own Bash executor instead, with
 * bloodsh as its bash.exe: time limits, cut output, background jobs and the sandbox stay DSH's. Nothing is imported from
 * here by name, since a file outside of DSH can't find its packages: they come through its loader.
 */
import { randomUUID } from 'node:crypto'
import { existsSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const EXECUTOR = '@deepseek-ai/dsh-bash-sandbox'
const BASH_TOOL = '@deepseek-ai/dsh-tool-bash'
const PWSH_TOOL = '@deepseek-ai/dsh-tool-pwsh'
const PWSH_EXECUTOR = '@deepseek-ai/dsh-pwsh-sandbox'

/** `sh/bash.exe` of the bloodsh this belongs to. */
export const bashPath = join(here, '..', 'sh', 'bash.exe')

/**
 * What only fails in the sandbox, in small letters as DSH compares it. Git's Bash can't start there at all, so what bloodsh
 * can't do by itself is refused. Told as a denial, the model is offered to ask you for a run without the sandbox.
 */
export const DENIED = ['bloodsh (--strict-nobash)', "couldn't create signal pipe"]

/** How long the sandbox's daemon waits for another command before it ends by itself. */
export const IDLE_MS = '60000'

/**
 * What a command in the sandbox gets. The usual daemon runs outside and could write anywhere, so it has one of its own.
 * One name per executor: its commands reuse the same daemon and its caches instead of starting a new one each time,
 * and it still ends by itself a minute after the last command. And no language, as when you start DSH from Windows
 * and not from Git Bash: the order of one is what only Git's `ls` knows, and that can't start there.
 */
export const boxed = (env = process.env, pipe = `bloodsh-dsh-${randomUUID()}`) => ({ ...Object.fromEntries(Object.keys(env).filter((k) => /^(LANG|LC_\w+)$/i.test(k)).map((k) => [k, ''])), BLOODSH_PIPE: pipe, BLOODSH_IDLE_MS: IDLE_MS, BLOODSH_NOBASH: '1' })

/** DSH's Bash executor with bloodsh as its Bash. */
export function executorFrom(Base, bash = bashPath) {
  for (const name of ['execute', 'confine', 'resolve']) {
    if (typeof Base?.prototype?.[name] !== 'function') throw new Error(`bloodsh: this version of DSH has another shell executor (no ${name})`)
  }
  // One sandbox daemon for this executor: every command in it reaches the same warm bloodsh.
  const pipe = `bloodsh-dsh-${randomUUID()}`
  return class BloodshExecutor extends Base {
    get program() {
      return { dialect: 'bash', executable: bash }
    }

    async execute(spec) {
      // Without a policy DSH would not know what to do either: only its own word for "no sandbox" is one.
      if (spec.sandboxPolicy?.mode === 'danger-full-access') return super.execute(spec)
      return super.execute({ ...spec, env: { ...spec.env, ...boxed({ ...process.env, ...spec.env }, pipe) } })
    }

    async confine(command, policy, signal) {
      const made = await this.ctx.sandbox.confine([bash, '-c', command], policy, signal)
      return { ...made, denialSignatures: [...made.denialSignatures, ...DENIED] }
    }
  }
}

/**
 * Makes each `pwsh` tool the `bash` tool. DSH has a row for it in every profile and every agent preset, and the row says who
 * has a shell at all: that stays as it is, only what the row starts is another. All of them wait for `ctx.shell`, so none
 * has started before this. Returns what undoes it.
 */
export function swapTools(ctx, pwsh, bash) {
  const was = new Map()
  const swap = (fiber) => {
    if (was.has(fiber) || fiber.runtime?.callback !== pwsh.apply) return
    const runner = fiber._runner
    if (typeof runner?.execute !== 'function') throw new Error('bloodsh: this version of DSH starts its tools in another way')
    was.set(fiber, runner.execute)
    runner.execute = function () {
      const config = this.resolveConfig(this.config)
      this._effectiveConfig = config
      return bash.apply(this.ctx, config)
    }
  }
  for (const fiber of ctx.registry.get(pwsh)?.fibers ?? []) swap(fiber)
  const stop = ctx.on('internal/plugin', (fiber) => {
    if (fiber.uid === null) was.delete(fiber)
    else swap(fiber)
  }, { global: true })
  return () => {
    stop()
    for (const [fiber, execute] of was) fiber._runner.execute = execute
    was.clear()
  }
}

/** The time limits and the like that you set for DSH's PowerShell, in its settings or a file. */
export function settingsOf(loader) {
  for (const entry of loader.entries()) if (entry.options.name === PWSH_EXECUTOR) return entry.options.config
}

/** `ls -l` names the owner of a file as Git's `ls` does, which can't start in the sandbox. Run once outside, bloodsh knows it. */
function learnOwner(ctx) {
  const known = join(process.env.LOCALAPPDATA ?? '', 'Temp', 'bloodsh', 'owner.txt')
  if (existsSync(known)) return
  try {
    const quiet = { maxBytes: 4096 }
    ctx.subprocess.spawn({ argv: [bashPath, '-c', 'ls -l index.js'], cwd: here, stdio: { stdin: 'ignore', stdout: quiet, stderr: quiet }, graceMs: 1000, signal: AbortSignal.timeout(20_000) }).done.catch(() => {})
  } catch {
    // Then `ls -l` is refused in the sandbox, as before.
  }
}

export const name = 'bloodsh-shell'
export const inject = ['loader', 'subprocess', 'sandbox', 'sandboxPolicy']

export async function apply(ctx, config) {
  if (process.platform !== 'win32') return
  if (!existsSync(bashPath)) throw new Error(`bloodsh: ${bashPath} is missing. Run bloodsh-setup.exe again, or remove the bloodsh rows from cordis.patch.yml.`)
  const load = async (id) => ctx.loader.unwrapExports(await ctx.loader.import(id))
  const [Base, pwsh, bash] = await Promise.all([EXECUTOR, PWSH_TOOL, BASH_TOOL].map(load))
  for (const tool of [pwsh, bash]) if (typeof tool?.apply !== 'function') throw new Error('bloodsh: this version of DSH has other shell tools')
  const Executor = executorFrom(Base)
  ctx.effect(() => swapTools(ctx, pwsh, bash), 'bloodsh.tools')
  learnOwner(ctx)
  await ctx.plugin(Executor, config ?? settingsOf(ctx.loader) ?? {})
}
