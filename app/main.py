# -*- coding: utf-8 -*-
"""
iFix Go Bancada · programa para Mac e Windows.

Programa independente: a tela vem dentro dele (app/offline.html, um arquivo só, com o
leitor de panic full embutido). Não depende do site, da Bancada nem do Academy, não pede
login e funciona sem internet. A página fala com o aparelho pelo window.pywebview.api.

Só lê o aparelho: não restaura, não instala nada nele, não apaga panic logs e não mexe
em Buscar iPhone nem em Bloqueio de Ativação.
"""
import json
import os
import platform
import sys
import time
import webbrowser

import webview

import leitor

VERSAO = "1.4.0"
LOJA_APPLE_DEVICES = "ms-windows-store://pdp/?productid=9NP83LWLPZ9K"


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


def _resp(fn):
    try:
        return {"ok": True, "dados": fn()}
    except leitor.ErroLeitura as e:
        msg = e.msg
        if e.codigo == "sem_driver" and platform.system() == "Windows":
            msg = "Falta o driver da Apple neste PC. Instale o app Apple Devices (Microsoft Store) e abra o programa de novo."
        return {"ok": False, "codigo": e.codigo, "msg": msg}
    except Exception as e:
        return {"ok": False, "codigo": "erro", "msg": "%s: %s" % (type(e).__name__, e)}


class Api:
    """Tudo que a página pode pedir ao programa. Nada aqui escreve no aparelho."""

    def versao(self):
        return {"ok": True, "dados": {"versao": VERSAO, "sistema": platform.system()}}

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


def main():
    url = recurso("offline.html")   # a tela do programa, embutida nele
    webview.create_window("iFix Go Bancada", url, js_api=Api(), width=1320, height=880,
                          min_size=(980, 660), background_color="#0f0d16")
    webview.start(private_mode=False, storage_path=pasta_dados())


if __name__ == "__main__":
    main()
