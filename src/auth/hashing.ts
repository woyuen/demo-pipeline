/**
 * The pure decisions of the password-hashing story (design D2): the pinned
 * algorithm set, the startup enum, and family detection by a stored hash's
 * own prefix. No hash material is ever carried in an error message.
 */

export type HashFamily = 'argon2id' | 'bcrypt'

/** The only algorithm values startup accepts; anything else refuses the boot. */
export const HASH_ALGORITHMS = ['argon2id', 'bcrypt'] as const

/**
 * The startup enum: resolves the configured algorithm inside the pinned set,
 * refusing any other value by name — the silent fall-through an unknown value
 * would otherwise get is exactly the divergence fail-closed forbids.
 */
export function parseHashAlgorithm(value: string): HashFamily {
  if ((HASH_ALGORITHMS as readonly string[]).includes(value)) {
    return value as HashFamily
  }
  throw new Error(`unsupported hash algorithm: ${JSON.stringify(value)}`)
}

const ARGON2ID_PREFIX = '$argon2id$'
const BCRYPT_PREFIXES = ['$2a$', '$2b$', '$2y$'] as const

/**
 * Detects the family of a stored hash by its own prefix — the hash is
 * self-describing, no algorithm column exists (design D2). Returns undefined
 * for anything unrecognized; callers fail closed on that.
 */
export function hashFamilyOf(stored: string): HashFamily | undefined {
  if (stored.startsWith(ARGON2ID_PREFIX)) {
    return 'argon2id'
  }
  if (BCRYPT_PREFIXES.some((prefix) => stored.startsWith(prefix))) {
    return 'bcrypt'
  }
  return undefined
}

/**
 * The fail-closed refusal for a stored hash whose format is unrecognized.
 * The message names nothing about the offending value: no hash material
 * reaches a response or a log line through it.
 */
export class UnrecognizedHashError extends Error {
  constructor() {
    super('stored credential hash carries no recognized algorithm prefix')
    this.name = 'UnrecognizedHashError'
  }
}
