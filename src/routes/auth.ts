import { Router } from 'express'
import {
  type AuthDependencies,
  login,
  registerAccount,
} from '../auth/service.js'
import { parseBody } from '../http/parse.js'
import { loginSchema, registerSchema } from '../http/schemas.js'

/**
 * The public auth routes (spec: registration and login). Nothing here is
 * authenticated; both refuse with the pinned machine-readable bodies and
 * never echo credential material.
 */
export function authRouter(deps: AuthDependencies): Router {
  const router = Router()

  router.post('/auth/register', async (req, res) => {
    const input = parseBody(registerSchema, req.body)
    const account = await registerAccount(deps, input)
    res.status(201).json(account)
  })

  router.post('/auth/login', async (req, res) => {
    const input = parseBody(loginSchema, req.body)
    const issued = await login(deps, input)
    res.status(200).json(issued)
  })

  return router
}
