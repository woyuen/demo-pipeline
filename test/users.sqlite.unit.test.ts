import { mkdirSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import type { DatabaseSync } from 'node:sqlite'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { openSqlite } from '../src/data/connection.js'
import { SqliteNoteRepository } from '../src/data/notes/sqlite.js'
import { SqliteUserRepository } from '../src/data/users/sqlite.js'
import { runMigrations } from '../src/db/migrate.js'

describe('SqliteUserRepository (ephemeral on-disk SQLite per test)', () => {
  let workDir: string
  let database: DatabaseSync
  let users: SqliteUserRepository
  let notes: SqliteNoteRepository

  beforeEach(() => {
    workDir = join(tmpdir(), `demo-pipeline-users-test-${process.pid}`)
    rmSync(workDir, { recursive: true, force: true })
    mkdirSync(workDir, { recursive: true })
    const databasePath = join(workDir, 'test.db')
    runMigrations({ databasePath })
    database = openSqlite(databasePath)
    users = new SqliteUserRepository(database)
    notes = new SqliteNoteRepository(database)
  })

  afterEach(() => {
    database.close()
    rmSync(workDir, { recursive: true, force: true })
  })

  it('creates a user and finds it by email with its hash and role', () => {
    const created = users.createUser({
      email: 'alice@example.test',
      passwordHash: '$argon2id$v=19$m=65536,t=3,p=1$c2FsdA$hash',
      role: 'user',
    })
    expect(created.email).toBe('alice@example.test')
    expect(created.role).toBe('user')

    const found = users.findUserByEmail('alice@example.test')
    expect(found?.id).toBe(created.id)
    expect(found?.email).toBe('alice@example.test')
    expect(found?.passwordHash).toBe(
      '$argon2id$v=19$m=65536,t=3,p=1$c2FsdA$hash',
    )
    expect(found?.role).toBe('user')
  })

  it('finds a user by id', () => {
    const created = users.createUser({
      email: 'admin@example.test',
      passwordHash: '$2b$12$abcdefghijklmnopqrstuv',
      role: 'admin',
    })
    const found = users.findUserById(created.id)
    expect(found?.email).toBe('admin@example.test')
    expect(found?.role).toBe('admin')
  })

  it('resolves nothing for an unknown email or id', () => {
    expect(users.findUserByEmail('nobody@example.test')).toBeUndefined()
    expect(users.findUserById(999_999)).toBeUndefined()
  })

  it('replaces a user’s stored password hash (the login rehash persistence)', () => {
    const created = users.createUser({
      email: 'alice@example.test',
      passwordHash: '$argon2id$v=19$m=65536,t=3,p=1$c2FsdA$hash',
      role: 'user',
    })
    users.updateUserPasswordHash(created.id, '$2b$12$abcdefghijklmnopqrstuv')
    expect(users.findUserByEmail('alice@example.test')?.passwordHash).toBe(
      '$2b$12$abcdefghijklmnopqrstuv',
    )
  })

  it('deletes a user and cascades their notes with them', () => {
    const owner = users.createUser({
      email: 'owner@example.test',
      passwordHash: '$2b$12$abcdefghijklmnopqrstuv',
      role: 'user',
    })
    // The note lives in the other entity's repository, on the same connection:
    // the cascade is the users foreign key's doing, not the service's.
    const note = notes.createNote({
      ownerId: owner.id,
      content: 'cascade me',
    })
    expect(users.deleteUser(owner.id)).toBe(true)
    expect(users.findUserById(owner.id)).toBeUndefined()
    expect(notes.findNoteForOwner(note.id, owner.id)).toBeUndefined()
    expect(users.deleteUser(owner.id)).toBe(false)
  })
})
