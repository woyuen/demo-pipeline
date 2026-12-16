/**
 * The note entity's data access boundary (design D1, D7): one repository per
 * entity, so each one stays small enough to read at a glance. Services consume
 * this interface; the SQLite implementation lives beside it.
 *
 * Every operation that resolves a note by id takes the owner alongside it and
 * resolves to nothing on a mismatch: ownership is part of the query, not a
 * check after the fetch (design D5).
 */

export interface NoteRecord {
  id: number
  ownerId: number
  content: string
}

export interface CreateNoteInput {
  ownerId: number
  content: string
}

export interface NoteRepository {
  /** Persists a note owned by the given account and returns it. */
  createNote(input: CreateNoteInput): NoteRecord
  /** Lists exactly the given owner's notes, oldest first. */
  listNotesByOwner(ownerId: number): NoteRecord[]
  /** Resolves the note only when it belongs to the given owner. */
  findNoteForOwner(id: number, ownerId: number): NoteRecord | undefined
  /** Replaces the content only when the note belongs to the given owner. */
  updateNoteForOwner(
    id: number,
    ownerId: number,
    content: string,
  ): NoteRecord | undefined
  /** Deletes the note only when it belongs to the given owner. */
  deleteNoteForOwner(id: number, ownerId: number): boolean
}
