BEGIN;

-- Keep the integer user_id used by existing session foreign keys and protobuf.
-- userid is the user-facing email identifier; NULL supports legacy seed users.
ALTER TABLE public.users
  ADD COLUMN IF NOT EXISTS userid text,
  ADD COLUMN IF NOT EXISTS userpi text,
  ADD COLUMN IF NOT EXISTS tailnet_magicdns text,
  ADD COLUMN IF NOT EXISTS tailnet_ipv4 inet CHECK (family(tailnet_ipv4) = 4),
  ADD COLUMN IF NOT EXISTS tailnet_ipv6 inet CHECK (family(tailnet_ipv6) = 6),
  ADD COLUMN IF NOT EXISTS user_created timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
  ADD COLUMN IF NOT EXISTS user_active boolean NOT NULL DEFAULT true;

CREATE UNIQUE INDEX IF NOT EXISTS users_userid_unique ON public.users (userid);

COMMENT ON COLUMN public.users.userid IS 'Email identifier; user_id remains the internal numeric key.';
COMMENT ON COLUMN public.users.userpi IS 'Assigned Raspberry Pi hostname.';
COMMENT ON COLUMN public.users.user_created IS 'Registration timestamp with timezone; display in the client timezone.';

COMMIT;
