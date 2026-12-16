import { mkdirSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import type { DatabaseSync } from 'node:sqlite'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { openSqlite } from '../src/data/connection.js'
import { SqliteNoteRepository } from '../src/data/notes/sqlite.js'
import { SqliteUserRepository } from '../src/data/users/sqlite.js'
import { runMigrations } from '../src/db/migrate.js'

const INJECTION_PAYLOAD =
  "'; DROP TABLE notes; -- SELECT * FROM users WHERE '1'='1"

describe('SqliteNoteRepository (ephemeral on-disk SQLite per test)', () => {
  let workDir: string
  let database: DatabaseSync
  let users: SqliteUserRepository
  let notes: SqliteNoteRepository

  beforeEach(() => {
    workDir = join(tmpdir(), `demo-pipeline-notes-test-${process.pid}`)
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

  it('creates a note owned by its account', () => {
    const owner = users.createUser({
      email: 'owner@example.test',
      passwordHash: '$2b$12$abcdefghijklmnopqrstuv',
      role: 'user',
    })
    const note = notes.createNote({
      ownerId: owner.id,
      content: 'first note',
    })
    expect(note.ownerId).toBe(owner.id)
    expect(note.content).toBe('first note')
    expect(note.id).toBeGreaterThan(0)
  })

  it('lists only a given owner’s notes', () => {
    const alice = users.createUser({
      email: 'alice@example.test',
      passwordHash: '$2b$12$abcdefghijklmnopqrstuv',
      role: 'user',
    })
    const bob = users.createUser({
      email: 'bob@example.test',
      passwordHash: '$2b$12$abcdefghijklmnopqrstuv',
      role: 'user',
    })
    notes.createNote({ ownerId: alice.id, content: 'alice 1' })
    notes.createNote({ ownerId: bob.id, content: 'bob 1' })
    notes.createNote({ ownerId: alice.id, content: 'alice 2' })

    const aliceNotes = notes.listNotesByOwner(alice.id)
    expect(aliceNotes.map((note) => note.content)).toEqual([
      'alice 1',
      'alice 2',
    ])
    expect(aliceNotes.every((note) => note.ownerId === alice.id)).toBe(true)
  })

  it('reads a note by id for the owner', () => {
    const owner = users.createUser({
      email: 'owner@example.test',
      passwordHash: '$2b$12$abcdefghijklmnopqrstuv',
      role: 'user',
    })
    const note = notes.createNote({
      ownerId: owner.id,
      content: 'readable',
    })
    expect(notes.findNoteForOwner(note.id, owner.id)?.content).toBe('readable')
  })

  it('replaces content by id for the owner', () => {
    const owner = users.createUser({
      email: 'owner@example.test',
      passwordHash: '$2b$12$abcdefghijklmnopqrstuv',
      role: 'user',
    })
    const note = notes.createNote({
      ownerId: owner.id,
      content: 'before',
    })
    const updated = notes.updateNoteForOwner(note.id, owner.id, 'after')
    expect(updated?.content).toBe('after')
    expect(notes.findNoteForOwner(note.id, owner.id)?.content).toBe('after')
  })

  it('deletes a note by id for the owner', () => {
    const owner = users.createUser({
      email: 'owner@example.test',
      passwordHash: '$2b$12$abcdefghijklmnopqrstuv',
      role: 'user',
    })
    const note = notes.createNote({
      ownerId: owner.id,
      content: 'doomed',
    })
    expect(notes.deleteNoteForOwner(note.id, owner.id)).toBe(true)
    expect(notes.findNoteForOwner(note.id, owner.id)).toBeUndefined()
  })

  it('stores a SQL injection payload and returns it verbatim', () => {
    const owner = users.createUser({
      email: 'owner@example.test',
      passwordHash: '$2b$12$abcdefghijklmnopqrstuv',
      role: 'user',
    })
    const note = notes.createNote({
      ownerId: owner.id,
      content: INJECTION_PAYLOAD,
    })
    expect(notes.findNoteForOwner(note.id, owner.id)?.content).toBe(
      INJECTION_PAYLOAD,
    )
  })

  it('resolves nothing for every operation under a foreign owner', () => {
    const alice = users.createUser({
      email: 'alice@example.test',
      passwordHash: '$2b$12$abcdefghijklmnopqrstuv',
      role: 'user',
    })
    const bob = users.createUser({
      email: 'bob@example.test',
      passwordHash: '$2b$12$abcdefghijklmnopqrstuv',
      role: 'user',
    })
    const note = notes.createNote({
      ownerId: alice.id,
      content: 'private',
    })

    expect(notes.findNoteForOwner(note.id, bob.id)).toBeUndefined()
    expect(notes.updateNoteForOwner(note.id, bob.id, 'defaced')).toBeUndefined()
    expect(notes.findNoteForOwner(note.id, alice.id)?.content).toBe('private')
    expect(notes.deleteNoteForOwner(note.id, bob.id)).toBe(false)
    expect(notes.findNoteForOwner(note.id, alice.id)?.content).toBe('private')
    expect(notes.listNotesByOwner(bob.id)).toEqual([])
  })
})
