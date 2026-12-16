import request from 'supertest'
import { afterEach, describe, expect, it } from 'vitest'
import { createTestApp, type TestApp } from './support/testapp.js'

/**
 * The end-to-end lifecycle (design: the pyramid's few end-to-end tests): the
 * whole contract composing — register → login → create → list → update →
 * delete, then the admin flow through the database's cascade. One ephemeral
 * database, one injected clock, no network.
 */
describe('the full lifecycle', () => {
  let t: TestApp
  afterEach(() => t?.cleanup())

  it('walks register → login → create → list → update → delete', async () => {
    t = createTestApp()
    // Register.
    const registered = await request(t.app).post('/v1/auth/register').send({
      email: 'alice@example.test',
      password: 'staple-horse-battery-correct',
    })
    expect(registered.status).toBe(201)
    expect(registered.body).toEqual({
      id: expect.any(Number),
      email: 'alice@example.test',
    })

    // Login.
    const login = await request(t.app).post('/v1/auth/login').send({
      email: 'alice@example.test',
      password: 'staple-horse-battery-correct',
    })
    expect(login.status).toBe(200)
    const token = login.body.token as string
    expect(t.tokens.verify(token)).toEqual({ accountId: registered.body.id })
    const auth = { Authorization: `Bearer ${token}` }

    // Create.
    const created = await request(t.app)
      .post('/v1/notes')
      .set(auth)
      .send({ content: 'first draft' })
    expect(created.status).toBe(201)
    expect(created.body).toEqual({
      id: expect.any(Number),
      content: 'first draft',
    })

    // List.
    const list = await request(t.app).get('/v1/notes').set(auth)
    expect(list.status).toBe(200)
    expect(list.body).toEqual([{ id: created.body.id, content: 'first draft' }])

    // Update (full replacement).
    const updated = await request(t.app)
      .put(`/v1/notes/${created.body.id}`)
      .set(auth)
      .send({ content: 'second draft' })
    expect(updated.status).toBe(200)
    expect(updated.body).toEqual({
      id: created.body.id,
      content: 'second draft',
    })

    // Delete, then the read is 404.
    const deleted = await request(t.app)
      .delete(`/v1/notes/${created.body.id}`)
      .set(auth)
    expect(deleted.status).toBe(204)
    const read = await request(t.app)
      .get(`/v1/notes/${created.body.id}`)
      .set(auth)
    expect(read.status).toBe(404)
    expect(read.body.error.code).toBe('NOT_FOUND')
  })

  it('walks the admin flow through the cascade', async () => {
    t = createTestApp()
    // The admin is seeded in the store: registration creates users only.
    const adminUser = t.users.createUser({
      email: 'admin@example.test',
      passwordHash: await t.hasher.hash('staple-horse-battery-correct'),
      role: 'admin',
    })
    const adminLogin = await request(t.app).post('/v1/auth/login').send({
      email: 'admin@example.test',
      password: 'staple-horse-battery-correct',
    })
    expect(adminLogin.status).toBe(200)
    const adminAuth = { Authorization: `Bearer ${adminLogin.body.token}` }

    // A user with a note.
    const registered = await request(t.app).post('/v1/auth/register').send({
      email: 'victim@example.test',
      password: 'staple-horse-battery-correct',
    })
    const victimLogin = await request(t.app).post('/v1/auth/login').send({
      email: 'victim@example.test',
      password: 'staple-horse-battery-correct',
    })
    const note = await request(t.app)
      .post('/v1/notes')
      .set({ Authorization: `Bearer ${victimLogin.body.token}` })
      .send({ content: 'vanishes with me' })
    expect(note.status).toBe(201)

    // The admin deletes the user; the cascade takes the note.
    const deleted = await request(t.app)
      .delete(`/v1/admin/users/${registered.body.id}`)
      .set(adminAuth)
    expect(deleted.status).toBe(204)

    // The note id answers 404 to the admin afterwards.
    const read = await request(t.app)
      .get(`/v1/notes/${note.body.id}`)
      .set(adminAuth)
    expect(read.status).toBe(404)
    expect(read.body.error.code).toBe('NOT_FOUND')

    // The admin survived their own route targeting (the lockout guard).
    const selfTarget = await request(t.app)
      .delete(`/v1/admin/users/${adminUser.id}`)
      .set(adminAuth)
    expect(selfTarget.status).toBe(403)
    const adminStillThere = await request(t.app).post('/v1/auth/login').send({
      email: 'admin@example.test',
      password: 'staple-horse-battery-correct',
    })
    expect(adminStillThere.status).toBe(200)
  })
})
