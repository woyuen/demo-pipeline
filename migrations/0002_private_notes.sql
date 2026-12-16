-- 0002_private_notes: the private-notes domain tables. Notes cascade on owner
-- deletion, so the admin route's user deletion is the database's doing, not the
-- service's. Migrations are forward-only: never edit an applied migration, add
-- a new file with a higher zero-padded prefix instead.
CREATE TABLE users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  email TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL CHECK (role IN ('user', 'admin'))
);

CREATE TABLE notes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  owner_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
  content TEXT NOT NULL
);

CREATE INDEX notes_owner_idx ON notes (owner_id);
