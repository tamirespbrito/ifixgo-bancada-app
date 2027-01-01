// iFix Go Bancada · Edge Function "mp-webhook"
// Endereço para colar no Mercado Pago > Suas integrações > Webhooks:
//   https://alqxzqxddyrqsedrkiic.supabase.co/functions/v1/mp-webhook
// Eventos: "Planos e assinaturas" (subscription_preapproval e subscription_authorized_payment).
// Segredos: MP_ACCESS_TOKEN (obrigatório) e MP_WEBHOOK_SECRET (assinatura secreta do webhook, recomendado).
// Em Function > Settings, desligue "Verify JWT".
// Nada do aviso é aceito como verdade: a assinatura é sempre relida na API do Mercado Pago.
import { createClient } from "npm:@supabase/supabase-js@2";

const sb = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, {
  auth: { persistSession: false },
});
const TOLERANCIA_DIAS = 3;

async function mp(caminho: string) {
  const r = await fetch("https://api.mercadopago.com" + caminho, {
    headers: { Authorization: "Bearer " + (Deno.env.get("MP_ACCESS_TOKEN") || "") },
  });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error("Mercado Pago " + r.status);
  return j;
}

async function hmacHex(chave: string, texto: string) {
  const k = await crypto.subtle.importKey("raw", new TextEncoder().encode(chave), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const s = new Uint8Array(await crypto.subtle.sign("HMAC", k, new TextEncoder().encode(texto)));
  return Array.from(s).map((x) => x.toString(16).padStart(2, "0")).join("");
}

async function assinaturaValida(req: Request, dataId: string) {
  const segredo = Deno.env.get("MP_WEBHOOK_SECRET");
  if (!segredo) return true; // sem segredo configurado: segue, pois tudo é relido na API
  const xs = req.headers.get("x-signature") || "";
  const rid = req.headers.get("x-request-id") || "";
  const partes = Object.fromEntries(xs.split(",").map((p) => p.trim().split("=", 2) as [string, string]));
  if (!partes.ts || !partes.v1) return false;
  let manifesto = "";
  if (dataId) manifesto += `id:${dataId.toLowerCase()};`;
  if (rid) manifesto += `request-id:${rid};`;
  manifesto += `ts:${partes.ts};`;
  return (await hmacHex(segredo, manifesto)) === partes.v1;
}

async function sincroniza(pre: any) {
  const ref = String(pre.external_reference || "");
  let q = sb.from("licencas").select("*");
  q = ref ? q.eq("id", ref) : q.eq("mp_preapproval", pre.id);
  const { data: lic } = await q.maybeSingle();
  if (!lic) return;
  const upd: Record<string, unknown> = { mp_preapproval: pre.id, mp_status: pre.status };
  if (pre.status === "authorized") {
    const prox = pre.next_payment_date ? new Date(pre.next_payment_date) : new Date(Date.now() + 31 * 864e5);
    const ate = new Date(prox.getTime() + TOLERANCIA_DIAS * 864e5);
    const atual = lic.valido_ate ? new Date(lic.valido_ate) : new Date(0);
    upd.valido_ate = (ate > atual ? ate : atual).toISOString();
    if (lic.status !== "bloqueada") upd.status = "ativa";
    upd.plano = "mensal";
  } else if (pre.status === "cancelled") {
    if (lic.status !== "bloqueada") upd.status = "cancelada";
  }
  await sb.from("licencas").update(upd).eq("id", lic.id);
  await sb.from("licenca_eventos").insert({ licenca: lic.id, tipo: "mp_" + pre.status, dados: { next: pre.next_payment_date } });
}

Deno.serve(async (req) => {
  const url = new URL(req.url);
  let corpo: any = {};
  try { corpo = await req.json(); } catch { /* alguns avisos vêm só na URL */ }
  const tipo = String(corpo.type || corpo.topic || url.searchParams.get("type") || url.searchParams.get("topic") || "");
  const id = String(corpo?.data?.id || url.searchParams.get("data.id") || url.searchParams.get("id") || "");
  try {
    if (!id) return new Response("sem id", { status: 200 });
    if (!(await assinaturaValida(req, url.searchParams.get("data.id") || id))) return new Response("assinatura inválida", { status: 401 });
    if (tipo.includes("preapproval") && !tipo.includes("authorized_payment")) {
      await sincroniza(await mp("/preapproval/" + id));
    } else if (tipo.includes("authorized_payment")) {
      const pg = await mp("/authorized_payments/" + id);
      if (pg.preapproval_id) await sincroniza(await mp("/preapproval/" + pg.preapproval_id));
    }
  } catch (e) {
    console.error(e);
    return new Response("erro", { status: 500 }); // o Mercado Pago tenta de novo
  }
  return new Response("ok", { status: 200 });
});
