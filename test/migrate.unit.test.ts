import { copyFileSync, mkdirSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { runMigrations } from '../src/db/migrate.js'

const FIXED_TIMESTAMP = '2026-11-26T12:00:00.000Z'
const REPO_MIGRATIONS = join(import.meta.dirname, '..', 'migrations')
const FIXED_CLOCK = (): string => FIXED_TIMESTAMP

describe('runMigrations', () => {
  let workDir: string
  let databasePath: string

  beforeEach(() => {
    workDir = join(tmpdir(), `demo-pipeline-migrate-test-${process.pid}`)
    rmSync(workDir, { recursive: true, force: true })
    mkdirSync(workDir, { recursive: true })
    databasePath = join(workDir, 'test.db')
  })

  afterEach(() => {
    rmSync(workDir, { recursive: true, force: true })
  })

  it('applies 0001_init on a fresh database and records it once', async () => {
    const result = await runMigrations({
      databasePath,
      now: FIXED_CLOCK,
    })
    expect(result.applied).toEqual(['0001_init.sql'])

    const rows = await readRows(databasePath)
    expect(rows).toEqual([
      { name: '0001_init.sql', applied_at: FIXED_TIMESTAMP },
    ])
  })

  it('applies nothing on a second run', async () => {
    await runMigrations({ databasePath, now: FIXED_CLOCK })
    const second = await runMigrations({ databasePath, now: FIXED_CLOCK })
    expect(second.applied).toEqual([])

    const rows = await readRows(databasePath)
    expect(rows).toEqual([
      { name: '0001_init.sql', applied_at: FIXED_TIMESTAMP },
    ])
  })

  it('applies a new higher-prefix migration alone', async () => {
    const migrationsDir = join(workDir, 'migrations')
    mkdirSync(migrationsDir)
    copyFileSync(
      join(REPO_MIGRATIONS, '0001_init.sql'),
      join(migrationsDir, '0001_init.sql'),
    )

    const first = await runMigrations({
      databasePath,
      migrationsDir,
      now: FIXED_CLOCK,
    })
    expect(first.applied).toEqual(['0001_init.sql'])

    writeFileSync(
      join(migrationsDir, '0002_add_widget.sql'),
      'CREATE TABLE widgets (id INTEGER PRIMARY KEY);\n',
    )
    const second = await runMigrations({
      databasePath,
      migrationsDir,
      now: FIXED_CLOCK,
    })
    expect(second.applied).toEqual(['0002_add_widget.sql'])

    const rows = await readRows(databasePath)
    expect(rows.map((row) => row.name)).toEqual([
      '0001_init.sql',
      '0002_add_widget.sql',
    ])
    expect(rows[0]?.applied_at).toBe(FIXED_TIMESTAMP)
    expect(rows[1]?.applied_at).toBe(FIXED_TIMESTAMP)
  })
})

/** Reads the tracking table through the same driver the runner uses. */
async function readRows(
  databasePath: string,
): Promise<Array<{ name: string; applied_at: string }>> {
  const { DatabaseSync } = await import('node:sqlite')
  const db = new DatabaseSync(databasePath)
  try {
    return db
      .prepare('SELECT name, applied_at FROM schema_migrations ORDER BY name')
      .all() as Array<{
      name: string
      applied_at: string
    }>
  } finally {
    db.close()
  }
}
