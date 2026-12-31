-- Ends every browser session of a person of staging: `python3 scripts/cloud_setup.py check-person --revoke` fills in the values. The relay
-- takes none with `revoked_at` (webSession of src/auth-store.ts). The person stays in the lab.
UPDATE web_sessions SET revoked_at = :now WHERE user_id = (SELECT id FROM users WHERE email = :email) AND revoked_at IS NULL;
