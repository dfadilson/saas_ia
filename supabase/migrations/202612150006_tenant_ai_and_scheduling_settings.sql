-- Bloco H: per-establishment AI and scheduling settings.
-- ai_auto_resume_minutes: NULL = never; otherwise an idle chat in human handoff goes back to the AI
-- after this many minutes without any message (10 min, 30 min or 24 h).
-- appointment_buffer_minutes: gap kept after each appointment so late customers do not push the next one.
ALTER TABLE public.tenants
  ADD COLUMN IF NOT EXISTS ai_auto_resume_minutes INTEGER
    CHECK (ai_auto_resume_minutes IS NULL OR ai_auto_resume_minutes IN (10, 30, 1440)),
  ADD COLUMN IF NOT EXISTS appointment_buffer_minutes SMALLINT NOT NULL DEFAULT 10
    CHECK (appointment_buffer_minutes BETWEEN 0 AND 120);

GRANT UPDATE (ai_auto_resume_minutes, appointment_buffer_minutes) ON public.tenants TO service_role;

COMMENT ON COLUMN public.tenants.ai_auto_resume_minutes IS
  'Idle minutes before a chat in HUMAN_HANDOFF returns to AI_ACTIVE on the next customer message; NULL never resumes automatically.';
COMMENT ON COLUMN public.tenants.appointment_buffer_minutes IS
  'Minutes reserved after each appointment before the same professional can take another.';
