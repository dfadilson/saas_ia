-- Bloco C: conexão do WhatsApp por tenant via QR Code (Evolution API).
-- Cada tenant tem no máximo um canal EVOLUTION_API. O estado de conexão é escrito
-- apenas pelo backend (service_role); o segredo do webhook continua sendo guardado
-- somente como hash e nunca é exposto ao papel authenticated.

ALTER TABLE public.whatsapp_channels
  ADD COLUMN connection_status TEXT NOT NULL DEFAULT 'DISCONNECTED'
    CONSTRAINT whatsapp_channels_connection_status_check
    CHECK (connection_status IN ('DISCONNECTED', 'CONNECTING', 'CONNECTED')),
  ADD COLUMN connection_updated_at TIMESTAMPTZ;

-- Se esta linha falhar, existe mais de um canal EVOLUTION_API para o mesmo tenant:
-- desative/remova o excedente e rode a migration novamente.
CREATE UNIQUE INDEX whatsapp_channels_one_evolution_per_tenant_idx
  ON public.whatsapp_channels (tenant_id)
  WHERE provider = 'EVOLUTION_API';

-- Provisionamento e atualização de status são operações de backend com filtro explícito de tenant_id.
GRANT INSERT, UPDATE ON TABLE public.whatsapp_channels TO service_role;

-- A equipe do tenant pode ler o estado (RLS existente), nunca o hash do segredo.
GRANT SELECT (connection_status, connection_updated_at) ON public.whatsapp_channels TO authenticated;
