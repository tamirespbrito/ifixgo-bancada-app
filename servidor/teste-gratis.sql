-- iFix Go Bancada · atualização: cadastro obrigatório e teste grátis de 7 dias
-- Rode DEPOIS do 1-licencas.sql. Pode rodar de novo sem estragar nada.

alter table public.licencas add column if not exists loja     text;
alter table public.licencas add column if not exists whatsapp text;
alter table public.licencas add column if not exists cidade   text;

-- plano 'teste' = 7 dias grátis do cadastro; 'mensal' = assinante
create index if not exists licencas_maquina on public.licencas (maquina);
create unique index if not exists licencas_um_teste_por_email
  on public.licencas (lower(email)) where plano = 'teste';
