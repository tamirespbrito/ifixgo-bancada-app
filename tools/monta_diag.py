"""Monta o diagnóstico completo do programa a partir da bancada do site, sem nada de OS.

Pega bancada/index.html do site, tira login, OS, avisos, QR e tudo que salva no banco,
bloqueia as chamadas ao banco e embute o resultado em app/offline.html (aba
"Diagnóstico completo"). O diagnóstico em si (regras, fonte, USB, panic, térmica,
mapa de medições, BoardView) é o mesmo da bancada.

Rode: python tools/monta_diag.py <pasta do site>"""
import json
import os
import re
import sys

site = sys.argv[1]
src = open(os.path.join(site, "bancada", "index.html"), encoding="utf-8").read()


def troca(s, velho, novo, conta=1):
    assert s.count(velho) >= 1, "não achei: " + velho[:80]
    return s.replace(velho, novo, conta)


# 1) antes de qualquer script: sem banco, sem login
pre = """<base href="https://ifixgo.com.br/bancada/">
<script>
window.IFG_OFFLINE = true;
(function(){ var f = window.fetch;
  window.fetch = function(u){ var x = String(u && u.url || u);
    if (/supabase\\.co|\\/rest\\/v1\\/|\\/auth\\/v1\\/|\\/storage\\/v1\\//.test(x)) return Promise.reject(new Error("sem banco no programa"));
    return f.apply(this, arguments); };
})();
try { localStorage.setItem("ifg_banc_manter", "1"); } catch(e) {}
</script>
<style>
#sair,#sino,#btQR,#btNovaOS,#tabbar,.tabbar,#voltar,header,#salvar,#salvar2,#laudoCk,#relMsg,#appBox,
.card:has(#osNum),.fichap:has(#tfotos),#termHist,
[data-tab="telaOS"],[data-ir="os"],[data-ir="dash"],[data-ir="bib"],[data-ir="ia"],[data-ir="valid"],
[data-ir="stat"],[data-ir="peca"],[data-ir="esq"],[data-ir="cabo"],header .logo{display:none!important}
:root{--tabh:0px!important;--font:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif!important;--grey:#F2F2F4!important;--grey-2:#E4E4E7!important;--muted:#666!important}
/* mesmo visual das telas do programa (Aparelho e bateria) */
body{font-size:15px!important;line-height:1.45!important}
h1{font-weight:700!important;font-size:26px!important}
h2,h3{font-weight:600!important}
.card{border-radius:16px!important;padding:16px!important}
.btn{border-radius:12px!important;font-weight:600!important;font-size:14px!important;min-height:40px!important;padding:9px 16px!important}
input,select,textarea{border-radius:10px!important;font-family:var(--font)!important}
[data-ir="board"]{display:none!important}
/* painel da análise no formato dos cartões de bateria do programa */
.painel{background:none!important;padding:0!important}
.painel .eyebrow,.painel .fig,.painel .leg{background:var(--grey)}
.painel .eyebrow{margin:0!important;padding:16px 16px 0!important;border-radius:16px 16px 0 0}
.painel .fig{padding:6px 16px 0}.painel .leg{padding:6px 16px 14px;border-radius:0 0 16px 16px;margin:0 0 12px!important}
.dir,.cli,.ev{background:var(--grey)!important;border-radius:16px!important;padding:16px 18px!important;margin:0 0 12px!important}
.dir .tg{font-size:13px!important;color:var(--muted)}
.dir h2{font-size:24px!important;font-weight:700!important;margin:4px 0 8px!important}
#finds{background:var(--grey);border-radius:16px;padding:2px 18px;margin:0 0 12px}#finds:empty{display:none}
.find{border-top:1px solid var(--grey-2)!important}.find:first-child{border-top:0!important}
.cli{border-left:0!important}
.ev .topo{flex-direction:row-reverse;justify-content:space-between;align-items:center!important}
.ev .anel{width:92px!important;height:92px!important}
.ev .anel i{font-size:21px!important;font-weight:700!important;color:var(--ink)!important}
.ev .topo div b{font-size:22px!important;font-weight:700!important;margin-bottom:4px}
.ev .topo div small.rot{display:block;font-size:13px;color:var(--muted);margin-bottom:2px}
.ev ul{gap:0!important}
.ev li{border-top:1px solid var(--grey-2)}.ev li:first-child{border-top:0}
.ev li label{padding:11px 0!important;font-size:15px!important}
.ev li .nm{color:var(--ink)!important}
.ev li .pt{font-weight:700;font-size:14px!important;color:#9a9a9e!important}
.ev li.feito .pt{color:var(--ok)!important}
.ev li input{width:17px!important;height:17px!important}
.barra{display:none!important}
#relCartao{display:none!important}
.cabf{padding-top:22px}
</style>
"""
src = troca(src, "<head>", "<head>\n" + pre)
# 2) entra direto, sem tela de login
src = troca(src, 'if (S.tok && S.uid) { perfil().catch(function(){ $("login").hidden=false; }); }',
            'S = { tok:null, ref:null, uid:"programa", nome:"Técnico", adm:false }; setTimeout(abre, 0);')
