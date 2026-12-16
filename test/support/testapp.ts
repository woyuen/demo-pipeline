import { mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import type { DatabaseSync } from 'node:sqlite'
import type { Express } from 'express'
import { createApp } from '../../src/app.js'
import { PasswordHasher } from '../../src/auth/hasher.js'
import { TokenService } from '../../src/auth/token.js'
import { openSqlite } from '../../src/data/connection.js'
import { SqliteNoteRepository } from '../../src/data/notes/sqlite.js'
import { SqliteUserRepository } from '../../src/data/users/sqlite.js'
import { runMigrations } from '../../src/db/migrate.js'

/**
 * Builds the app the way the tests need it: an ephemeral on-disk SQLite per
 * test, cheap injected hashing parameters, an injected secret and clock, and a
 * captured log sink. No network, no wall clock, no shared state.
 */
export interface TestApp {
  app: Express
  users: SqliteUserRepository
  notes: SqliteNoteRepository
  hasher: PasswordHasher
  tokens: TokenService
  /** The injected clock; `set` advances it for expiry scenarios. */
  clock: { now: () => number; set: (seconds: number) => void }
  /** Every log line the app emitted, captured for the hygiene scenarios. */
  log: string[]
  database: DatabaseSync
  databasePath: string
  cleanup: () => void
}

const FIXED_NOW = 1_800_000_000
export const TEST_TOKEN_SECRET = 'test-secret-material-32-chars-xxxxxxx'

export function createTestApp(
  options: { readiness?: () => boolean } = {},
): TestApp {
  const workDir = mkdtempSync(join(tmpdir(), 'demo-pipeline-app-'))
  const databasePath = join(workDir, 'test.db')
  runMigrations({ databasePath })
  const database = openSqlite(databasePath)
  const users = new SqliteUserRepository(database)
  const notes = new SqliteNoteRepository(database)

  const hasher = new PasswordHasher({
    algorithm: 'argon2id',
    argon2: { memoryCost: 32, timeCost: 1, parallelism: 1 },
    bcrypt: { cost: 4 },
  })

  let now = FIXED_NOW
  const clock = {
    now: () => now,
    set: (seconds: number) => {
      now = seconds
    },
  }
  const tokens = new TokenService({ secret: TEST_TOKEN_SECRET, clock })

  const log: string[] = []
  const app = createApp({
    readiness: options.readiness ?? (() => true),
    users,
    notes,
    hasher,
    tokens,
    log: (line) => log.push(line),
  })

  return {
    app,
    users,
    notes,
    hasher,
    tokens,
    clock,
    log,
    database,
    databasePath,
    cleanup: () => {
      database.close()
      rmSync(workDir, { recursive: true, force: true })
    },
  }
}
