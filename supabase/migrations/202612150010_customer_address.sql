-- Endereço principal do cliente (usado no leva e traz). Preenchido pela equipe ou pela IA após a confirmação
-- de um agendamento com busca. Isolamento por tenant continua garantido pelas políticas RLS já existentes da tabela.
ALTER TABLE public.customers
  ADD COLUMN IF NOT EXISTS address_line TEXT;

ALTER TABLE public.customers
  DROP CONSTRAINT IF EXISTS customers_address_line_length;

ALTER TABLE public.customers
  ADD CONSTRAINT customers_address_line_length
  CHECK (address_line IS NULL OR char_length(address_line) BETWEEN 5 AND 500);
