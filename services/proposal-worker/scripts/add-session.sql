-- Adds a browser session of a person of staging: `python3 scripts/cloud_setup.py check-person` fills in the values and sends it after
-- join-lab.sql and end-sessions.sql, as one import of D1, which keeps all of it or nothing. The same row as addWebSession of
-- src/auth-store.ts. Only for a person in whose lab nobody else has ever been: the analyses of those who left are still there. For any
-- other, and for one who may not use the Web service, there is no number: `user_id` must not be NULL, and the whole import fails.
INSERT INTO web_sessions (hash, user_id, created_at, last_used_at, expires_at) VALUES (:hash,
  (SELECT u.id FROM users u JOIN lab_members m ON m.user_id = u.id AND m.removed_at IS NULL JOIN labs l ON l.id = m.lab_id AND l.state = 'active'
    WHERE u.email = :email AND u.state <> 'revoked' AND l.id = :lab
      AND NOT EXISTS (SELECT 1 FROM lab_members o WHERE o.lab_id = l.id AND o.user_id <> u.id)),
  :now, :now, :expires);
