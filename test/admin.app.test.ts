import request from 'supertest'
import { afterEach, describe, expect, it } from 'vitest'
import { createTestApp, type TestApp } from './support/testapp.js'

const PASSWORD = 'staple-horse-battery-correct'

/**
 * Seeds an admin account directly in the store (registration creates users
 * only — there is no admin creation route) and logs in over HTTP.
 */
async function adminAccount(t: TestApp, email: string) {
  const user = t.users.createUser({
    email,
    passwordHash: await t.hasher.hash(PASSWORD),
    role: 'admin',
  })
  const login = await request(t.app)
    .post('/v1/auth/login')
    .send({ email, password: PASSWORD })
  return { id: user.id, token: login.body.token as string }
}

async function userAccount(t: TestApp, email: string) {
  const registered = await request(t.app)
    .post('/v1/auth/register')
    .send({ email, password: PASSWORD })
  const login = await request(t.app)
    .post('/v1/auth/login')
    .send({ email, password: PASSWORD })
  return { id: registered.body.id as number, token: login.body.token as string }
}

describe('DELETE /v1/admin/users/:id', () => {
  let t: TestApp
  afterEach(() => t?.cleanup())

  it('lets an admin delete another account, with the cascade visible', async () => {
    t = createTestApp()
    const admin = await adminAccount(t, 'admin@example.test')
    const victim = await userAccount(t, 'victim@example.test')
    const note = await request(t.app)
      .post('/v1/notes')
      .set('Authorization', `Bearer ${victim.token}`)
      .send({ content: 'orphans with me' })

    const res = await request(t.app)
      .delete(`/v1/admin/users/${victim.id}`)
      .set('Authorization', `Bearer ${admin.token}`)
    expect(res.status).toBe(204)
    expect(res.text).toBe('')

    // The victim's note id answers 404 to any account afterwards.
    const read = await request(t.app)
      .get(`/v1/notes/${note.body.id}`)
      .set('Authorization', `Bearer ${admin.token}`)
    expect(read.status).toBe(404)
    expect(read.body.error.code).toBe('NOT_FOUND')
  })

  it('answers 404 for a nonexistent target (defensive, not a pinned scenario)', async () => {
    t = createTestApp()
    const admin = await adminAccount(t, 'admin@example.test')
    const res = await request(t.app)
      .delete('/v1/admin/users/999999')
      .set('Authorization', `Bearer ${admin.token}`)
    expect(res.status).toBe(404)
    expect(res.body.error.code).toBe('NOT_FOUND')
  })

  it('refuses a non-admin with 403', async () => {
    t = createTestApp()
    const alice = await userAccount(t, 'alice@example.test')
    const bob = await userAccount(t, 'bob@example.test')
    const res = await request(t.app)
      .delete(`/v1/admin/users/${bob.id}`)
      .set('Authorization', `Bearer ${alice.token}`)
    expect(res.status).toBe(403)
    expect(res.body.error.code).toBe('FORBIDDEN')
    // Bob's account still exists.
    const stillThere = await request(t.app)
      .post('/v1/auth/login')
      .send({ email: 'bob@example.test', password: PASSWORD })
    expect(stillThere.status).toBe(200)
  })

  it('refuses an admin targeting their own account with 403', async () => {
    t = createTestApp()
    const admin = await adminAccount(t, 'admin@example.test')
    const res = await request(t.app)
      .delete(`/v1/admin/users/${admin.id}`)
      .set('Authorization', `Bearer ${admin.token}`)
    expect(res.status).toBe(403)
    expect(res.body.error.code).toBe('FORBIDDEN')
    // The admin's account still exists.
    const stillThere = await request(t.app)
      .post('/v1/auth/login')
      .send({ email: 'admin@example.test', password: PASSWORD })
    expect(stillThere.status).toBe(200)
  })

  it('answers 401 unauthenticated', async () => {
    t = createTestApp()
    const res = await request(t.app).delete('/v1/admin/users/1')
    expect(res.status).toBe(401)
    expect(res.body.error.code).toBe('UNAUTHENTICATED')
  })
})
