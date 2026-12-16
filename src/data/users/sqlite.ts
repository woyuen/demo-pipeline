import type { DatabaseSync, StatementSync } from 'node:sqlite'
import type {
  CreateUserInput,
  UserRecord,
  UserRepository,
  UserRole,
} from './repository.js'

/**
 * SQLite data access for the user entity, over the connection opened by
 * `openSqlite` (design D7). Every statement is a parameterized handle prepared
 * once — payload content is never assembled into SQL.
 */
export class SqliteUserRepository implements UserRepository {
  private readonly insertUser: StatementSync
  private readonly selectUserByEmail: StatementSync
  private readonly selectUserById: StatementSync
  private readonly updateUserHash: StatementSync
  private readonly deleteUserStmt: StatementSync

  constructor(db: DatabaseSync) {
    this.insertUser = db.prepare(
      'INSERT INTO users (email, password_hash, role) VALUES (?, ?, ?)',
    )
    this.selectUserByEmail = db.prepare(
      'SELECT id, email, password_hash AS passwordHash, role FROM users WHERE email = ?',
    )
    this.selectUserById = db.prepare(
      'SELECT id, email, password_hash AS passwordHash, role FROM users WHERE id = ?',
    )
    this.updateUserHash = db.prepare(
      'UPDATE users SET password_hash = ? WHERE id = ?',
    )
    this.deleteUserStmt = db.prepare('DELETE FROM users WHERE id = ?')
  }

  createUser(input: CreateUserInput): UserRecord {
    const { lastInsertRowid } = this.insertUser.run(
      input.email,
      input.passwordHash,
      input.role,
    )
    return {
      id: Number(lastInsertRowid),
      email: input.email,
      passwordHash: input.passwordHash,
      role: input.role,
    }
  }

  findUserByEmail(email: string): UserRecord | undefined {
    const row = this.selectUserByEmail.get(email)
    return row === undefined ? undefined : asUser(row)
  }

  findUserById(id: number): UserRecord | undefined {
    const row = this.selectUserById.get(id)
    return row === undefined ? undefined : asUser(row)
  }

  updateUserPasswordHash(id: number, passwordHash: string): void {
    this.updateUserHash.run(passwordHash, id)
  }

  deleteUser(id: number): boolean {
    const { changes } = this.deleteUserStmt.run(id)
    return changes > 0
  }
}

/** Maps a raw user row onto the camelCase record, role constrained. */
function asUser(row: unknown): UserRecord {
  const record = row as Record<string, unknown> & { role: string }
  return {
    id: Number(record.id),
    email: String(record.email),
    passwordHash: String(record.passwordHash),
    role: record.role as UserRole,
  }
}
