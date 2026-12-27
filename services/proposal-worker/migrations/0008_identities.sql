-- The Google account with which a person signs in to the Web service. Google's `sub` alone tells people apart: an address can
-- change or pass to somebody else. One account for each person. Additive only: the previous Worker ignores the table.
CREATE TABLE user_identities (
  provider TEXT NOT NULL CHECK (provider = 'google'),
  subject TEXT NOT NULL CHECK (length(subject) BETWEEN 1 AND 255),
  user_id TEXT NOT NULL REFERENCES users (id),
  created_at INTEGER NOT NULL,
  PRIMARY KEY (provider, subject),
  UNIQUE (provider, user_id)
);
