/**
 * The user entity's data access boundary (design D1, D7): one repository per
 * entity, so each one stays small enough to read at a glance. Services consume
 * this interface; the SQLite implementation lives beside it.
 */

export type UserRole = 'user' | 'admin'

export interface UserRecord {
  id: number
  email: string
  passwordHash: string
  role: UserRole
}

export interface CreateUserInput {
  email: string
  passwordHash: string
  role: UserRole
}

export interface UserRepository {
  /** Persists a new account and returns it with its assigned id. */
  createUser(input: CreateUserInput): UserRecord
  /** Resolves an account by its unique email, hash and role included. */
  findUserByEmail(email: string): UserRecord | undefined
  /** Resolves an account by id, hash and role included. */
  findUserById(id: number): UserRecord | undefined
  /** Replaces an account's stored password hash (the login rehash). */
  updateUserPasswordHash(id: number, passwordHash: string): void
  /**
   * Deletes an account by id; its notes cascade through the owner foreign
   * key. Reports whether the account existed.
   */
  deleteUser(id: number): boolean
}
