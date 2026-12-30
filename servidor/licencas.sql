-- iFix Go Bancada · licenças por assinatura
-- Cole tudo no Supabase > SQL Editor > New query > Run. Pode rodar de novo sem estragar nada.

create extension if not exists pgcrypto;

-- Chave no formato IFG-XXXX-XXXX-XXXX-XXXX (sem letras que confundem: 0/O, 1/I/L)
create or replace function public.licenca_gera_chave() returns text
language plpgsql volatile as $$
declare
  alfabeto text := 'ABCDEFGHJKMNPQRSTUVWXYZ23456789';
  b bytea := gen_random_bytes(16);
  s text := 'IFG';
  i int;
begin
  for i in 0..15 loop
    if i % 4 = 0 then s := s || '-'; end if;
    s := s || substr(alfabeto, (get_byte(b, i) % length(alfabeto)) + 1, 1);
  end loop;
  return s;
end $$;

create table if not exists public.licencas (
  id             uuid primary key default gen_random_uuid(),
  chave          text unique not null default public.licenca_gera_chave(),
  email          text not null,
  nome           text,
  plano          text not null default 'mensal',
  status         text not null default 'pendente'
                 check (status in ('pendente','ativa','cancelada','bloqueada')),
  valido_ate     timestamptz,
  maquina        text,            -- impressão digital do computador (1 por chave)
  maquina_nome   text,
  ativada_em     timestamptz,
  ultimo_acesso  timestamptz,
  mp_preapproval text unique,     -- id da assinatura no Mercado Pago
  mp_status      text,
  obs            text,
  criado_em      timestamptz not null default now()
);
create index if not exists licencas_email on public.licencas (lower(email));

create table if not exists public.licenca_eventos (
  id       bigserial primary key,
  licenca  uuid references public.licencas(id) on delete cascade,
  tipo     text not null,
  dados    jsonb,
  em       timestamptz not null default now()
);

create table if not exists public.licenca_config (
  id            int primary key default 1 check (id = 1),
  plano_nome    text not null default 'iFix Go Bancada Pro',
  preco_mensal  numeric(10,2),
  vendas_ativas boolean not null default false,
  atualizado_em timestamptz not null default now()
);
insert into public.licenca_config (id) values (1) on conflict (id) do nothing;

-- Segurança: só administrador ativo mexe nas licenças pelo admin do site.
-- O programa e o Mercado Pago falam com as Edge Functions, que usam a chave de serviço no servidor.
create or replace function public.licenca_eh_admin() returns boolean
language sql stable security definer set search_path = public as $$
  select exists (select 1 from public.perfis p where p.id = auth.uid() and p.perfil = 'admin' and p.ativo)
$$;

alter table public.licencas        enable row level security;
alter table public.licenca_eventos enable row level security;
alter table public.licenca_config  enable row level security;

drop policy if exists licencas_admin on public.licencas;
create policy licencas_admin on public.licencas for all to authenticated
  using (public.licenca_eh_admin()) with check (public.licenca_eh_admin());

drop policy if exists licenca_eventos_admin on public.licenca_eventos;
create policy licenca_eventos_admin on public.licenca_eventos for select to authenticated
  using (public.licenca_eh_admin());

drop policy if exists licenca_config_ler on public.licenca_config;
create policy licenca_config_ler on public.licenca_config for select to anon, authenticated using (true);
drop policy if exists licenca_config_admin on public.licenca_config;
create policy licenca_config_admin on public.licenca_config for update to authenticated
  using (public.licenca_eh_admin()) with check (public.licenca_eh_admin());

revoke all on public.licencas, public.licenca_eventos from anon;
