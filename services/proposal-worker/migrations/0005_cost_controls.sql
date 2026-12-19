-- Cost controls (docs/drafts/cost-controls/plan.md §6.2). Additive only: existing rows
-- and the settle_reservation trigger stay as they are, and the previous Worker, whose
-- INSERTs name their columns, keeps working with these columns present.
-- `device` is the SHA-256 hash of the device token, never the token itself. Times are
-- UTC epoch milliseconds. No research content is recorded.
ALTER TABLE reservations ADD COLUMN device TEXT;
CREATE INDEX reservations_device ON reservations (device, month);
ALTER TABLE settlements ADD COLUMN device TEXT;
-- When the hold was taken (copied from the reservation) and when it was settled.
ALTER TABLE settlements ADD COLUMN requested_at INTEGER;
ALTER TABLE settlements ADD COLUMN created_at INTEGER;
-- Cache writes as the provider reported them. They are already part of input_tokens and
-- priced there; this column only keeps them apart for the caching decision (§6.7).
ALTER TABLE settlements ADD COLUMN cache_write_tokens INTEGER;
CREATE INDEX settlements_device ON settlements (device, month);
-- Owner notices: the shares of the budget ('50', '80', '100') at most once per month, and each
-- budget incident at most once ('incident:' and the incident's settlement id, under that
-- settlement's month). A row is claimed before its mail is sent (attempted_at) and completed
-- by sent_at; a row without sent_at (a failed or unfinished send) is sent again on a later
-- occasion once its claim has gone stale (10 minutes).
CREATE TABLE budget_notices (
  month TEXT NOT NULL,
  threshold TEXT NOT NULL CHECK (threshold IN ('50', '80', '100') OR (threshold GLOB 'incident:?*' AND length(threshold) <= 100)),
  attempted_at INTEGER NOT NULL DEFAULT 0,
  sent_at INTEGER,
  PRIMARY KEY (month, threshold)
);
