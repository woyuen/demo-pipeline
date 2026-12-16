import type { NextFunction, Request, Response } from 'express'
import type { TokenService } from '../auth/token.js'
import { ApiError } from '../http/errors.js'

/** The authenticated account id, set by `requireAuth`. */
declare global {
  namespace Express {
    interface Request {
      accountId?: number
    }
  }
}

/**
 * The bearer-token middleware: the token's account is the only owner source
 * (design D5). Every rejection is the pinned 401, whatever the cause —
 * missing header, expired token, foreign algorithm, wrong secret.
 */
export function requireAuth(tokens: TokenService) {
  return (req: Request, _res: Response, next: NextFunction): void => {
    const header = req.headers.authorization ?? ''
    const [scheme, token] = header.split(' ')
    const subject =
      scheme === 'Bearer' && token !== undefined && token !== ''
        ? tokens.verify(token)
        : undefined
    if (subject === undefined) {
      throw ApiError.unauthenticated()
    }
    req.accountId = subject.accountId
    next()
  }
}

/**
 * The owner source for handlers, typed past the optional augmentation; the
 * middleware guarantees it, and the refusal keeps the types honest.
 */
export function accountId(req: Request): number {
  const id = req.accountId
  if (id === undefined) {
    throw ApiError.unauthenticated()
  }
  return id
}
