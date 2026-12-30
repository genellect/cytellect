-- Puts a person in a lab of staging, whose admin page has no address: `python3 scripts/cloud_setup.py person` fills in the values.
-- The same rows as joinLab of src/auth-store.ts, in one import of D1, which keeps all of it or nothing. The unique index of
-- lab_members refuses a person who is in another lab. The lab is made only where there is none with the number.
INSERT INTO users (email, state, created_at) VALUES (:email, 'pending', :now) ON CONFLICT (email) DO NOTHING;
INSERT INTO labs (id, name, created_at) SELECT :lab, :name, :now WHERE NOT EXISTS (SELECT 1 FROM labs WHERE id = :lab);
DELETE FROM web_sessions WHERE user_id = (SELECT id FROM users WHERE email = :email)
  AND NOT EXISTS (SELECT 1 FROM lab_members m WHERE m.user_id = web_sessions.user_id AND m.removed_at IS NULL);
INSERT INTO lab_members (lab_id, user_id, role, joined_at)
  VALUES (:lab, (SELECT id FROM users WHERE email = :email),
    CASE WHEN EXISTS (SELECT 1 FROM lab_members WHERE lab_id = :lab AND removed_at IS NULL) THEN 'member' ELSE 'owner' END, :now)
  ON CONFLICT (lab_id, user_id) DO UPDATE SET role = excluded.role, joined_at = excluded.joined_at, removed_at = NULL WHERE removed_at IS NOT NULL;
