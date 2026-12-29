-- Takes a person out of a lab of staging, whose admin page has no address: `python3 scripts/cloud_setup.py person --remove` fills in
-- the values. The same rows as leaveLab of src/auth-store.ts, in one import of D1, which keeps all of it or nothing. Other than there,
-- the last representative may go: the next person in the lab becomes it. `:joined`: only the membership that was read ends. An import
-- that arrives late does not take out somebody who has been registered again since.
UPDATE lab_members SET removed_at = :now
  WHERE user_id = (SELECT id FROM users WHERE email = :email) AND lab_id = :lab AND joined_at = :joined AND removed_at IS NULL;
DELETE FROM web_sessions WHERE user_id = (SELECT id FROM users WHERE email = :email)
  AND NOT EXISTS (SELECT 1 FROM lab_members m WHERE m.user_id = web_sessions.user_id AND m.removed_at IS NULL);
DELETE FROM user_identities WHERE user_id = (SELECT id FROM users WHERE email = :email)
  AND NOT EXISTS (SELECT 1 FROM lab_members m WHERE m.user_id = user_identities.user_id AND m.removed_at IS NULL);
UPDATE users SET web_requested_at = NULL, web_requested_lab = NULL, web_notified_at = NULL
  WHERE email = :email AND id IN (SELECT user_id FROM lab_members WHERE lab_id = :lab AND removed_at = :now);
