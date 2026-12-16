import request from 'supertest'
import { afterEach, describe, expect, it } from 'vitest'
import { PasswordHasher } from '../src/auth/hasher.js'
import { TokenService } from '../src/auth/token.js'
import {
  createTestApp,
  TEST_TOKEN_SECRET,
  type TestApp,
} from './support/testapp.js'

const PASSWORD = 'staple-horse-battery-correct'

describe('POST /v1/auth/register', () => {
  let t: TestApp
  afterEach(() => t?.cleanup())

  it('creates an account and echoes neither password nor hash material', async () => {
    t = createTestApp()
    const res = await request(t.app)
      .post('/v1/auth/register')
      .send({ email: 'alice@example.test', password: PASSWORD })
    expect(res.status).toBe(201)
    expect(res.body).toEqual({
      id: expect.any(Number),
      email: 'alice@example.test',
    })
    expect(JSON.stringify(res.body)).not.toContain(PASSWORD)
    expect(JSON.stringify(res.body)).not.toContain('$argon2')
    expect(JSON.stringify(res.body)).not.toContain('$2b$')
  })

  it('answers 409 with the CONFLICT code on a duplicate email', async () => {
    t = createTestApp()
    await request(t.app)
      .post('/v1/auth/register')
      .send({ email: 'alice@example.test', password: PASSWORD })
    const res = await request(t.app)
      .post('/v1/auth/register')
      .send({ email: 'alice@example.test', password: PASSWORD })
    expect(res.status).toBe(409)
    expect(res.body.error.code).toBe('CONFLICT')
  })

  it('answers 400 with field-level details outside the 8-to-72-byte password bounds', async () => {
    t = createTestApp()
    for (const password of ['1234567', 'x'.repeat(73)]) {
      const res = await request(t.app)
        .post('/v1/auth/register')
        .send({ email: 'alice@example.test', password })
      expect(res.status).toBe(400)
      expect(res.body.error.code).toBe('VALIDATION_ERROR')
      expect(res.body.error.details).toContainEqual(
        expect.objectContaining({ field: 'password' }),
      )
      // No password material in the refusal either.
      expect(JSON.stringify(res.body)).not.toContain(password)
    }
  })

  it('counts bytes, not characters, for the password bounds', async () => {
    t = createTestApp()
    // 36 two-byte characters are 72 bytes: valid.
    const atLimit = await request(t.app)
      .post('/v1/auth/register')
      .send({ email: 'alice@example.test', password: 'á'.repeat(36) })
    expect(atLimit.status).toBe(201)
    // 37 two-byte characters are 74 bytes: refused.
    const beyond = await request(t.app)
      .post('/v1/auth/register')
      .send({ email: 'bob@example.test', password: 'á'.repeat(37) })
    expect(beyond.status).toBe(400)
    expect(beyond.body.error.code).toBe('VALIDATION_ERROR')
  })

  it('answers 400 for a missing field or an invalid email format', async () => {
    t = createTestApp()
    const missing = await request(t.app)
      .post('/v1/auth/register')
      .send({ email: 'alice@example.test' })
    expect(missing.status).toBe(400)
    expect(missing.body.error.code).toBe('VALIDATION_ERROR')
    expect(missing.body.error.details).toContainEqual(
      expect.objectContaining({ field: 'password' }),
    )

    const badEmail = await request(t.app)
      .post('/v1/auth/register')
      .send({ email: 'not-an-email', password: PASSWORD })
    expect(badEmail.status).toBe(400)
    expect(badEmail.body.error.details).toContainEqual(
      expect.objectContaining({ field: 'email' }),
    )
  })
})

describe('POST /v1/auth/login', () => {
  let t: TestApp
  afterEach(() => t?.cleanup())

  it('answers 200 with a verifying one-hour token', async () => {
    t = createTestApp()
    const registered = await request(t.app)
      .post('/v1/auth/register')
      .send({ email: 'alice@example.test', password: PASSWORD })
    const res = await request(t.app)
      .post('/v1/auth/login')
      .send({ email: 'alice@example.test', password: PASSWORD })
    expect(res.status).toBe(200)
    const token = res.body.token
    expect(t.tokens.verify(token)).toEqual({
      accountId: registered.body.id,
    })
    // The lifetime is one hour by the pinned pinned values, read from the
    // token itself.
    const decoded = JSON.parse(
      Buffer.from(token.split('.')[1], 'base64url').toString(),
    ) as { iat: number; exp: number }
    expect(decoded.iat).toBe(1_800_000_000)
    expect(decoded.exp - decoded.iat).toBe(3600)
  })

  it('answers byte-identical 401 bodies for unknown email and wrong password', async () => {
    t = createTestApp()
    await request(t.app)
      .post('/v1/auth/register')
      .send({ email: 'alice@example.test', password: PASSWORD })
    const unknown = await request(t.app)
      .post('/v1/auth/login')
      .send({ email: 'nobody@example.test', password: PASSWORD })
    const wrongPassword = await request(t.app)
      .post('/v1/auth/login')
      .send({ email: 'alice@example.test', password: 'wrong password value' })
    expect(unknown.status).toBe(401)
    expect(wrongPassword.status).toBe(401)
    expect(unknown.body.error.code).toBe('UNAUTHENTICATED')
    expect(JSON.stringify(unknown.body)).toBe(
      JSON.stringify(wrongPassword.body),
    )
  })

  it('rehashes an inactive-family hash to the active family on login', async () => {
    t = createTestApp()
    // Seed the account with a bcrypt hash while the active algorithm is
    // argon2id.
    const bcryptHasher = new PasswordHasher({
      algorithm: 'bcrypt',
      bcrypt: { cost: 4 },
    })
    const bcryptHash = await bcryptHasher.hash(PASSWORD)
    const seeded = t.users.createUser({
      email: 'alice@example.test',
      passwordHash: bcryptHash,
      role: 'user',
    })

    const res = await request(t.app)
      .post('/v1/auth/login')
      .send({ email: 'alice@example.test', password: PASSWORD })
    expect(res.status).toBe(200)
    const rehashed = t.users.findUserById(seeded.id)?.passwordHash
    expect(rehashed?.startsWith('$argon2id$')).toBe(true)
    // The next login verifies against the rehashed value.
    const again = await request(t.app)
      .post('/v1/auth/login')
      .send({ email: 'alice@example.test', password: PASSWORD })
    expect(again.status).toBe(200)
  })

  it('answers 401 with no credential material when the stored hash is unrecognized', async () => {
    t = createTestApp()
    const garbage = 'not-a-hash-at-all'
    t.users.createUser({
      email: 'alice@example.test',
      passwordHash: garbage,
      role: 'user',
    })
    const res = await request(t.app)
      .post('/v1/auth/login')
      .send({ email: 'alice@example.test', password: PASSWORD })
    expect(res.status).toBe(401)
    expect(res.body.error.code).toBe('UNAUTHENTICATED')
    expect(JSON.stringify(res.body)).not.toContain(garbage)
  })
})

