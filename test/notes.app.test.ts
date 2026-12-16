import request from 'supertest'
import { afterEach, describe, expect, it } from 'vitest'
import { createTestApp, type TestApp } from './support/testapp.js'

const PASSWORD = 'staple-horse-battery-correct'

interface Account {
  token: string
  id: number
}

/** Registers and logs in an account, returning its token and id. */
async function account(t: TestApp, email: string): Promise<Account> {
  const registered = await request(t.app)
    .post('/v1/auth/register')
    .send({ email, password: PASSWORD })
  const login = await request(t.app)
    .post('/v1/auth/login')
    .send({ email, password: PASSWORD })
  return { token: login.body.token as string, id: registered.body.id as number }
}

describe('POST /v1/notes', () => {
  let t: TestApp
  afterEach(() => t?.cleanup())

  it('creates a note owned by the caller', async () => {
    t = createTestApp()
    const alice = await account(t, 'alice@example.test')
    const res = await request(t.app)
      .post('/v1/notes')
      .set('Authorization', `Bearer ${alice.token}`)
      .send({ content: 'first note' })
    expect(res.status).toBe(201)
    expect(res.body).toEqual({ id: expect.any(Number), content: 'first note' })
  })

  it('answers 401 without a valid bearer token', async () => {
    t = createTestApp()
    const res = await request(t.app)
      .post('/v1/notes')
      .send({ content: 'first note' })
    expect(res.status).toBe(401)
    expect(res.body.error.code).toBe('UNAUTHENTICATED')
  })

  it('answers 400 outside the content bounds', async () => {
    t = createTestApp()
    const alice = await account(t, 'alice@example.test')
    for (const content of ['', 'x'.repeat(10_001)]) {
      const res = await request(t.app)
        .post('/v1/notes')
        .set('Authorization', `Bearer ${alice.token}`)
        .send({ content })
      expect(res.status).toBe(400)
      expect(res.body.error.code).toBe('VALIDATION_ERROR')
      expect(res.body.error.details).toContainEqual(
        expect.objectContaining({ field: 'content' }),
      )
    }
    const missing = await request(t.app)
      .post('/v1/notes')
      .set('Authorization', `Bearer ${alice.token}`)
      .send({})
    expect(missing.status).toBe(400)
    expect(missing.body.error.code).toBe('VALIDATION_ERROR')
  })
})

describe('GET /v1/notes (listing)', () => {
  let t: TestApp
  afterEach(() => t?.cleanup())

  it('returns exactly the caller’s notes in a two-account sample', async () => {
    t = createTestApp()
    const alice = await account(t, 'alice@example.test')
    const bob = await account(t, 'bob@example.test')
    const first = await request(t.app)
      .post('/v1/notes')
      .set('Authorization', `Bearer ${alice.token}`)
      .send({ content: 'alice 1' })
    const second = await request(t.app)
      .post('/v1/notes')
      .set('Authorization', `Bearer ${alice.token}`)
      .send({ content: 'alice 2' })
    await request(t.app)
      .post('/v1/notes')
      .set('Authorization', `Bearer ${bob.token}`)
      .send({ content: 'bob 1' })

    const res = await request(t.app)
      .get('/v1/notes')
      .set('Authorization', `Bearer ${alice.token}`)
    expect(res.status).toBe(200)
    expect(res.body).toEqual([
      { id: first.body.id, content: 'alice 1' },
      { id: second.body.id, content: 'alice 2' },
    ])
  })

  it('returns an empty list for an account owning no notes', async () => {
    t = createTestApp()
    const alice = await account(t, 'alice@example.test')
    const res = await request(t.app)
      .get('/v1/notes')
      .set('Authorization', `Bearer ${alice.token}`)
    expect(res.status).toBe(200)
    expect(res.body).toEqual([])
  })

  it('answers 401 without a valid bearer token', async () => {
    t = createTestApp()
    const res = await request(t.app).get('/v1/notes')
    expect(res.status).toBe(401)
    expect(res.body.error.code).toBe('UNAUTHENTICATED')
  })
})

describe('GET /v1/notes/:id (read)', () => {
  let t: TestApp
  afterEach(() => t?.cleanup())

  it('returns the note to its owner', async () => {
    t = createTestApp()
    const alice = await account(t, 'alice@example.test')
    const created = await request(t.app)
      .post('/v1/notes')
      .set('Authorization', `Bearer ${alice.token}`)
      .send({ content: 'private' })
    const res = await request(t.app)
      .get(`/v1/notes/${created.body.id}`)
      .set('Authorization', `Bearer ${alice.token}`)
    expect(res.status).toBe(200)
    expect(res.body).toEqual({ id: created.body.id, content: 'private' })
  })

  it('answers 404 byte-identical for a foreign owner and a nonexistent id', async () => {
    t = createTestApp()
    const alice = await account(t, 'alice@example.test')
    const bob = await account(t, 'bob@example.test')
    const created = await request(t.app)
      .post('/v1/notes')
      .set('Authorization', `Bearer ${alice.token}`)
      .send({ content: 'private' })

    const foreign = await request(t.app)
      .get(`/v1/notes/${created.body.id}`)
      .set('Authorization', `Bearer ${bob.token}`)
    const nonexistent = await request(t.app)
      .get('/v1/notes/999999')
      .set('Authorization', `Bearer ${bob.token}`)
    expect(foreign.status).toBe(404)
    expect(nonexistent.status).toBe(404)
    expect(foreign.body.error.code).toBe('NOT_FOUND')
    expect(JSON.stringify(foreign.body)).toBe(JSON.stringify(nonexistent.body))
  })

  it('answers 401 without a valid bearer token', async () => {
    t = createTestApp()
    const res = await request(t.app).get('/v1/notes/1')
    expect(res.status).toBe(401)
    expect(res.body.error.code).toBe('UNAUTHENTICATED')
  })
})

