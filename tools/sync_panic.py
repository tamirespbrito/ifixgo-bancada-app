"""Copia o leitor de panic da bancada (bancada/index.html) para academy/panic-leitor.js,
que a tela do Analisador do Academy usa. Assim os dois usam as mesmas regras.
Rode: python tools/sync_panic.py <pasta do site>"""
import os
import sys

src = open(os.path.join(sys.argv[1], "bancada", "index.html"), encoding="utf-8").read()


def entre(a, b):
    i = src.index(a)
    return src[i:src.index(b, i)]


partes = [
    entre("var ERROS_RESTORE = [", "function regrasIp("),
    entre("function lePanic(bruto){", "/* ---------------------------------------------------------------- panics desconhecidos"),
]
k = src.rindex("var IDENT = {")
fim = src.index("};", k) + 2
partes.append("/* identificador do aparelho (ProductType) para o nome que usamos */\nvar IDENT_AP = " + src[k + len("var IDENT = "):fim])
cab = "/* Gerado por tools/sync_panic.py a partir da bancada do site. Não edite aqui. */\n"
dest = os.path.join(sys.argv[1], "academy", "panic-leitor.js")
open(dest, "w", encoding="utf-8").write(cab + "\n".join(partes))
print("panic-leitor.js:", sum(len(p) for p in partes), "caracteres")
