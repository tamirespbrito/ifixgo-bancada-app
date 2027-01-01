# -*- coding: utf-8 -*-
"""Licença do plano pago (edição gratuita).

A chave é conferida no servidor da iFix Go. O servidor devolve um comprovante assinado
(Ed25519) dizendo até quando a chave vale e para qual computador. O programa só aceita
comprovantes com assinatura verdadeira. Sem internet, o comprovante vale por TOLERANCIA_DIAS.
Nenhum segredo fica aqui: só a chave PÚBLICA, que serve para conferir, não para assinar.
"""
import base64
import hashlib
import json
import os
import platform
import re
import socket
import subprocess
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

URL = "https://alqxzqxddyrqsedrkiic.supabase.co/functions/v1/licenca"
APIKEY = "sb_publishable_-lJwgl0lHn6lPa7J_6Ky1A_4dE5i-6N"  # chave pública do site (não é segredo)
CHAVE_PUBLICA = "ewr1yCqDVEMJxesNaAL13LOKpQLOEA3xMdpge6NQpAg="
TOLERANCIA_DIAS = 5
SITE_ASSINAR = "https://www.ifixgo.com.br/bancada-app/#assinar"

_pasta = None


def configura(pasta):
    global _pasta
    _pasta = pasta


def _arq(nome):
    return os.path.join(_pasta or os.path.expanduser("~"), nome)


def _le(nome, padrao=None):
    try:
        with open(_arq(nome), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return padrao


def _grava(nome, dados):
    c = _arq(nome)
    with open(c, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False)
    try:
        os.chmod(c, 0o600)
    except Exception:
        pass


# ---------- identificação do computador ----------
def _id_bruto():
    so = platform.system()
    try:
        if so == "Darwin":
            out = subprocess.run(["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"], capture_output=True, text=True, timeout=5).stdout
            m = re.search(r'"IOPlatformUUID"\s*=\s*"([^"]+)"', out)
            if m:
                return m.group(1)
        elif so == "Windows":
            import winreg
            k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography", 0,
                               winreg.KEY_READ | getattr(winreg, "KEY_WOW64_64KEY", 0))
            return winreg.QueryValueEx(k, "MachineGuid")[0]
        else:
            for p in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
                if os.path.exists(p):
                    return open(p).read().strip()
    except Exception:
        pass
    import uuid
    return "mac-%012x" % uuid.getnode()


def maquina():
    return hashlib.sha256(("ifixgo-bancada:" + _id_bruto()).encode()).hexdigest()


def nome_maquina():
    try:
        return socket.gethostname()[:80]
    except Exception:
        return ""


# ---------- comprovante ----------
def _b64url_dec(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def confere(comprovante):
    """Devolve o conteúdo do comprovante se a assinatura for verdadeira e for deste computador."""
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        corpo, sig = comprovante.split(".", 1)
        Ed25519PublicKey.from_public_bytes(base64.b64decode(CHAVE_PUBLICA)).verify(_b64url_dec(sig), corpo.encode())
        d = json.loads(_b64url_dec(corpo).decode())
        if d.get("m") != maquina():
            return None
        return d
    except Exception:
        return None


def _data(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except Exception:
        return None


def estado():
    """Situação atual, sem ir à internet."""
    cfg = _le("licenca.json", {}) or {}
    chave = cfg.get("chave")
    base = {"edicao": "gratis", "chave": None, "pro": False}
    if not chave:
        return base
    base["chave"] = chave[:3] + "-…-" + chave[-4:]
    d = confere(cfg.get("comprovante") or "")
    if not d:
        return dict(base, msg="Conecte à internet para confirmar a assinatura.")
    agora = datetime.now(timezone.utc)
    ate, em = _data(d.get("ate")), _data(d.get("em"))
    base.update(valido_ate=d.get("ate"), conferido_em=d.get("em"), plano=d.get("p"))
    if not d.get("ok") or not ate or ate <= agora:
        return dict(base, msg="Sua assinatura venceu. Renove para voltar a usar os recursos do plano.", vencida=True)
    if not em or (agora - em).total_seconds() > TOLERANCIA_DIAS * 86400:
        return dict(base, msg="Faz mais de %d dias que o programa não confirma a assinatura. Conecte à internet." % TOLERANCIA_DIAS)
    return dict(base, pro=True, edicao="pro")


def _post(dados):
    req = urllib.request.Request(URL, data=json.dumps(dados).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "apikey": APIKEY})
    import ssl
    try:
        import certifi
        ctx = ssl.create_default_context(cafile=certifi.where())
    except Exception:
        ctx = ssl.create_default_context()
    try:
        with urllib.request.urlopen(req, timeout=10, context=ctx) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try:
            j = json.loads(e.read().decode())
        except Exception:
            j = {}
        return {"ok": False, "erro": j.get("erro") or ("Servidor respondeu %s" % e.code), "http": e.code}


def confirma(chave=None):
    """Vai ao servidor. Com chave nova, ativa neste computador."""
    cfg = _le("licenca.json", {}) or {}
    chave = (chave or cfg.get("chave") or "").strip().upper()
    if not chave:
        return estado()
    try:
        r = _post({"acao": "validar", "chave": chave, "maquina": maquina(), "nome_maquina": nome_maquina()})
    except Exception:
        e = estado()
        e["aviso"] = "Sem conexão com o servidor agora."
        return e
    if r.get("comprovante") and confere(r["comprovante"]):
        _grava("licenca.json", {"chave": chave, "comprovante": r["comprovante"], "gravado": int(time.time())})
        return estado()
    msg = r.get("erro") or "Não foi possível confirmar a chave."
    if r.get("http") in (403, 404, 409) and cfg.get("chave") == chave:
        _grava("licenca.json", {"chave": chave, "comprovante": ""})  # bloqueada, apagada ou movida
    e = estado()
    e["erro"] = msg
    return e


def sair():
    try:
        os.remove(_arq("licenca.json"))
    except Exception:
        pass
    return estado()


# ---------- dados da loja (recurso do plano) ----------
def loja():
    return _le("loja.json", {}) or {}


def grava_loja(d):
    atual = loja()
    for k in ("nome", "telefone", "endereco", "site", "garantia"):
        if k in d:
            atual[k] = str(d.get(k) or "").strip()[:120]
    if d.get("logo_b64") is not None:
        if d["logo_b64"]:
            m = re.match(r"data:image/(png|jpeg);base64,(.+)$", d["logo_b64"], re.S)
            if not m:
                raise ValueError("Use uma imagem PNG ou JPG.")
            dados = base64.b64decode(m.group(2))
            if len(dados) > 2_000_000:
                raise ValueError("A logo precisa ter até 2 MB.")
            ext = "png" if m.group(1) == "png" else "jpg"
            c = _arq("logo-loja." + ext)
            with open(c, "wb") as f:
                f.write(dados)
            atual["logo"] = c
        else:
            atual.pop("logo", None)
    _grava("loja.json", atual)
    return atual
