# -*- coding: utf-8 -*-
"""
iFix Go Bancada · programa para Mac e Windows.

Programa independente: a tela vem dentro dele (app/offline.html, um arquivo só, com o
leitor de panic full embutido). Não depende do site, da Bancada nem do Academy, não pede
login e funciona sem internet. A página fala com o aparelho pelo window.pywebview.api.

Lê o aparelho e, quando o técnico confirma na tela, faz ações: reiniciar, desligar, apagar
panic logs, backup, copiar fotos e atualizar/restaurar iOS com versão assinada pela Apple.
Nunca mexe em Buscar iPhone nem contorna Bloqueio de Ativação.
"""
import json
import os
import platform
import sys
import time
import webbrowser

import webview

import leitor
import relatorio
import imeiinfo
import licenca

VERSAO = "2.0.0"
LOJA_APPLE_DEVICES = "ms-windows-store://pdp/?productid=9NP83LWLPZ9K"


def abre_no_sistema(caminho):
    try:
        if platform.system() == "Windows":
            os.startfile(caminho)
        elif platform.system() == "Darwin":
            import subprocess
            subprocess.Popen(["open", caminho])
    except Exception:
        pass


def recurso(nome):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, nome)


def pasta_dados():
    if platform.system() == "Windows":
        raiz = os.environ.get("APPDATA") or os.path.expanduser("~")
    elif platform.system() == "Darwin":
        raiz = os.path.expanduser("~/Library/Application Support")
    else:
        raiz = os.path.expanduser("~/.local/share")
    p = os.path.join(raiz, "iFix Go Bancada")
    os.makedirs(p, exist_ok=True)
    return p


def edicao():
    try:
        with open(recurso("offline.html"), encoding="utf-8") as f:
            return "publica" if 'window.EDICAO="publica"' in f.read(4000) else "empresa"
    except Exception:
        return "empresa"


EDICAO = edicao()
licenca.configura(pasta_dados())


def loja_do_relatorio():
    """Dados da loja do cliente no relatório: só na edição gratuita com plano em dia."""
    if EDICAO != "publica" or not licenca.estado().get("pro"):
        return None
    l = licenca.loja()
    return l if l.get("nome") else None


def _resp(fn):
    try:
        d = fn()
        try:   # garante que a resposta chega à tela (bytes/datas viram texto)
            d = json.loads(json.dumps(d, default=lambda o: o.hex() if isinstance(o, (bytes, bytearray)) else str(o)))
        except Exception:
            pass
        return {"ok": True, "dados": d}
    except leitor.ErroLeitura as e:
        msg = e.msg
        if e.codigo == "sem_driver" and platform.system() == "Windows":
            msg = "Falta o driver da Apple neste PC. Instale o app Apple Devices (Microsoft Store) e abra o programa de novo."
        return {"ok": False, "codigo": e.codigo, "msg": msg}
    except Exception as e:
        return {"ok": False, "codigo": "erro", "msg": "%s: %s" % (type(e).__name__, e)}


