-- Adds a browser session of a person who is alone in a lab of staging: `python3 scripts/cloud_setup.py check-person` fills in the values and
-- sends it after join-lab.sql and end-sessions.sql, as one import of D1, which keeps all of it or nothing. The same row as addWebSession of
-- src/auth-store.ts. For a person who may not use the Web service, or who is not alone in this lab, there is no number: `user_id` must not
-- be NULL, and the whole import fails.
INSERT INTO web_sessions (hash, user_id, created_at, last_used_at, expires_at) VALUES (:hash,
  (SELECT u.id FROM users u JOIN lab_members m ON m.user_id = u.id AND m.removed_at IS NULL JOIN labs l ON l.id = m.lab_id AND l.state = 'active'
    WHERE u.email = :email AND u.state <> 'revoked' AND l.id = :lab
      AND NOT EXISTS (SELECT 1 FROM lab_members o WHERE o.lab_id = l.id AND o.user_id <> u.id AND o.removed_at IS NULL)),
  :now, :now, :expires);
