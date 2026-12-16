import express, { type Express } from 'express'
import helmet from 'helmet'
import type { PasswordHasher } from './auth/hasher.js'
import type { TokenService } from './auth/token.js'
import type { NoteRepository } from './data/notes/repository.js'
import type { UserRepository } from './data/users/repository.js'
import { healthBody } from './health.js'
import { ApiError, errorBody } from './http/errors.js'
import { adminRouter } from './routes/admin.js'
import { authRouter } from './routes/auth.js'
import { notesRouter } from './routes/notes.js'

export interface CreateAppOptions {
  /**
   * Reports whether the process is ready to serve traffic. Injected so tests
   * can drive the health contract without sockets or shared state.
   */
  readiness: () => boolean
  /** The user entity's data access boundary (design D1, D7). */
  users: UserRepository
  /** The note entity's data access boundary (design D1, D7). */
  notes: NoteRepository
  /** The active password hasher (design D2). */
  hasher: PasswordHasher
  /** The one-hour token signer/verifier (design D3). */
  tokens: TokenService
  /** The log sink; defaults to `console.log` (the hygiene tests capture it). */
  log?: (line: string) => void
}

/**
 * Builds the express application. Callers never start a listener here: tests
 * drive the app in-process through supertest, and `src/server.ts` owns
 * `listen`. Everything the domain needs from the world is injected through
 * the options (design D1).
 */
export function createApp({
  readiness,
  users,
  notes,
  hasher,
  tokens,
  log = (line) => console.log(line),
}: CreateAppOptions): Express {
  const app = express()

  // Baseline security headers without leaking the framework name.
  app.disable('x-powered-by')
  app.use(helmet())
  app.use(express.json())

  // One request line per request: method, path, status — never a body or a
  // query string, so credential material cannot reach a log line. The path is
  // captured at request entry (`req.originalUrl` is fixed by then): the
  // mounted router rewrites `req.url`, so a `finish`-time read would log
  // different paths for success and error responses.
  app.use((req, res, next) => {
    const requestLine = `${req.method} ${req.originalUrl.split('?')[0]}`
    res.on('finish', () => {
      log(`${requestLine} ${res.statusCode}`)
    })
    next()
  })

  // Domain routes land under this versioned router (design D8); `/health`
  // stays unversioned because orchestrators probe it.
  const v1 = express.Router()
  v1.use(authRouter({ users, hasher, tokens }))
  v1.use(notesRouter({ notes, tokens }))
  v1.use(adminRouter({ users, tokens }))
  // The catch-all refuses with the pinned 404; the error middleware below is
  // the single place that renders an ApiError.
  v1.use(() => {
    throw ApiError.notFound()
  })
  app.use('/v1', v1)

  app.get('/health', (_req, res) => {
    const ready = readiness()
    res.status(ready ? 200 : 503).json(healthBody(ready))
  })

  // Every error answers with the pinned machine-readable body; unexpected
  // errors are logged by name only, never with a payload.
  app.use(
    (
      error: unknown,
      _req: express.Request,
      res: express.Response,
      _next: express.NextFunction,
    ) => {
      if (error instanceof ApiError) {
        res.status(error.status).json(errorBody(error))
        return
      }
      const name = error instanceof Error ? error.name : 'unknown error'
      log(`error: ${name}`)
      res
        .status(500)
        .json({ error: { code: 'INTERNAL_ERROR', message: 'internal error' } })
    },
  )

  return app
}
