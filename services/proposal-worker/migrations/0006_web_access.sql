-- Web access: a number for each user, labs and their members, browser sessions and the AI
-- cost of each lab. Additive only: existing rows, tables and the settle_reservation trigger
-- stay as they are, and the previous Worker, whose INSERTs name their columns, keeps working
-- with these columns, tables and triggers present.
-- Stored here: numbers, a lab's name, roles, hashes of codes and sessions, amounts and times
-- (UTC epoch milliseconds). No research content.

-- The user's number (a UUID v4 made inside SQLite). Other services get it instead of the address.
ALTER TABLE users ADD COLUMN id TEXT;
UPDATE users SET id = lower(hex(randomblob(4))) || '-' || lower(hex(randomblob(2))) || '-4'
  || substr(lower(hex(randomblob(2))), 2) || '-' || substr('89ab', 1 + (random() & 3), 1)
  || substr(lower(hex(randomblob(2))), 2) || '-' || lower(hex(randomblob(6))) WHERE id IS NULL;
CREATE UNIQUE INDEX users_id ON users (id);
-- Several statements insert users, also those of the previous Worker after a rollback. D1 counts
-- the row this trigger updates in meta.changes as well: an insert into users reports 2, not 1.
CREATE TRIGGER users_number AFTER INSERT ON users WHEN NEW.id IS NULL BEGIN
  UPDATE users SET id = lower(hex(randomblob(4))) || '-' || lower(hex(randomblob(2))) || '-4'
    || substr(lower(hex(randomblob(2))), 2) || '-' || substr('89ab', 1 + (random() & 3), 1)
    || substr(lower(hex(randomblob(2))), 2) || '-' || lower(hex(randomblob(6))) WHERE email = NEW.email;
END;
-- When the person first asked to use the Web service; NULL for someone who only uses the PC edition.
ALTER TABLE users ADD COLUMN web_requested_at INTEGER;
-- When the owner was told of it; NULL until a notice has gone out, so that the next request sends one.
ALTER TABLE users ADD COLUMN web_notified_at INTEGER;

CREATE TABLE labs (
  id TEXT PRIMARY KEY CHECK (length(id) = 36),
  name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 80),
  state TEXT NOT NULL DEFAULT 'active' CHECK (state IN ('active', 'closed')),
  -- NULL means the Worker's default monthly limit applies.
  proposal_usd_month REAL CHECK (proposal_usd_month IS NULL OR proposal_usd_month >= 0),
  created_at INTEGER NOT NULL,
  closed_at INTEGER
);
CREATE TABLE lab_members (
  lab_id TEXT NOT NULL REFERENCES labs (id),
  user_id TEXT NOT NULL REFERENCES users (id),
  role TEXT NOT NULL CHECK (role IN ('owner', 'admin', 'member')),
  joined_at INTEGER NOT NULL,
  removed_at INTEGER,
  PRIMARY KEY (lab_id, user_id)
);
-- A person is in one lab at a time; an earlier membership stays as a removed row.
CREATE UNIQUE INDEX lab_members_current ON lab_members (user_id) WHERE removed_at IS NULL;

-- The shape of login_codes, whose CHECK allows no third purpose and cannot be changed in SQLite.
CREATE TABLE web_login_codes (
  email TEXT NOT NULL,
  purpose TEXT NOT NULL CHECK (purpose = 'web'),
  code_hash TEXT NOT NULL,
  sent_at INTEGER NOT NULL,
  expires_at INTEGER NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (email, purpose)
);
-- `hash` is the SHA-256 of the value in the browser's cookie, never the value itself.
CREATE TABLE web_sessions (
  hash TEXT PRIMARY KEY,
  user_id TEXT NOT NULL REFERENCES users (id),
  created_at INTEGER NOT NULL,
  last_used_at INTEGER NOT NULL,
  expires_at INTEGER NOT NULL,
  revoked_at INTEGER
);
CREATE INDEX web_sessions_user ON web_sessions (user_id);

-- The Web service's proposals and discussions count against the lab, not against a person or a device.
ALTER TABLE reservations ADD COLUMN lab_id TEXT;
ALTER TABLE settlements ADD COLUMN lab_id TEXT;
CREATE INDEX reservations_lab ON reservations (lab_id, month);
CREATE TABLE lab_ai_usage (
  lab_id TEXT NOT NULL,
  month TEXT NOT NULL,
  proposal_usd REAL NOT NULL DEFAULT 0 CHECK (proposal_usd >= 0),
  requests INTEGER NOT NULL DEFAULT 0 CHECK (requests >= 0),
  PRIMARY KEY (lab_id, month)
);
-- A second trigger beside settle_reservation. It reads only the inserted row, so the order in
-- which SQLite runs the two does not matter.
CREATE TRIGGER settle_lab AFTER INSERT ON settlements WHEN NEW.lab_id IS NOT NULL BEGIN
  INSERT INTO lab_ai_usage (lab_id, month, proposal_usd, requests) VALUES (NEW.lab_id, NEW.month, NEW.spent_usd, 1)
    ON CONFLICT (lab_id, month) DO UPDATE SET proposal_usd = proposal_usd + excluded.proposal_usd, requests = requests + 1;
END;
