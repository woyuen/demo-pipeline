import argon2 from 'argon2'
import bcrypt from 'bcrypt'
import {
  type HashFamily,
  hashFamilyOf,
  UnrecognizedHashError,
} from './hashing.js'

/**
 * The crypto-agile password hasher (design D2). Two adapters — argon2id and
 * bcrypt — behind one interface: the active algorithm comes from configuration
 * (already validated by `parseHashAlgorithm` at startup), verification routes
 * by the stored hash's own prefix, and `needsRehash` decides when a verified
 * credential is rehashed to the active family at the configured parameters.
 *
 * Strength parameters are injectable with hard production defaults: the
 * security behavior is identical at any cost, only the constant changes.
 */
export interface Argon2Parameters {
  memoryCost: number
  timeCost: number
  parallelism: number
}

export interface BcryptParameters {
  cost: number
}

export interface HasherOptions {
  algorithm: HashFamily
  argon2?: Partial<Argon2Parameters>
  bcrypt?: Partial<BcryptParameters>
}

// Hard production defaults (OWASP-recommended argon2id parameters, bcrypt
// cost 12). Tests inject cheap parameters; these are never reachable there.
const PRODUCTION_ARGON2: Argon2Parameters = {
  memoryCost: 19456,
  timeCost: 2,
  parallelism: 1,
}
const PRODUCTION_BCRYPT: BcryptParameters = { cost: 12 }

const ARGON2_PARAM_PATTERN = /\$argon2id\$v=\d+\$m=(\d+),t=(\d+),p=(\d+)\$/
const BCRYPT_COST_PATTERN = /^\$2[aby]\$(\d{2})\$/

export class PasswordHasher {
  readonly algorithm: HashFamily
  private readonly argon2Params: Argon2Parameters
  private readonly bcryptParams: BcryptParameters

  constructor(options: HasherOptions) {
    this.algorithm = options.algorithm
    this.argon2Params = { ...PRODUCTION_ARGON2, ...options.argon2 }
    this.bcryptParams = { ...PRODUCTION_BCRYPT, ...options.bcrypt }
  }

  /** Hashes into the active family at the configured parameters. */
  async hash(plain: string): Promise<string> {
    if (this.algorithm === 'argon2id') {
      return argon2.hash(plain, {
        type: argon2.argon2id,
        ...this.argon2Params,
      })
    }
    return bcrypt.hash(plain, this.bcryptParams.cost)
  }

  /**
   * Verifies a credential against a stored hash of either family, detected by
   * the stored hash's own prefix. A stored hash with no recognized prefix
   * throws `UnrecognizedHashError` — the login fails closed, naming nothing.
   */
  async verify(plain: string, stored: string): Promise<boolean> {
    const family = hashFamilyOf(stored)
    if (family === undefined) {
      throw new UnrecognizedHashError()
    }
    if (family === 'argon2id') {
      return argon2.verify(stored, plain)
    }
    return bcrypt.compare(plain, stored)
  }

  /**
   * Reports whether a verified stored hash must be replaced: it belongs to
   * the inactive family, or its own parameters are weaker than the configured
   * ones in any dimension (a stronger stored hash is kept — rehashing never
   * downgrades). Unrecognized formats report true; they can never verify
   * successfully, so this is a defensive default only.
   */
  needsRehash(stored: string): boolean {
    const family = hashFamilyOf(stored)
    if (family === undefined) {
      return true
    }
    if (family !== this.algorithm) {
      return true
    }
    if (family === 'argon2id') {
      const match = ARGON2_PARAM_PATTERN.exec(stored)
      if (match === null) {
        return true
      }
      const [memoryCost, timeCost, parallelism] = match.slice(1).map(Number)
      const { memoryCost: m, timeCost: t, parallelism: p } = this.argon2Params
      return (
        (memoryCost ?? 0) < m || (timeCost ?? 0) < t || (parallelism ?? 0) < p
      )
    }
    const match = BCRYPT_COST_PATTERN.exec(stored)
    if (match === null) {
      return true
    }
    return Number(match[1]) < this.bcryptParams.cost
  }
}
