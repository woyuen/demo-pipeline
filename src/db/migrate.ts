import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { DatabaseSync } from 'node:sqlite'
import { fileURLToPath, pathToFileURL } from 'node:url'

export interface RunMigrationsOptions {
  /** Path to the SQLite database file; created when missing. */
  databasePath: string
  /** Directory of `NNNN_name.sql` files; defaults to the repository `migrations/`. */
  migrationsDir?: string
  /** Injected clock; supplies the `applied_at` timestamp (hermetic tests). */
  now?: () => string
  /** Output sink for the run summary; defaults to no output. */
  log?: (line: string) => void
}

export interface MigrationResult {
  /** File names applied by this run, in ascending order. */
  applied: string[]
}

const TRACKING_TABLE = 'schema_migrations'

// Resolves to `<repo>/migrations/` both for the compiled dist/db/migrate.js
// and for the TypeScript source executed by Vitest.
const DEFAULT_MIGRATIONS_DIR = fileURLToPath(
  new URL('../../migrations/', import.meta.url),
)

function trackingTableExists(db: DatabaseSync): boolean {
  const row = db
    .prepare("SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?")
    .get(TRACKING_TABLE)
  return row !== undefined
}

/**
 * Applies the ordered, forward-only SQL migrations that are not recorded in
 * the tracking table yet, each in its own transaction, and records its name
 * with the timestamp supplied by the injected clock (design D7).
 */
export function runMigrations(options: RunMigrationsOptions): MigrationResult {
  const migrationsDir = options.migrationsDir ?? DEFAULT_MIGRATIONS_DIR
  const now = options.now ?? (() => new Date().toISOString())

  const db = new DatabaseSync(options.databasePath)
  try {
    const applied = appliedNames(db)
    const newlyApplied: string[] = []
    for (const file of migrationFiles(migrationsDir)) {
      if (applied.has(file)) {
        continue
      }
      const sql = readFileSync(join(migrationsDir, file), 'utf8')
      db.exec('BEGIN')
      try {
        db.exec(sql)
        db.prepare(
          `INSERT INTO ${TRACKING_TABLE} (name, applied_at) VALUES (?, ?)`,
        ).run(file, now())
        db.exec('COMMIT')
      } catch (error) {
        db.exec('ROLLBACK')
        throw error
      }
      newlyApplied.push(file)
    }

    options.log?.(`${newlyApplied.length} applied`)
    return { applied: newlyApplied }
  } finally {
    db.close()
  }
}

/**
 * The read-only migration check the boot performs (design D7, migration
 * separated from boot by user decision): reports the ordered migration files
 * that the tracking table does not record yet. The boot refuses to serve
 * naming them and pointing at `pnpm db:migrate` — the check never applies
 * anything, and on a fresh database it reads an absent tracking table as
 * "nothing applied" without creating one.
 */
export function pendingMigrations(options: {
  databasePath: string
  migrationsDir?: string
}): string[] {
  const migrationsDir = options.migrationsDir ?? DEFAULT_MIGRATIONS_DIR

  const db = new DatabaseSync(options.databasePath)
  try {
    const applied = appliedNames(db)
    return migrationFiles(migrationsDir).filter((file) => !applied.has(file))
  } finally {
    db.close()
  }
}

/** The migration names the tracking table records; none when it is absent. */
function appliedNames(db: DatabaseSync): Set<string> {
  const applied = new Set<string>()
  if (trackingTableExists(db)) {
    const rows = db
      .prepare(`SELECT name FROM ${TRACKING_TABLE}`)
      .all() as Array<{
      name: string
    }>
    for (const row of rows) {
      applied.add(row.name)
    }
  }
  return applied
}

/** The `NNNN_name.sql` files of a directory, ascending. */
function migrationFiles(migrationsDir: string): string[] {
  return readdirSync(migrationsDir)
    .filter((file) => file.endsWith('.sql'))
    .sort()
}

// Runs only when executed directly as dist/db/migrate.js (pnpm db:migrate);
// importing the module stays side-effect free for tests.
const invokedDirectly =
  process.argv[1] !== undefined &&
  import.meta.url === pathToFileURL(process.argv[1]).href

if (invokedDirectly) {
  const databasePath = process.env.DATABASE_PATH
  if (databasePath === undefined || databasePath === '') {
    console.error(
      'DATABASE_PATH is required (path to the SQLite database file)',
    )
    process.exit(1)
  }
  const result = await runMigrations({ databasePath })
  console.log(`${result.applied.length} applied`)
}
