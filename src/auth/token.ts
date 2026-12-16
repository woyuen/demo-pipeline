import type { SignOptions } from 'jsonwebtoken'
import jwt from 'jsonwebtoken'

/**
 * The one-hour HMAC-SHA-256 token (design D3): the algorithm is pinned at both
 * sign and verify — any other header algorithm fails verification, closing the
 * alg-confusion attack — and the one-hour expiry is the documented
 * compensatory control for the absent refresh/revocation. The secret and the
 * clock are injected: tests assert expiry deterministically, never against the
 * wall clock.
 */
export const TOKEN_LIFETIME_SECONDS = 3600

/** The token service's view of time; injected so tests stay hermetic. */
export interface TokenClock {
  /** Current time as epoch seconds. */
  now(): number
}

export interface TokenServiceOptions {
  secret: string
  clock: TokenClock
}

/** What a verified token resolves to. */
export interface TokenSubject {
  accountId: number
}

const SIGN_OPTIONS: SignOptions = {
  algorithm: 'HS256',
  expiresIn: TOKEN_LIFETIME_SECONDS,
}

export class TokenService {
  private readonly secret: string
  private readonly clock: TokenClock

  constructor({ secret, clock }: TokenServiceOptions) {
    this.secret = secret
    this.clock = clock
  }

  /** Signs the account's token with the pinned algorithm and one-hour expiry. */
  sign(accountId: number): string {
    return jwt.sign(
      { sub: String(accountId), iat: this.clock.now() },
      this.secret,
      SIGN_OPTIONS,
    )
  }

  /**
   * Verifies a token under the pinned algorithm and secret, honoring the
   * injected clock for expiry. Returns the subject only for a valid,
   * unexpired HMAC-SHA-256 token; undefined for every rejection.
   */
  verify(token: string): TokenSubject | undefined {
    try {
      const payload = jwt.verify(token, this.secret, {
        algorithms: ['HS256'],
        clockTimestamp: this.clock.now(),
      })
      if (typeof payload === 'string') {
        return undefined
      }
      const subject = Number(payload.sub)
      return Number.isInteger(subject) ? { accountId: subject } : undefined
    } catch {
      // Signature mismatch, foreign algorithm, expiry, malformed token:
      // every rejection is the caller's 401, indistinguishable.
      return undefined
    }
  }
}
