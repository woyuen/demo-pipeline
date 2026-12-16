import { describe, expect, it } from 'vitest'
import { type BootEnvironment, validateBootEnvironment } from '../src/boot.js'

const VALID: BootEnvironment = {
  TOKEN_SECRET: 'x'.repeat(32),
  HASH_ALGORITHM: 'argon2id',
  DATABASE_PATH: '/tmp/opencode/demo-pipeline-boot-test.db',
}

describe('validateBootEnvironment', () => {
  it('accepts a complete environment and resolves the configuration', () => {
    const config = validateBootEnvironment(VALID)
    expect(config).toEqual({
      tokenSecret: VALID.TOKEN_SECRET,
      hashAlgorithm: 'argon2id',
      databasePath: VALID.DATABASE_PATH,
    })
  })

  it('defaults the hash algorithm to argon2id when absent', () => {
    const config = validateBootEnvironment({
      TOKEN_SECRET: VALID.TOKEN_SECRET,
      DATABASE_PATH: VALID.DATABASE_PATH,
    })
    expect(config.hashAlgorithm).toBe('argon2id')
    // An empty value behaves as absent (the shell way of unset).
    const empty = validateBootEnvironment({
      TOKEN_SECRET: VALID.TOKEN_SECRET,
      HASH_ALGORITHM: '',
      DATABASE_PATH: VALID.DATABASE_PATH,
    })
    expect(empty.hashAlgorithm).toBe('argon2id')
  })

  it('refuses a missing token secret, naming the input', () => {
    const error = bootError({ ...VALID, TOKEN_SECRET: undefined })
    expect(error.message).toContain('TOKEN_SECRET')
    expect(error.message).toContain('missing')
  })

  it('refuses a token secret shorter than 32 characters, naming the input', () => {
    const error = bootError({ ...VALID, TOKEN_SECRET: 'too-short' })
    expect(error.message).toContain('TOKEN_SECRET')
    expect(error.message).not.toContain('too-short')
  })

  it('refuses a hash algorithm outside the pinned set, naming the value', () => {
    const error = bootError({ ...VALID, HASH_ALGORITHM: 'md5' })
    expect(error.message).toContain('HASH_ALGORITHM')
    expect(error.message).toContain('md5')
  })

  it('refuses a missing database path, naming the input', () => {
    const error = bootError({ ...VALID, DATABASE_PATH: undefined })
    expect(error.message).toContain('DATABASE_PATH')
    expect(error.message).toContain('missing')
  })
})

/** Runs the validator against an environment and returns its refusal. */
function bootError(env: BootEnvironment): Error {
  try {
    validateBootEnvironment(env)
  } catch (error) {
    return error as Error
  }
  throw new Error('expected the boot validator to refuse the environment')
}