describe('protected probe (GET /v1/notes)', () => {
  let t: TestApp
  afterEach(() => t?.cleanup())

  it('answers 401 without a valid bearer token', async () => {
    t = createTestApp()
    const res = await request(t.app).get('/v1/notes')
    expect(res.status).toBe(401)
    expect(res.body.error.code).toBe('UNAUTHENTICATED')
  })

  it('answers 401 for an expired token', async () => {
    t = createTestApp()
    await request(t.app)
      .post('/v1/auth/register')
      .send({ email: 'alice@example.test', password: PASSWORD })
    const login = await request(t.app)
      .post('/v1/auth/login')
      .send({ email: 'alice@example.test', password: PASSWORD })
    // One hour or more after issue: expired (spec delta).
    t.clock.set(1_800_000_000 + 3600)
    const res = await request(t.app)
      .get('/v1/notes')
      .set('Authorization', `Bearer ${login.body.token}`)
    expect(res.status).toBe(401)
    expect(res.body.error.code).toBe('UNAUTHENTICATED')
  })

  it('answers 401 for a token whose header names a foreign algorithm', async () => {
    t = createTestApp()
    const header = Buffer.from(
      JSON.stringify({ alg: 'RS256', typ: 'JWT' }),
    ).toString('base64url')
    const payload = Buffer.from(
      JSON.stringify({ sub: '1', iat: 1_800_000_000, exp: 1_800_003_600 }),
    ).toString('base64url')
    const foreign = `${header}.${payload}.not-a-valid-hmac-signature`
    const res = await request(t.app)
      .get('/v1/notes')
      .set('Authorization', `Bearer ${foreign}`)
    expect(res.status).toBe(401)
    expect(res.body.error.code).toBe('UNAUTHENTICATED')
    // A token signed with a different secret is equally refused.
    const otherSecret = new TokenService({
      secret: 'y'.repeat(32),
      clock: { now: () => 1_800_000_000 },
    }).sign(1)
    const other = await request(t.app)
      .get('/v1/notes')
      .set('Authorization', `Bearer ${otherSecret}`)
    expect(other.status).toBe(401)
    expect(other.body.error.code).toBe('UNAUTHENTICATED')
  })
})

describe('walking skeleton: register → login', () => {
  let t: TestApp
  afterEach(() => t?.cleanup())

  it('composes registration and login end to end', async () => {
    t = createTestApp()
    const registered = await request(t.app)
      .post('/v1/auth/register')
      .send({ email: 'alice@example.test', password: PASSWORD })
    expect(registered.status).toBe(201)

    const login = await request(t.app)
      .post('/v1/auth/login')
      .send({ email: 'alice@example.test', password: PASSWORD })
    expect(login.status).toBe(200)

    // The token the login issued carries the registered account.
    expect(t.tokens.verify(login.body.token)).toEqual({
      accountId: registered.body.id,
    })
  })
})

describe('log hygiene on the register and login paths', () => {
  let t: TestApp
  afterEach(() => t?.cleanup())

  it('shows no password or hash material in any captured log line', async () => {
    t = createTestApp()
    // Successful and failed registration, login, and rehash attempts.
    await request(t.app)
      .post('/v1/auth/register')
      .send({ email: 'alice@example.test', password: PASSWORD })
    await request(t.app)
      .post('/v1/auth/register')
      .send({ email: 'alice@example.test', password: PASSWORD })
    await request(t.app)
      .post('/v1/auth/register')
      .send({ email: 'bob@example.test', password: 'short' })
    await request(t.app)
      .post('/v1/auth/login')
      .send({ email: 'nobody@example.test', password: PASSWORD })
    await request(t.app)
      .post('/v1/auth/login')
      .send({ email: 'alice@example.test', password: 'wrong password value' })
    await request(t.app)
      .post('/v1/auth/login')
      .send({ email: 'alice@example.test', password: PASSWORD })

    const captured = t.log.join('\n')
    expect(captured).not.toContain(PASSWORD)
    expect(captured).not.toContain('wrong password value')
    expect(captured).not.toContain('$argon2')
    expect(captured).not.toContain('$2b$')
    expect(captured).not.toContain(TEST_TOKEN_SECRET)
    // Non-vacuous: the sink did capture the auth traffic.
    expect(t.log.some((line) => line.includes('/v1/auth/register'))).toBe(true)
    expect(t.log.some((line) => line.includes('/v1/auth/login'))).toBe(true)
  })
})
