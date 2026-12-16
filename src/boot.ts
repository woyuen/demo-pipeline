import { type HashFamily, parseHashAlgorithm } from './auth/hashing.js'

/**
 * The fail-closed startup validation (design D6): one walk over the required
 * environment, naming each missing or weak input and refusing the boot — the
 * application-side mirror of the gates' preparation pattern. No route is ever
 * served from a process that did not pass this.
 */
export interface BootEnvironment {
  /** The HMAC-SHA-256 token secret; at least 32 characters, never a default. */
  TOKEN_SECRET?: string
  /**
   * The active password-hashing algorithm; optional — argon2id is the default
   * (user decision). Any value present must be inside the pinned set by name.
   */
  HASH_ALGORITHM?: string
  /** Path to the SQLite database file. */
  DATABASE_PATH?: string
}

/** The configuration a validated environment resolves to. */
export interface BootConfig {
  tokenSecret: string
  hashAlgorithm: HashFamily
  databasePath: string
}

export class BootError extends Error {}

const MIN_TOKEN_SECRET_LENGTH = 32
/** The documented default active algorithm; inside the pinned set. */
const DEFAULT_HASH_ALGORITHM: HashFamily = 'argon2id'

/**
 * Validates the boot environment and resolves it to the configuration the
 * process runs on, so the environment's semantics live in this one module.
 * Throws a `BootError` naming the offending input for every missing or weak
 * value. Weak secret values are never echoed; unsupported algorithm values
 * are (the spec names them), as the configured value is not secret.
 */
export function validateBootEnvironment(env: BootEnvironment): BootConfig {
  const secret = env.TOKEN_SECRET
  if (secret === undefined || secret === '') {
    throw new BootError(
      'TOKEN_SECRET is missing: set it to at least 32 characters of secret material',
    )
  }
  if (secret.length < MIN_TOKEN_SECRET_LENGTH) {
    throw new BootError(
      `TOKEN_SECRET is too short: at least ${MIN_TOKEN_SECRET_LENGTH} characters are required`,
    )
  }

  const configured = env.HASH_ALGORITHM
  let hashAlgorithm: HashFamily
  if (configured === undefined || configured === '') {
    hashAlgorithm = DEFAULT_HASH_ALGORITHM
  } else {
    try {
      hashAlgorithm = parseHashAlgorithm(configured)
    } catch (cause) {
      throw new BootError(
        `HASH_ALGORITHM is unsupported: ${(cause as Error).message}`,
      )
    }
  }

  const databasePath = env.DATABASE_PATH
  if (databasePath === undefined || databasePath === '') {
    throw new BootError(
      'DATABASE_PATH is missing: set it to the SQLite database file path',
    )
  }

  return { tokenSecret: secret, hashAlgorithm, databasePath }
}