describe('PUT /v1/notes/:id (full replacement)', () => {
  let t: TestApp
  afterEach(() => t?.cleanup())

  it('replaces the content for its owner', async () => {
    t = createTestApp()
    const alice = await account(t, 'alice@example.test')
    const created = await request(t.app)
      .post('/v1/notes')
      .set('Authorization', `Bearer ${alice.token}`)
      .send({ content: 'before' })
    const res = await request(t.app)
      .put(`/v1/notes/${created.body.id}`)
      .set('Authorization', `Bearer ${alice.token}`)
      .send({ content: 'after' })
    expect(res.status).toBe(200)
    expect(res.body).toEqual({ id: created.body.id, content: 'after' })
    const read = await request(t.app)
      .get(`/v1/notes/${created.body.id}`)
      .set('Authorization', `Bearer ${alice.token}`)
    expect(read.body.content).toBe('after')
  })

  it('answers 404 byte-identical for a foreign owner and a nonexistent id', async () => {
    t = createTestApp()
    const alice = await account(t, 'alice@example.test')
    const bob = await account(t, 'bob@example.test')
    const created = await request(t.app)
      .post('/v1/notes')
      .set('Authorization', `Bearer ${alice.token}`)
      .send({ content: 'private' })

    const foreign = await request(t.app)
      .put(`/v1/notes/${created.body.id}`)
      .set('Authorization', `Bearer ${bob.token}`)
      .send({ content: 'defaced' })
    const nonexistent = await request(t.app)
      .put('/v1/notes/999999')
      .set('Authorization', `Bearer ${bob.token}`)
      .send({ content: 'defaced' })
    expect(foreign.status).toBe(404)
    expect(nonexistent.status).toBe(404)
    expect(JSON.stringify(foreign.body)).toBe(JSON.stringify(nonexistent.body))
    // The note is untouched.
    const read = await request(t.app)
      .get(`/v1/notes/${created.body.id}`)
      .set('Authorization', `Bearer ${alice.token}`)
    expect(read.body.content).toBe('private')
  })

  it('answers 400 on invalid content', async () => {
    t = createTestApp()
    const alice = await account(t, 'alice@example.test')
    const created = await request(t.app)
      .post('/v1/notes')
      .set('Authorization', `Bearer ${alice.token}`)
      .send({ content: 'valid' })
    const res = await request(t.app)
      .put(`/v1/notes/${created.body.id}`)
      .set('Authorization', `Bearer ${alice.token}`)
      .send({ content: 'x'.repeat(10_001) })
    expect(res.status).toBe(400)
    expect(res.body.error.code).toBe('VALIDATION_ERROR')
  })

  it('answers 405 for PATCH (no partial update route)', async () => {
    t = createTestApp()
    const alice = await account(t, 'alice@example.test')
    const created = await request(t.app)
      .post('/v1/notes')
      .set('Authorization', `Bearer ${alice.token}`)
      .send({ content: 'valid' })
    const res = await request(t.app)
      .patch(`/v1/notes/${created.body.id}`)
      .set('Authorization', `Bearer ${alice.token}`)
      .send({ content: 'patched' })
    expect(res.status).toBe(405)
    expect(res.body.error.code).toBe('METHOD_NOT_ALLOWED')
  })

  it('answers 401 without a valid bearer token', async () => {
    t = createTestApp()
    const res = await request(t.app)
      .put('/v1/notes/1')
      .send({ content: 'content' })
    expect(res.status).toBe(401)
    expect(res.body.error.code).toBe('UNAUTHENTICATED')
  })
})

describe('DELETE /v1/notes/:id', () => {
  let t: TestApp
  afterEach(() => t?.cleanup())

  it('deletes the note for its owner; a subsequent read is 404', async () => {
    t = createTestApp()
    const alice = await account(t, 'alice@example.test')
    const created = await request(t.app)
      .post('/v1/notes')
      .set('Authorization', `Bearer ${alice.token}`)
      .send({ content: 'doomed' })
    const res = await request(t.app)
      .delete(`/v1/notes/${created.body.id}`)
      .set('Authorization', `Bearer ${alice.token}`)
    expect(res.status).toBe(204)
    expect(res.text).toBe('')
    const read = await request(t.app)
      .get(`/v1/notes/${created.body.id}`)
      .set('Authorization', `Bearer ${alice.token}`)
    expect(read.status).toBe(404)
  })

  it('answers 404 for a foreign owner and the note stays readable by its owner', async () => {
    t = createTestApp()
    const alice = await account(t, 'alice@example.test')
    const bob = await account(t, 'bob@example.test')
    const created = await request(t.app)
      .post('/v1/notes')
      .set('Authorization', `Bearer ${alice.token}`)
      .send({ content: 'private' })
    const res = await request(t.app)
      .delete(`/v1/notes/${created.body.id}`)
      .set('Authorization', `Bearer ${bob.token}`)
    expect(res.status).toBe(404)
    expect(res.body.error.code).toBe('NOT_FOUND')
    const read = await request(t.app)
      .get(`/v1/notes/${created.body.id}`)
      .set('Authorization', `Bearer ${alice.token}`)
    expect(read.status).toBe(200)
    expect(read.body.content).toBe('private')
  })

  it('answers 401 without a valid bearer token', async () => {
    t = createTestApp()
    const res = await request(t.app).delete('/v1/notes/1')
    expect(res.status).toBe(401)
    expect(res.body.error.code).toBe('UNAUTHENTICATED')
  })
})
