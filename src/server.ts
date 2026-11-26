import { createApp } from './app.js'

const DEFAULT_PORT = 3000

const portEnv = process.env.PORT ?? ''
const port = portEnv === '' ? DEFAULT_PORT : Number.parseInt(portEnv, 10)
if (!Number.isInteger(port) || port < 0 || port > 65535) {
  console.error(`Invalid PORT value: ${JSON.stringify(portEnv)}`)
  process.exit(1)
}

// Runtime configuration is read from the environment at start; `NODE_ENV` is
// echoed for logging and never given a usable secret default.
const nodeEnv = process.env.NODE_ENV ?? 'development'

// The process has no external dependencies yet; the database change replaces
// this with a migrations-backed readiness check.
const ready = (): boolean => true

const app = createApp({ readiness: ready })

app.listen(port, () => {
  console.log(`demo-pipeline listening on port ${port} (NODE_ENV=${nodeEnv})`)
})
