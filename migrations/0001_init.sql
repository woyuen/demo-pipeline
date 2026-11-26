-- 0001_init: migration tracking table only; domain tables arrive with their
-- own changes. Migrations are forward-only: never edit an applied migration,
-- add a new file with a higher zero-padded prefix instead.
CREATE TABLE schema_migrations (
  name TEXT PRIMARY KEY,
  applied_at TEXT NOT NULL
);
