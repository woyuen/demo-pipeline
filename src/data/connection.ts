import { DatabaseSync } from 'node:sqlite'

/**
 * Opens the SQLite connection the repositories share. One connection per
 * composition — one transaction scope, one cascade scope — and foreign keys
 * are enabled per connection (design D7), so the notes' owner cascade is
 * active on every connection this application opens.
 */
export function openSqlite(databasePath: string): DatabaseSync {
  const db = new DatabaseSync(databasePath)
  db.exec('PRAGMA foreign_keys = ON')
  return db
}
