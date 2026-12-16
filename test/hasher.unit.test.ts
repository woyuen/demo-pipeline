import { describe, expect, it } from 'vitest'
import { PasswordHasher } from '../src/auth/hasher.js'
import {
  type HashFamily,
  hashFamilyOf,
  parseHashAlgorithm,
  UnrecognizedHashError,
} from '../src/auth/hashing.js'

// Cheap injected strength parameters: the security behavior is identical at
// any cost, only the constant changes (design D2). Production defaults stay
// hard-coded where tests cannot reach them.
const CHEAP_PARAMS = {
  argon2: { memoryCost: 32, timeCost: 1, parallelism: 1 },
  bcrypt: { cost: 4 },
} as const

const PASSWORD = 'correct horse battery staple'

function hasherOf(algorithm: HashFamily): PasswordHasher {
  return new PasswordHasher({ algorithm, ...CHEAP_PARAMS })
}

describe('PasswordHasher', () => {
  it('hashes and verifies under the argon2id family', async () => {
    const hasher = hasherOf('argon2id')
    const stored = await hasher.hash(PASSWORD)
    expect(stored.startsWith('$argon2id$')).toBe(true)
    expect(await hasher.verify(PASSWORD, stored)).toBe(true)
    expect(await hasher.verify('wrong password', stored)).toBe(false)
  })

  it('hashes and verifies under the bcrypt family', async () => {
    const hasher = hasherOf('bcrypt')
    const stored = await hasher.hash(PASSWORD)
    expect(stored.startsWith('$2b$')).toBe(true)
    expect(await hasher.verify(PASSWORD, stored)).toBe(true)
    expect(await hasher.verify('wrong password', stored)).toBe(false)
  })

  it('detects the family by the stored hash’s own prefix, not the active one', async () => {
    const argon2Stored = await hasherOf('argon2id').hash(PASSWORD)
    const bcryptStored = await hasherOf('bcrypt').hash(PASSWORD)
    expect(hashFamilyOf(argon2Stored)).toBe('argon2id')
    expect(hashFamilyOf(bcryptStored)).toBe('bcrypt')
    // The active hasher verifies the other family's stored hash.
    expect(await hasherOf('bcrypt').verify(PASSWORD, argon2Stored)).toBe(true)
    expect(await hasherOf('argon2id').verify(PASSWORD, bcryptStored)).toBe(true)
  })

  it('rehashes an inactive-family hash into the active family at the configured parameters', async () => {
    const bcryptHasher = hasherOf('bcrypt')
    const stored = await bcryptHasher.hash(PASSWORD)
    const active = hasherOf('argon2id')
    expect(active.needsRehash(stored)).toBe(true)

    const rehashed = await active.hash(PASSWORD)
    expect(rehashed.startsWith('$argon2id$')).toBe(true)
    // The configured cheap parameters appear in the hash itself.
    expect(rehashed).toContain('$m=32,t=1,p=1$')
  })

  it('rehashes an active-family hash with weaker parameters than configured', async () => {
    const weaker = new PasswordHasher({
      algorithm: 'argon2id',
      ...CHEAP_PARAMS,
      argon2: { memoryCost: 16, timeCost: 1, parallelism: 1 },
    })
    const stored = await weaker.hash(PASSWORD)
    const hardened = hasherOf('argon2id')
    expect(hardened.needsRehash(stored)).toBe(true)
  })

  it('keeps an active-family hash at the configured parameters as is', async () => {
    const active = hasherOf('argon2id')
    const stored = await active.hash(PASSWORD)
    expect(active.needsRehash(stored)).toBe(false)
  })

  it('fails closed on a stored hash with no recognized prefix, naming nothing', async () => {
    const active = hasherOf('argon2id')
    const garbage = 'plaintext-credential-material'
    let error: unknown
    try {
      await active.verify(PASSWORD, garbage)
    } catch (caught) {
      error = caught
    }
    expect(error).toBeInstanceOf(UnrecognizedHashError)
    expect((error as Error).message).not.toContain(garbage)
    // The detection itself refuses without leaking the value.
    expect(hashFamilyOf(garbage)).toBeUndefined()
  })

  it('refuses algorithm values outside the pinned set, naming the value', () => {
    expect(parseHashAlgorithm('argon2id')).toBe('argon2id')
    expect(parseHashAlgorithm('bcrypt')).toBe('bcrypt')
    expect(() => parseHashAlgorithm('md5')).toThrow(/md5/)
    expect(() => parseHashAlgorithm('scrypt')).toThrow(/scrypt/)
    expect(() => parseHashAlgorithm('')).toThrow(/unsupported hash algorithm/)
  })
})
