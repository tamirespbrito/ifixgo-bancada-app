// iFix Go Bancada · Edge Function "licenca"
// Ações (POST JSON): cadastro | validar | assinar | retorno | preco
// Segredos no Supabase > Edge Functions > Secrets:
//   LICENCA_CHAVE_PRIVADA  (semente Ed25519 em base64, gerada no Mac do administrador)
//   MP_ACCESS_TOKEN        (Mercado Pago > Suas integrações > Credenciais de produção > Access Token)
// SUPABASE_URL e SUPABASE_SERVICE_ROLE_KEY já existem nas Edge Functions.
// Em Function > Settings, desligue "Verify JWT" (o programa e a página chamam sem login).
import { createClient } from "npm:@supabase/supabase-js@2";
import nacl from "npm:tweetnacl@1.0.3";

const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "authorization, apikey, content-type, x-client-info",
  "Access-Control-Allow-Methods": "POST, OPTIONS",
};
const SITE = "https://www.ifixgo.com.br";
const TOLERANCIA_DIAS = 3; // depois da data da próxima cobrança, antes de vencer
const DIAS_TESTE = 7;

const sb = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, {
  auth: { persistSession: false },
});

function b64dec(s: string): Uint8Array {
  return Uint8Array.from(atob(s.trim()), (c) => c.charCodeAt(0));
}
function b64url(b: Uint8Array): string {
  let s = "";
  b.forEach((x) => (s += String.fromCharCode(x)));
  return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}
let PAR: nacl.SignKeyPair | null = null;
function par(): nacl.SignKeyPair {
  if (!PAR) PAR = nacl.sign.keyPair.fromSeed(b64dec(Deno.env.get("LICENCA_CHAVE_PRIVADA") || ""));
  return PAR;
}
function assina(obj: unknown): string {
  const corpo = b64url(new TextEncoder().encode(JSON.stringify(obj)));
  const sig = nacl.sign.detached(new TextEncoder().encode(corpo), par().secretKey);
  return corpo + "." + b64url(sig);
}
function resp(dados: unknown, status = 200) {
  return new Response(JSON.stringify(dados), { status, headers: { ...CORS, "Content-Type": "application/json" } });
}
const erro = (msg: string, status = 400) => resp({ ok: false, erro: msg }, status);

async function mp(caminho: string, init: RequestInit = {}) {
  const r = await fetch("https://api.mercadopago.com" + caminho, {
    ...init,
    headers: {
      Authorization: "Bearer " + (Deno.env.get("MP_ACCESS_TOKEN") || ""),
      "Content-Type": "application/json",
      ...(init.headers || {}),
    },
  });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error("Mercado Pago " + r.status + ": " + (j.message || JSON.stringify(j).slice(0, 200)));
  return j;
}

// Atualiza a licença a partir da assinatura do Mercado Pago (fonte da verdade)
export async function sincroniza(pre: any) {
  const ref = String(pre.external_reference || "");
  let q = sb.from("licencas").select("*");
  q = ref ? q.eq("id", ref) : q.eq("mp_preapproval", pre.id);
  const { data: lic } = await q.maybeSingle();
  if (!lic) return null;
  const upd: Record<string, unknown> = { mp_preapproval: pre.id, mp_status: pre.status };
  if (pre.status === "authorized") {
    const prox = pre.next_payment_date ? new Date(pre.next_payment_date) : new Date(Date.now() + 31 * 864e5);
    const ate = new Date(prox.getTime() + TOLERANCIA_DIAS * 864e5);
    const atual = lic.valido_ate ? new Date(lic.valido_ate) : new Date(0);
    upd.valido_ate = (ate > atual ? ate : atual).toISOString();
    if (lic.status !== "bloqueada") upd.status = "ativa";
    upd.plano = "mensal";
  } else if (pre.status === "cancelled") {
    if (lic.status !== "bloqueada") upd.status = "cancelada"; // vale até valido_ate, depois expira
  }
  await sb.from("licencas").update(upd).eq("id", lic.id);
  await sb.from("licenca_eventos").insert({ licenca: lic.id, tipo: "mp_" + pre.status, dados: { next: pre.next_payment_date } });
  return { ...lic, ...upd };
}

