import { pathToFileURL } from 'node:url'

export interface RunHealthcheckOptions {
  /** Port to probe; wins over `env.PORT` when set. */
  port?: number
  /** Environment to read `PORT` from; defaults to an empty environment. */
  env?: Record<string, string | undefined>
  /** HTTP transport; defaults to the global `fetch`. */
  fetchImpl?: (url: string) => Promise<{ status: number }>
  /** Output sink for status text; defaults to the console. */
  out?: (line: string) => void
}

const DEFAULT_PORT = 3000

function resolvePort(options: RunHealthcheckOptions): number | undefined {
  if (options.port !== undefined) {
    return options.port >= 0 && options.port <= 65535 ? options.port : undefined
  }
  const raw = options.env?.PORT
  if (raw === undefined || raw === '') {
    return DEFAULT_PORT
  }
  const parsed = Number.parseInt(raw, 10)
  if (!Number.isInteger(parsed) || parsed < 0 || parsed > 65535) {
    return undefined
  }
  return parsed
}

/**
 * Probes `GET /health` once and returns the process exit code: 0 only on HTTP
 * 200, non-zero on any other response or on connection failure. Status text is
 * printed through `out`; no environment value is ever echoed (design D6).
 */
export async function runHealthcheck(
  options: RunHealthcheckOptions = {},
): Promise<number> {
  const out = options.out ?? ((line: string) => console.log(line))
  const doFetch =
    options.fetchImpl ??
    ((url: string) => fetch(url).then((res) => ({ status: res.status })))

  const port = resolvePort(options)
  if (port === undefined) {
    out('health: invalid configuration')
    return 1
  }

  try {
    const response = await doFetch(`http://127.0.0.1:${port}/health`)
    if (response.status === 200) {
      out('health: ok')
      return 0
    }
    out('health: unavailable')
    return 1
  } catch {
    out('health: unreachable')
    return 1
  }
}

// Runs only when executed directly as dist/healthcheck.js (the container
// health check); importing the module stays side-effect free for tests.
const invokedDirectly =
  process.argv[1] !== undefined &&
  import.meta.url === pathToFileURL(process.argv[1]).href

if (invokedDirectly) {
  process.exitCode = await runHealthcheck({
    env: process.env,
  })
}
