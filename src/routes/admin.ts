import { Router } from 'express'
import type { TokenService } from '../auth/token.js'
import type { UserRepository } from '../data/users/repository.js'
import { ApiError } from '../http/errors.js'
import { accountId, requireAuth } from '../middleware/auth.js'

/**
 * The admin route (spec delta): user deletion, admin-only, never for the
 * admin's own account (the lockout guard). The deleted user's notes cascade
 * through the database's foreign key (design D7). The role refusal is
 * explicit 403 — the caller's identity is not the secret; cross-role access
 * may confirm the route exists.
 */
export interface AdminDependencies {
  users: UserRepository
  tokens: TokenService
}

export function adminRouter({ users, tokens }: AdminDependencies): Router {
  const router = Router()

  router.delete('/admin/users/:id', requireAuth(tokens), (req, res) => {
    const caller = users.findUserById(accountId(req))
    if (caller?.role !== 'admin') {
      throw ApiError.forbidden('admin role required')
    }
    const targetId = Number(req.params.id)
    if (targetId === caller.id) {
      throw ApiError.forbidden('an admin cannot delete their own account')
    }
    if (!users.deleteUser(targetId)) {
      throw ApiError.notFound()
    }
    res.status(204).end()
  })

  return router
}
