"""Transforma app/offline.html na edição pública (roda só na montagem da versão pública).
Tira o diagnóstico da Bancada embutido (que vem do site e do sistema da iFix Go) e marca a edição."""
import re, sys
p = sys.argv[1] if len(sys.argv) > 1 else "app/offline.html"
s = open(p, encoding="utf-8").read()
n = len(s)
s = re.sub(r'<script id="diagFonte">.*?</script>', "", s, flags=re.S)
s = s.replace("<head>", '<head>\n<script>window.EDICAO="publica";</script>', 1)
open(p, "w", encoding="utf-8").write(s)
print("edição pública: %d -> %d bytes" % (n, len(s)))
