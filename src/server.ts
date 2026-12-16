import { createApp } from './app.js'
import { PasswordHasher } from './auth/hasher.js'
import { TokenService } from './auth/token.js'
import {
  type BootConfig,
  type BootEnvironment,
  validateBootEnvironment,
} from './boot.js'
import { openSqlite } from './data/connection.js'
import { SqliteNoteRepository } from './data/notes/sqlite.js'
import { SqliteUserRepository } from './data/users/sqlite.js'
import { pendingMigrations } from './db/migrate.js'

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

// Fail-closed boot validation (design D6): the process refuses to start
// naming each missing or weak input, before any route is served.
const environment: BootEnvironment = {
  TOKEN_SECRET: process.env.TOKEN_SECRET,
  HASH_ALGORITHM: process.env.HASH_ALGORITHM,
  DATABASE_PATH: process.env.DATABASE_PATH,
}
let config: BootConfig
try {
  config = validateBootEnvironment(environment)
} catch (error) {
  console.error((error as Error).message)
  process.exit(1)
}

// Migration is explicit, never part of the boot (user decision): the check
// below is read-only and refuses to serve naming the pending files — the
// database is brought current with `pnpm db:migrate` before the server runs.
const pending = pendingMigrations({ databasePath: config.databasePath })
if (pending.length > 0) {
  console.error(
    `database schema is behind: ${pending.join(', ')} not applied — run pnpm db:migrate first`,
  )
  process.exit(1)
}

// One shared connection; each entity gets its own repository over it.
const db = openSqlite(config.databasePath)
const users = new SqliteUserRepository(db)
const notes = new SqliteNoteRepository(db)
const hasher = new PasswordHasher({ algorithm: config.hashAlgorithm })
const tokens = new TokenService({
  secret: config.tokenSecret,
  clock: { now: () => Math.floor(Date.now() / 1000) },
})

// The database is migrated before the listener opens; readiness follows.
const ready = (): boolean => true

const app = createApp({ readiness: ready, users, notes, hasher, tokens })

app.listen(port, () => {
  console.log(`demo-pipeline listening on port ${port} (NODE_ENV=${nodeEnv})`)
})
