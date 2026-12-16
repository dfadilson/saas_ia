-- Bloco K1: WhatsApp profile photo of each contact (temporary CDN link refreshed by the webhook).
ALTER TABLE public.customers
  ADD COLUMN IF NOT EXISTS profile_picture_url TEXT
    CHECK (profile_picture_url IS NULL OR (profile_picture_url LIKE 'https://%' AND length(profile_picture_url) <= 2000)),
  ADD COLUMN IF NOT EXISTS profile_picture_checked_at TIMESTAMPTZ;

COMMENT ON COLUMN public.customers.profile_picture_url IS
  'Temporary WhatsApp CDN URL of the contact photo; refreshed at most once a day by the webhook. NULL when the contact has no public photo.';
