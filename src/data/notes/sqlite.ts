import type { DatabaseSync, StatementSync } from 'node:sqlite'
import type {
  CreateNoteInput,
  NoteRecord,
  NoteRepository,
} from './repository.js'

/**
 * SQLite data access for the note entity, over the connection opened by
 * `openSqlite` (design D7). Every statement is a parameterized handle prepared
 * once — payload content is never assembled into SQL.
 */
export class SqliteNoteRepository implements NoteRepository {
  private readonly insertNote: StatementSync
  private readonly selectNotesByOwner: StatementSync
  private readonly selectNoteForOwner: StatementSync
  private readonly updateNoteForOwnerStmt: StatementSync
  private readonly deleteNoteForOwnerStmt: StatementSync

  constructor(db: DatabaseSync) {
    this.insertNote = db.prepare(
      'INSERT INTO notes (owner_id, content) VALUES (?, ?)',
    )
    this.selectNotesByOwner = db.prepare(
      'SELECT id, owner_id AS ownerId, content FROM notes WHERE owner_id = ? ORDER BY id',
    )
    this.selectNoteForOwner = db.prepare(
      'SELECT id, owner_id AS ownerId, content FROM notes WHERE id = ? AND owner_id = ?',
    )
    this.updateNoteForOwnerStmt = db.prepare(
      'UPDATE notes SET content = ? WHERE id = ? AND owner_id = ?',
    )
    this.deleteNoteForOwnerStmt = db.prepare(
      'DELETE FROM notes WHERE id = ? AND owner_id = ?',
    )
  }

  createNote(input: CreateNoteInput): NoteRecord {
    const { lastInsertRowid } = this.insertNote.run(
      input.ownerId,
      input.content,
    )
    return {
      id: Number(lastInsertRowid),
      ownerId: input.ownerId,
      content: input.content,
    }
  }

  listNotesByOwner(ownerId: number): NoteRecord[] {
    return (this.selectNotesByOwner.all(ownerId) as unknown[]).map(asNote)
  }

  findNoteForOwner(id: number, ownerId: number): NoteRecord | undefined {
    const row = this.selectNoteForOwner.get(id, ownerId)
    return row === undefined ? undefined : asNote(row)
  }

  updateNoteForOwner(
    id: number,
    ownerId: number,
    content: string,
  ): NoteRecord | undefined {
    const { changes } = this.updateNoteForOwnerStmt.run(content, id, ownerId)
    return changes === 0 ? undefined : this.findNoteForOwner(id, ownerId)
  }

  deleteNoteForOwner(id: number, ownerId: number): boolean {
    const { changes } = this.deleteNoteForOwnerStmt.run(id, ownerId)
    return changes > 0
  }
}

/** Maps a raw note row onto the camelCase record. */
function asNote(row: unknown): NoteRecord {
  const record = row as Record<string, unknown>
  return {
    id: Number(record.id),
    ownerId: Number(record.ownerId),
    content: String(record.content),
  }
}
