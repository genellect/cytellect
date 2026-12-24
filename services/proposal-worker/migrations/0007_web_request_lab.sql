-- The name of the lab, as the person who asks to use the Web service writes it: the owner approves the request with one
-- button and types nothing. NULL without an open request. Additive only: the previous Worker ignores the column.
ALTER TABLE users ADD COLUMN web_requested_lab TEXT CHECK (web_requested_lab IS NULL OR length(web_requested_lab) BETWEEN 1 AND 80);
