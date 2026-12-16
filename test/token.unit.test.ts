import { describe, expect, it } from 'vitest'
import { type TokenClock, TokenService } from '../src/auth/token.js'

const SECRET = 'x'.repeat(32)
const OTHER_SECRET = 'y'.repeat(32)
const ISSUED_AT = 1_800_000_000 // fixed epoch seconds, no wall-clock (hermetic)
const ACCOUNT_ID = 42

const clock: TokenClock = { now: () => ISSUED_AT }

describe('TokenService', () => {
  it('round-trips a signed token back to its account', () => {
    const tokens = new TokenService({ secret: SECRET, clock })
    const token = tokens.sign(ACCOUNT_ID)
    expect(tokens.verify(token)).toEqual({ accountId: ACCOUNT_ID })
  })

  it('expires exactly one hour after issue: valid just before, rejected at and past the boundary', () => {
    const tokens = new TokenService({ secret: SECRET, clock })
    const token = tokens.sign(ACCOUNT_ID)

    const justBefore = new TokenService({
      secret: SECRET,
      clock: { now: () => ISSUED_AT + 3599 },
    })
    expect(justBefore.verify(token)).toEqual({ accountId: ACCOUNT_ID })

    // One hour or more after issue, verification fails (spec delta).
    const atBoundary = new TokenService({
      secret: SECRET,
      clock: { now: () => ISSUED_AT + 3600 },
    })
    expect(atBoundary.verify(token)).toBeUndefined()

    const pastBoundary = new TokenService({
      secret: SECRET,
      clock: { now: () => ISSUED_AT + 3601 },
    })
    expect(pastBoundary.verify(token)).toBeUndefined()
  })

  it('rejects a token whose header names a foreign algorithm', () => {
    const tokens = new TokenService({ secret: SECRET, clock })
    // Same shape, same secret, but the header names RS256 — the alg-confusion
    // attack; the pinned HMAC-SHA-256 must refuse it.
    const foreign = [
      tokenHeaderBase64({ alg: 'RS256', typ: 'JWT' }),
      tokenPayloadBase64({
        sub: ACCOUNT_ID,
        iat: ISSUED_AT,
        exp: ISSUED_AT + 3600,
      }),
      'not-a-valid-hmac-signature',
    ].join('.')

    expect(tokens.verify(foreign)).toBeUndefined()
  })

  it('rejects a token signed with a different secret', () => {
    const foreign = new TokenService({
      secret: OTHER_SECRET,
      clock,
    }).sign(ACCOUNT_ID)
    const tokens = new TokenService({ secret: SECRET, clock })
    expect(tokens.verify(foreign)).toBeUndefined()
  })
})

/** Encodes a JWT header segment the way an attacker would craft one. */
function tokenHeaderBase64(header: object): string {
  return Buffer.from(JSON.stringify(header)).toString('base64url')
}

/** Encodes a JWT payload segment the way an attacker would craft one. */
function tokenPayloadBase64(payload: object): string {
  return Buffer.from(JSON.stringify(payload)).toString('base64url')
}
