import { Router } from 'express'
import type { TokenService } from '../auth/token.js'
import type { NoteRepository } from '../data/notes/repository.js'
import { ApiError } from '../http/errors.js'
import { parseBody } from '../http/parse.js'
import { noteSchema } from '../http/schemas.js'
import { accountId, requireAuth } from '../middleware/auth.js'

/**
 * The notes routes (spec delta). Everything here is authenticated; every
 * handler resolves ownership from the token's account only — the query
 * filters by the owner, so a leak would require the query to lie (design D5).
 * A foreign owner's attempt is 404, byte-identical to a nonexistent id.
 */
export interface NotesDependencies {
  notes: NoteRepository
  tokens: TokenService
}

export function notesRouter({ notes, tokens }: NotesDependencies): Router {
  const router = Router()

  router.post('/notes', requireAuth(tokens), (req, res) => {
    const input = parseBody(noteSchema, req.body)
    const note = notes.createNote({
      ownerId: accountId(req),
      content: input.content,
    })
    res.status(201).json({ id: note.id, content: note.content })
  })

  router.get('/notes', requireAuth(tokens), (req, res) => {
    const found = notes.listNotesByOwner(accountId(req))
    // The owner is implied by the caller; the response carries id and content.
    res
      .status(200)
      .json(found.map((note) => ({ id: note.id, content: note.content })))
  })

  router.get('/notes/:id', requireAuth(tokens), (req, res) => {
    const note = notes.findNoteForOwner(Number(req.params.id), accountId(req))
    if (note === undefined) {
      throw ApiError.notFound()
    }
    res.status(200).json({ id: note.id, content: note.content })
  })

  router.put('/notes/:id', requireAuth(tokens), (req, res) => {
    const input = parseBody(noteSchema, req.body)
    const note = notes.updateNoteForOwner(
      Number(req.params.id),
      accountId(req),
      input.content,
    )
    if (note === undefined) {
      throw ApiError.notFound()
    }
    res.status(200).json({ id: note.id, content: note.content })
  })

  router.delete('/notes/:id', requireAuth(tokens), (req, res) => {
    const deleted = notes.deleteNoteForOwner(
      Number(req.params.id),
      accountId(req),
    )
    if (!deleted) {
      throw ApiError.notFound()
    }
    res.status(204).end()
  })

  // No partial update route: PATCH and every other method on a note id is the
  // pinned 405 (express matched the specific routes above first); the error
  // middleware renders it.
  router.all('/notes/:id', () => {
    throw ApiError.methodNotAllowed()
  })

  return router
}
