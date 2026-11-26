import express, { type Express } from 'express'
import helmet from 'helmet'
import { healthBody } from './health.js'

export interface CreateAppOptions {
  /**
   * Reports whether the process is ready to serve traffic. Injected so tests
   * can drive the health contract without sockets or shared state (design D4).
   */
  readiness: () => boolean
}

/**
 * Builds the express application. Callers never start a listener here: tests
 * drive the app in-process through supertest, and `src/server.ts` owns
 * `listen`.
 */
export function createApp({ readiness }: CreateAppOptions): Express {
  const app = express()

  // Baseline security headers without leaking the framework name.
  app.disable('x-powered-by')
  app.use(helmet())

  // Domain routes land under this versioned router; `/health` stays
  // unversioned because orchestrators probe it (design D4).
  const v1 = express.Router()
  app.use('/v1', v1)

  app.get('/health', (_req, res) => {
    const ready = readiness()
    res.status(ready ? 200 : 503).json(healthBody(ready))
  })

  return app
}