function valeAgora(l: any) {
  return (l.status === "ativa" || l.status === "cancelada") && l.valido_ate && new Date(l.valido_ate) > new Date();
}

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: CORS });
  if (req.method !== "POST") return erro("Use POST", 405);
  let b: any;
  try {
    b = await req.json();
  } catch {
    return erro("Corpo inválido");
  }
  try {
    if (b.acao === "preco") {
      const { data: c } = await sb.from("licenca_config").select("plano_nome,preco_mensal,vendas_ativas").eq("id", 1).maybeSingle();
      return resp({ ok: true, ...c });
    }

    if (b.acao === "cadastro") {
      const email = String(b.email || "").trim().toLowerCase();
      const nome = String(b.nome || "").trim().slice(0, 80);
      const loja = String(b.loja || "").trim().slice(0, 80);
      const whatsapp = String(b.whatsapp || "").replace(/[^\d+]/g, "").slice(0, 20);
      const cidade = String(b.cidade || "").trim().slice(0, 80);
      if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email) || email.length > 120) return erro("E-mail inválido.");
      if (nome.length < 2) return erro("Coloque seu nome.");
      if (loja.length < 2) return erro("Coloque o nome da loja.");
      if (whatsapp.replace(/\D/g, "").length < 10) return erro("Coloque o WhatsApp com DDD.");
      if (cidade.length < 2) return erro("Coloque a cidade.");
      const { data: ja } = await sb.from("licencas").select("id").ilike("email", email).limit(1);
      if (ja && ja.length) {
        return erro("Este e-mail já tem cadastro. Use a chave que recebeu no cadastro ou fale com a iFix Go pelo WhatsApp.", 409);
      }
      const ate = new Date(Date.now() + DIAS_TESTE * 864e5).toISOString();
      const { data: l, error } = await sb.from("licencas")
        .insert({ email, nome, loja, whatsapp, cidade, plano: "teste", status: "ativa", valido_ate: ate, obs: "Cadastro no site (teste grátis)" })
        .select("chave,valido_ate").single();
      if (error) {
        if (String(error.message || "").includes("duplicate")) return erro("Este e-mail já tem cadastro.", 409);
        throw error;
      }
      return resp({ ok: true, chave: l.chave, valido_ate: l.valido_ate, dias: DIAS_TESTE });
    }

    if (b.acao === "validar") {
      const chave = String(b.chave || "").toUpperCase().replace(/\s+/g, "");
      const maquina = String(b.maquina || "");
      if (!/^IFG(-[A-Z0-9]{4}){4}$/.test(chave)) return erro("Chave em formato inválido.");
      if (!/^[a-f0-9]{32,64}$/.test(maquina)) return erro("Identificação do computador inválida.");
      const { data: l } = await sb.from("licencas").select("*").eq("chave", chave).maybeSingle();
      if (!l) return erro("Chave não encontrada.", 404);
      if (l.status === "bloqueada") return erro("Esta chave foi bloqueada. Fale com a iFix Go.", 403);
      const agora = new Date().toISOString();
      if (!l.maquina && l.plano === "teste") {
        const { data: outro } = await sb.from("licencas").select("id").eq("maquina", maquina).eq("plano", "teste").neq("id", l.id).limit(1);
        if (outro && outro.length) return erro("Este computador já usou o teste grátis. Assine o Plano Pro para continuar.", 403);
      }
      if (!l.maquina) {
        await sb.from("licencas").update({ maquina, maquina_nome: String(b.nome_maquina || "").slice(0, 80), ativada_em: agora }).eq("id", l.id);
        await sb.from("licenca_eventos").insert({ licenca: l.id, tipo: "ativada", dados: { nome: b.nome_maquina } });
        l.maquina = maquina;
      } else if (l.maquina !== maquina) {
        return erro("Esta chave já está ativada em outro computador. Peça à iFix Go para liberar a troca.", 409);
      }
      await sb.from("licencas").update({ ultimo_acesso: agora }).eq("id", l.id);
      const ok = !!valeAgora(l);
      const comprovante = assina({ v: 1, c: chave.slice(-4), m: maquina, p: l.plano, ate: l.valido_ate, em: agora, ok });
      return resp({ ok, status: l.status, plano: l.plano, valido_ate: l.valido_ate, comprovante });
    }

    if (b.acao === "assinar") {
      const email = String(b.email || "").trim().toLowerCase();
      if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email) || email.length > 120) return erro("E-mail inválido.");
      const { data: c } = await sb.from("licenca_config").select("*").eq("id", 1).maybeSingle();
      if (!c?.vendas_ativas || !c?.preco_mensal) return erro("As assinaturas ainda não estão abertas.", 503);
      const umaHora = new Date(Date.now() - 3600e3).toISOString();
      const { count } = await sb.from("licencas").select("id", { count: "exact", head: true })
        .eq("email", email).eq("status", "pendente").gte("criado_em", umaHora);
      if ((count || 0) >= 5) return erro("Muitas tentativas. Tente de novo em uma hora.", 429);
      // quem já tem cadastro (teste) continua com a mesma chave depois de assinar
      const { data: existentes } = await sb.from("licencas").select("*").ilike("email", email)
        .neq("status", "bloqueada").order("criado_em", { ascending: false }).limit(1);
      let l = existentes && existentes[0];
      if (!l) {
        const r = await sb.from("licencas").insert({ email, nome: String(b.nome || "").slice(0, 80) || null }).select().single();
        if (r.error) throw r.error;
        l = r.data;
      }
      const pre = await mp("/preapproval", {
        method: "POST",
        body: JSON.stringify({
          reason: c.plano_nome,
          external_reference: l.id,
          payer_email: email,
          auto_recurring: { frequency: 1, frequency_type: "months", transaction_amount: Number(c.preco_mensal), currency_id: "BRL" },
          back_url: SITE + "/bancada-app/assinatura/",
          status: "pending",
        }),
      });
      await sb.from("licencas").update({ mp_preapproval: pre.id, mp_status: pre.status }).eq("id", l.id);
      return resp({ ok: true, link: pre.init_point });
    }

    if (b.acao === "retorno") {
      const id = String(b.preapproval_id || "");
      if (!/^[A-Za-z0-9_-]{6,64}$/.test(id)) return erro("Assinatura inválida.");
      const pre = await mp("/preapproval/" + id);
      const l = await sincroniza(pre);
      if (!l) return erro("Assinatura não encontrada.", 404);
      if (pre.status === "authorized" && valeAgora(l)) {
        return resp({ ok: true, chave: l.chave, valido_ate: l.valido_ate, email: l.email });
      }
      return resp({ ok: false, aguardando: true, status: pre.status });
    }

    return erro("Ação desconhecida.");
  } catch (e) {
    console.error(e);
    return erro("Erro no servidor: " + (e instanceof Error ? e.message : String(e)), 500);
  }
});
