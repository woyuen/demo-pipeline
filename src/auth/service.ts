import type { UserRepository } from '../data/users/repository.js'
import { ApiError } from '../http/errors.js'
import type { PasswordHasher } from './hasher.js'
import type { TokenService } from './token.js'

/**
 * The auth services (design D1, D2, D4): register hashes with the active
 * hasher and refuses duplicate emails; login verifies by the stored hash's
 * own family, rehashes when the stored hash is inactive or weaker, and issues
 * the one-hour token. Both failure paths of login share one refusal so the
 * bodies are byte-identical — anti-enumeration by construction.
 */
export interface AuthDependencies {
  users: UserRepository
  hasher: PasswordHasher
  tokens: TokenService
}

export interface RegisterInput {
  email: string
  password: string
}

export interface LoginInput {
  email: string
  password: string
}

export interface AccountCreated {
  id: number
  email: string
}

export interface LoginIssued {
  token: string
}

/** SQLite's extended result code for a UNIQUE constraint violation. */
const SQLITE_CONSTRAINT_UNIQUE = 2067

function isUniqueViolation(cause: unknown): boolean {
  return (cause as { errcode?: number })?.errcode === SQLITE_CONSTRAINT_UNIQUE
}

export async function registerAccount(
  { users, hasher }: AuthDependencies,
  input: RegisterInput,
): Promise<AccountCreated> {
  const passwordHash = await hasher.hash(input.password)
  try {
    const user = users.createUser({
      email: input.email,
      passwordHash,
      role: 'user',
    })
    return { id: user.id, email: user.email }
  } catch (cause) {
    if (isUniqueViolation(cause)) {
      throw ApiError.conflict('email is already registered')
    }
    throw cause
  }
}

const INVALID_CREDENTIALS = 'invalid credentials'

export async function login(
  { users, hasher, tokens }: AuthDependencies,
  input: LoginInput,
): Promise<LoginIssued> {
  const user = users.findUserByEmail(input.email)
  if (user === undefined) {
    throw ApiError.unauthenticated(INVALID_CREDENTIALS)
  }

  let verified: boolean
  try {
    verified = await hasher.verify(input.password, user.passwordHash)
  } catch {
    // Unrecognized hash format and malformed stored hashes alike fail the
    // login closed, refusing with the same shared body (no hash material).
    verified = false
  }
  if (!verified) {
    throw ApiError.unauthenticated(INVALID_CREDENTIALS)
  }

  if (hasher.needsRehash(user.passwordHash)) {
    const rehashed = await hasher.hash(input.password)
    users.updateUserPasswordHash(user.id, rehashed)
  }

  return { token: tokens.sign(user.id) }
}