src = re.sub(r'(function abre\(\)\{.*?)\n  carregaOS\(\);', r'\1\n  /* programa: sem OS */', src, count=1, flags=re.S)
src = troca(src, 'cabeca("telaMenu", "Olá, " + String(S.nome).split(" ")[0],',
            'cabeca("telaMenu", "Diagnóstico completo",')
src = troca(src, 'ADM ? "você vê todas as OS da oficina" : "escolha por onde começar");',
            '"escolha por onde começar");')
# 3) scripts do site que não existem no programa
src = troca(src, "function relAplica(r, diz){", "window.relAplica = relAplica;   /* o programa manda o aparelho lido no cabo */\nfunction relAplica(r, diz){")
# anel da evidência igual ao da bateria: traço grosso, fundo cinza claro e o número em %
src = troca(src, "var R = 38, cir = 2 * Math.PI * R;", "var R = 34, cir = 2 * Math.PI * R;")
src = troca(src, "'<circle cx=\"42\" cy=\"42\" r=\"'+R+'\" fill=\"none\" stroke=\"#E4E4E4\" stroke-width=\"4\"/>'",
            "'<circle cx=\"42\" cy=\"42\" r=\"'+R+'\" fill=\"none\" stroke=\"#E2E2E6\" stroke-width=\"9\"/>'")
src = troca(src, "stroke=\"'+fx[1]+'\" stroke-width=\"4\" stroke-linecap=\"round\"",
            "stroke=\"'+fx[1]+'\" stroke-width=\"9\" stroke-linecap=\"round\"")
# saúde da análise: rótulo, título colorido e o anel à direita, como o cartão da bateria
src = troca(src, "'<i>'+n+'<small>de 100</small></i></div><div><b>'+fx[2]+'</b><span>'",
            "'<i>'+n+'%</i></div><div><small class=\"rot\">Evidência da análise</small><b style=\"color:'+fx[1]+'\">'+fx[2]+'</b><span>'")
src = troca(src, "'<span class=\"tg lv-'+topo.lv+'\">'+L[topo.lv]+' · direção principal</span><h2>'",
            "'<span class=\"tg\">Direção principal</span><h2 class=\"lv-'+topo.lv+'\">'")
src = src.replace("Se a OS foi encontrada, o modelo e a queixa já vêm preenchidos.", "Com o aparelho no cabo, o modelo e a bateria já vêm preenchidos.")
src = re.sub(r'<script src="/app-instalar\.js"[^>]*></script>', "", src)
src = re.sub(r'<link rel="manifest"[^>]*>', "", src)
src = re.sub(r'<link href="https://fonts\.googleapis\.com[^>]*>', "", src)

dest = os.path.join(os.path.dirname(__file__), "..", "app", "offline.html")
html = open(dest, encoding="utf-8").read()
bloco = "<script id=\"diagFonte\">window.DIAG_HTML = " + json.dumps(src).replace("<", "\\u003c") + ";</script>"
html = re.sub(r'<script id="diagFonte">.*?</script>', lambda m: bloco, html, flags=re.S) if 'id="diagFonte"' in html \
    else html.replace("</body>", bloco + "\n</body>", 1)
open(dest, "w", encoding="utf-8").write(html)

print("diagnóstico embutido:", len(src), "caracteres")