class Api:
    """Tudo que a página pode pedir ao programa. O que muda o aparelho só roda depois da confirmação na tela."""

    def versao(self):
        return {"ok": True, "dados": {"versao": VERSAO, "sistema": platform.system(), "edicao": EDICAO}}

    # ----- plano pago (edição gratuita) -----
    def licenca_estado(self, ir_ao_servidor=False):
        return _resp(lambda: licenca.confirma() if ir_ao_servidor else licenca.estado())

    def licenca_ativar(self, chave):
        return _resp(lambda: licenca.confirma(chave))

    def licenca_sair(self):
        return _resp(licenca.sair)

    def loja_cfg(self, acao="ler", texto="{}"):
        def faz():
            if acao == "gravar":
                licenca.grava_loja(json.loads(texto or "{}"))
            l = dict(licenca.loja())
            c = l.pop("logo", None)
            l["tem_logo"] = bool(c and os.path.exists(c))
            if l["tem_logo"]:
                import base64
                tipo = "png" if c.lower().endswith(".png") else "jpeg"
                with open(c, "rb") as f:
                    l["logo_b64"] = "data:image/%s;base64,%s" % (tipo, base64.b64encode(f.read()).decode())
            return l
        return _resp(faz)

    def aparelhos(self):
        return _resp(lambda: leitor.roda(leitor.lista_aparelhos()))

    def ler(self, serial=None):
        return _resp(lambda: leitor.roda(leitor.le_aparelho(serial)))

    def carga(self, serial=None):
        return _resp(lambda: leitor.roda(leitor.le_carga(serial)))

    def panics(self, serial=None):
        return _resp(lambda: leitor.roda(leitor.le_panics(serial)))

    def salvar_relatorio(self, texto):
        def faz():
            rel = json.loads(texto)
            a = rel.get("aparelho") or {}
            nome = "ifixgo-%s-%s-%s.json" % (a.get("identificador") or "aparelho", a.get("serie") or "",
                                             time.strftime("%Y%m%d-%H%M"))
            mesa = os.path.join(os.path.expanduser("~"), "Desktop")
            r = webview.windows[0].create_file_dialog(webview.SAVE_DIALOG,
                                                      directory=mesa if os.path.isdir(mesa) else "",
                                                      save_filename=nome)
            if not r:
                return None
            caminho = r if isinstance(r, str) else r[0]
            with open(caminho, "w", encoding="utf-8") as f:
                json.dump(rel, f, ensure_ascii=False, indent=1)
            return caminho
        return _resp(faz)

    def avisar(self):
        """Um disparador do monitor aconteceu: traz a janela para a frente."""
        def faz():
            j = webview.windows[0]
            try:
                j.restore()
            except Exception:
                pass
            j.on_top = True
            time.sleep(0.4)
            j.on_top = False
            return True
        return _resp(faz)

    def abrir_loja_apple(self):
        def faz():
            if platform.system() == "Windows":
                os.startfile(LOJA_APPLE_DEVICES)  # abre a Microsoft Store no Apple Devices
            else:
                webbrowser.open("https://apps.microsoft.com/detail/9np83lwlpz9k")
            return True
        return _resp(faz)

    # ---------------------------------------------------------------- 1.5: ferramentas
    def testes(self, serial=None):
        def faz():
            d = leitor.roda(leitor.testes_cabo(serial))
            try:
                arq = os.path.join(pasta_dados(), "telas.json")
                try:
                    with open(arq, encoding="utf-8") as f:
                        memo = json.load(f)
                except Exception:
                    memo = {}
                chave = None
                if isinstance(d, dict):
                    chave = (d.get("aparelho") or {}).get("SerialNumber") if isinstance(d.get("aparelho"), dict) else None
                    chave = chave or d.get("serie") or serial
                itens = d.get("itens", []) if isinstance(d, dict) else []
                for it in itens:
                    if it.get("id") == "tela" and it.get("serial") and chave:
                        antes = memo.get(chave)
                        if antes and antes != it["serial"]:
                            it.update(estado="falha", valor="Tela trocada",
                                      detalhe="Na última leitura deste aparelho a tela tinha o serial %s. Agora é %s." % (antes, it["serial"]))
                        elif not antes:
                            memo[chave] = it["serial"]
                            with open(arq, "w", encoding="utf-8") as f:
                                json.dump(memo, f)
            except Exception:
                pass
            return d
        return _resp(faz)

    def _escolhe_arquivo(self, nome):
        mesa = os.path.join(os.path.expanduser("~"), "Desktop")
        r = webview.windows[0].create_file_dialog(webview.SAVE_DIALOG, directory=mesa if os.path.isdir(mesa) else "",
                                                  save_filename=nome)
        if not r:
            return None
        return r if isinstance(r, str) else r[0]

    def _escolhe_pasta(self):
        mesa = os.path.join(os.path.expanduser("~"), "Desktop")
        r = webview.windows[0].create_file_dialog(webview.FOLDER_DIALOG, directory=mesa if os.path.isdir(mesa) else "")
        if not r:
            return None
        return r if isinstance(r, str) else r[0]

    def relatorio_pdf(self, texto):
        def faz():
            d = json.loads(texto)
            a = d.get("aparelho") or {}
            nome = "relatorio-ifixgo-%s-%s.pdf" % ((a.get("identificador") or "aparelho").replace(",", "-"),
                                                   time.strftime("%Y%m%d-%H%M"))
            c = self._escolhe_arquivo(nome)
            if not c:
                return None
            if not c.lower().endswith(".pdf"):
                c += ".pdf"
            lj = loja_do_relatorio()
            relatorio.gera(c, d, (lj or {}).get("logo") if lj else recurso("logo.png"), loja=lj)
            abre_no_sistema(c)
            return c
        return _resp(faz)

    def guiado(self, alvo, segundos=20, serial=None):
        return _resp(lambda: leitor.roda(leitor.teste_guiado(serial, alvo, segundos)))

    def pecas(self, serial=None):
        def faz():
            d = leitor.roda(leitor.le_pecas(serial))
            try:
                arq = os.path.join(pasta_dados(), "telas.json")
                try:
                    with open(arq, encoding="utf-8") as f:
                        memo = json.load(f)
                except Exception:
                    memo = {}
                chave = d.get("aparelho_serie") or serial or "?"
                for p in d.get("pecas", []):
                    if p["id"] != "tela" or not p.get("serial") or p.get("estado") == "falha":
                        continue
                    antes = memo.get(chave)
                    if antes and antes != p["serial"]:
                        p.update(estado="falha", valor="Tela diferente da última leitura",
                                 nota="Na leitura anterior deste aparelho a tela tinha o serial %s. Agora é outro: a tela foi trocada." % antes)
                    elif p["estado"] in ("rec", "nc"):
                        p.update(valor="Serial lido", nota="Este serial fica guardado: se a tela for trocada, o programa avisa na próxima leitura. "
                                 "Original ou não, só o aparelho diz, em Ajustes › Geral › Sobre › Peças e Histórico de Serviço.")
                    if not antes:
                        memo[chave] = p["serial"]
                with open(arq, "w", encoding="utf-8") as f:
                    json.dump(memo, f)
            except Exception:
                pass
            return d
        return _resp(faz)

    def coleta(self, serial=None):
        """Junta tudo que o aparelho expõe pelo cabo num arquivo, para conferir o que cada peça informa."""
        def faz():
            d = leitor.roda(leitor.le_pecas(serial, completo=True))
            try:
                d["testes"] = leitor.roda(leitor.testes_cabo(serial))
            except Exception as e:
                d["testes_erro"] = repr(e)
            c = self._escolhe_arquivo("coleta-ifixgo-%s.json" % time.strftime("%Y%m%d-%H%M"))
            if not c:
                return None

            def conv(o):
                import base64 as b64
                if isinstance(o, bytes):
                    t = o.split(b"\x00")[0]
                    try:
                        if t and t.decode("ascii").isprintable():
                            return {"bytes_txt": t.decode("ascii"), "hex": o[:64].hex()}
                    except Exception:
                        pass
                    return {"hex": o[:256].hex(), "tam": len(o)}
                return str(o)
            with open(c, "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False, indent=1, default=conv)
            return c
        return _resp(faz)

    def tela(self, serial=None):
        return _resp(lambda: leitor.roda(leitor.tela_simulada(serial)))

    def nand(self, serial=None):
        return _resp(lambda: leitor.roda(leitor.le_nand(serial)))

    def arquivos(self, pasta="/", serial=None):
        return _resp(lambda: leitor.roda(leitor.arquivos_lista(serial, pasta or "/")))

    def arquivos_baixar(self, origem, serial=None):
        def faz():
            p = self._escolhe_pasta()
            if not p:
                return None
            nome = os.path.basename(origem.rstrip("/")) or "Arquivos"
            leitor.arquivos_baixar_iniciar(serial, origem, os.path.join(p, "iFix Go - " + nome))
            return p
        return _resp(faz)

    def registros(self, comando="lista", nome=None):
        def faz():
            pasta = os.path.join(pasta_dados(), "registros")
            os.makedirs(pasta, exist_ok=True)
            if comando == "abrir":
                abre_no_sistema(os.path.join(pasta, os.path.basename(nome)) if nome else pasta)
                return True
            if comando == "ler":
                with open(os.path.join(pasta, os.path.basename(nome)), encoding="utf-8", errors="replace") as f:
                    return f.read()[-200000:]
            out = []
            for n in sorted(os.listdir(pasta), reverse=True)[:300]:
                if n.endswith(".txt"):
                    out.append({"nome": n, "tamanho": os.path.getsize(os.path.join(pasta, n))})
            return out
        return _resp(faz)

    def temp_ambiente(self):
        """Temperatura de agora em Guarulhos (Open-Meteo, sem chave)."""
        def faz():
            import urllib.request
            url = ("https://api.open-meteo.com/v1/forecast?latitude=-23.4628&longitude=-46.5333"
                   "&current=temperature_2m&timezone=America%2FSao_Paulo")
            import ssl
            try:
                import certifi
                ctx = ssl.create_default_context(cafile=certifi.where())
            except Exception:
                ctx = ssl.create_default_context()
            with urllib.request.urlopen(url, timeout=8, context=ctx) as r:
                d = json.loads(r.read().decode("utf-8"))
            c = (d.get("current") or {}).get("temperature_2m")
            if c is None:
                raise RuntimeError("serviço de clima sem resposta")
            return {"c": round(float(c), 1), "local": "Guarulhos"}
        try:
            return _resp(faz)
        except Exception as e:
            return {"ok": False, "msg": str(e)}

    def abrir_url(self, url):
        def faz():
            if not (url.startswith("https://") or url.startswith("http://")):
                return False
            import webbrowser
            webbrowser.open(url)
            return True
        return _resp(faz)

    # ---------------------------------------------------------------- 1.8: consulta IMEI (IMEI.info)
    def imei_cfg(self, comando="ler", texto=None):
        def faz():
            if comando == "gravar":
                d = json.loads(texto or "{}")
                d = {k: v for k, v in d.items() if k in ("chave", "servico", "servico_nome")}
                if "chave" in d:
                    d["chave"] = (d["chave"] or "").strip()
                return imeiinfo.grava_cfg(pasta_dados(), d)
            if comando == "apagar":
                try:
                    os.remove(os.path.join(pasta_dados(), "imeiinfo.json"))
                except Exception:
                    pass
                return imeiinfo.publico({})
            return imeiinfo.publico(imeiinfo.le_cfg(pasta_dados()))
        return _resp(faz)

    def _imei_chave(self):
        return imeiinfo.le_cfg(pasta_dados()).get("chave")

    def imei_conta(self):
        def faz():
            try:
                return imeiinfo.conta(self._imei_chave())
            except imeiinfo.ErroImei as e:
                raise leitor.ErroLeitura("imei", str(e))
        return _resp(faz)

    def imei_servicos(self):
        def faz():
            try:
                return imeiinfo.servicos(self._imei_chave())
            except imeiinfo.ErroImei as e:
                raise leitor.ErroLeitura("imei", str(e))
        return _resp(faz)

    def imei_consulta(self, imei, extra=None):
        def faz():
            cfg = imeiinfo.le_cfg(pasta_dados())
            try:
                r = imeiinfo.consulta(cfg.get("chave"), cfg.get("servico"), imei)
            except imeiinfo.ErroImei as e:
                raise leitor.ErroLeitura("imei", str(e))
            r["quando"] = time.strftime("%d/%m/%Y %H:%M")
            r["servico_nome"] = cfg.get("servico_nome")
            if extra:
                try:
                    r.update({k: v for k, v in json.loads(extra).items() if k in ("aparelho", "serie", "cliente", "os")})
                except Exception:
                    pass
            arq = os.path.join(pasta_dados(), "consultas_imei.json")
            try:
                with open(arq, encoding="utf-8") as f:
                    lst = json.load(f)
            except Exception:
                lst = []
            lst.append({k: r.get(k) for k in ("imei", "quando", "servico", "servico_nome", "resumo", "aparelho", "serie", "cliente", "os")})
            with open(arq, "w", encoding="utf-8") as f:
                json.dump(lst[-2000:], f, ensure_ascii=False)
            return r
        return _resp(faz)

    def imei_historico(self):
        def faz():
            try:
                with open(os.path.join(pasta_dados(), "consultas_imei.json"), encoding="utf-8") as f:
                    return json.load(f)[::-1][:300]
            except Exception:
                return []
        return _resp(faz)

    def acao(self, qual, serial=None):
        return _resp(lambda: leitor.roda(leitor.acao(serial, qual)))

    def apagar_panics(self, serial=None):
        return _resp(lambda: leitor.roda(leitor.apagar_panics(serial)))

    def apps(self, serial=None):
        return _resp(lambda: leitor.roda(leitor.lista_apps(serial)))

    def syslog(self, comando, desde=0, serial=None):
        def faz():
            if comando == "iniciar":
                return leitor.syslog_iniciar(serial)
            if comando == "parar":
                return leitor.syslog_parar()
            return leitor.syslog_ler(int(desde or 0))
        return _resp(faz)

    def salvar_texto(self, nome, texto):
        def faz():
            c = self._escolhe_arquivo(nome)
            if not c:
                return None
            with open(c, "w", encoding="utf-8") as f:
                f.write(texto)
            return c
        return _resp(faz)

    def backup(self, serial=None):
        def faz():
            p = self._escolhe_pasta()
            if not p:
                return None
            leitor.backup_iniciar(serial, os.path.join(p, "Backup iFix Go"))
            return p
        return _resp(faz)

    def fotos(self, serial=None):
        def faz():
            p = self._escolhe_pasta()
            if not p:
                return None
            leitor.fotos_iniciar(serial, os.path.join(p, "Fotos iFix Go " + time.strftime("%Y-%m-%d %H%M")))
            return p
        return _resp(faz)

    def tarefa(self, comando="estado"):
        def faz():
            if comando == "parar":
                return leitor.tarefa_parar()
            if comando == "abrir":
                f = leitor.TAREFA.get("fim") or {}
                if f.get("pasta"):
                    abre_no_sistema(f["pasta"])
                return True
            return leitor.tarefa_estado()
        return _resp(faz)

    def firmwares(self, identificador):
        return _resp(lambda: leitor.firmwares_assinados(identificador))

    def firmware(self, texto_fw, apagar=False, serial=None):
        def faz():
            fw = json.loads(texto_fw)
            pasta = os.path.join(pasta_dados(), "ipsw")
            return leitor.firmware_iniciar(serial, fw, bool(apagar), pasta)
        return _resp(faz)

    def recovery(self, comando, serial=None):
        def faz():
            if comando == "entrar":
                return leitor.roda(leitor.entrar_recovery(serial))
            return leitor.sair_recovery()
        return _resp(faz)

    # histórico de entrada e saída dos aparelhos, guardado só neste computador
    def historico(self, comando="ler", texto=None):
        def faz():
            arq = os.path.join(pasta_dados(), "historico.json")
            try:
                with open(arq, encoding="utf-8") as f:
                    lst = json.load(f)
            except Exception:
                lst = []
            if comando == "ler":
                return lst
            if comando == "salvar":
                e = json.loads(texto)
                e.setdefault("id", "%d" % (time.time() * 1000))
                lst = [x for x in lst if x.get("id") != e["id"]] + [e]
            elif comando == "apagar":
                lst = [x for x in lst if x.get("id") != texto]
            with open(arq, "w", encoding="utf-8") as f:
                json.dump(lst[-3000:], f, ensure_ascii=False)
            return lst
        return _resp(faz)


# Edição pública: sem licença válida (teste de 7 dias ou Plano Pro), só as funções de ativação respondem.
LIBERADAS = {"versao", "licenca_estado", "licenca_ativar", "licenca_sair", "loja_cfg", "abrir_url", "temp_ambiente"}


def _exige_licenca(nome, fn):
    def envolta(self, *a, **k):
        if not licenca.estado().get("pro"):
            return {"ok": False, "msg": "Ative sua licença em Meu plano para usar o programa.", "codigo": "licenca"}
        return fn(self, *a, **k)
    envolta.__name__ = nome
    return envolta


if EDICAO == "publica":
    for _n in [n for n in vars(Api) if not n.startswith("_") and callable(vars(Api)[n])]:
        if _n not in LIBERADAS:
            setattr(Api, _n, _exige_licenca(_n, vars(Api)[_n]))


def main():
    leitor.PASTA_REGISTROS = os.path.join(pasta_dados(), "registros")
    url = recurso("offline.html")   # a tela do programa, embutida nele
    webview.create_window("iFix Go Bancada", url, js_api=Api(), width=1320, height=880,
                          min_size=(980, 660), background_color="#0f0d16")
    webview.start(private_mode=False, storage_path=pasta_dados())


if __name__ == "__main__":
    main()
