# -*- coding: utf-8 -*-
"""Consulta de IMEI pela IMEI.info (conta e crédito da iFix Go).
A chave fica só neste computador (arquivo de configuração do programa); nunca vai embutida no app.
Só mostra o estado do aparelho (Buscar iPhone, operadora, SIM-lock). Nada aqui desbloqueia aparelho."""
import json
import os
import re
import stat

BASE = "https://dash.imei.info/api"


class ErroImei(Exception):
    pass


def _cfg_arq(pasta):
    return os.path.join(pasta, "imeiinfo.json")


def le_cfg(pasta):
    try:
        with open(_cfg_arq(pasta), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def grava_cfg(pasta, dados):
    arq = _cfg_arq(pasta)
    atual = le_cfg(pasta)
    atual.update({k: v for k, v in dados.items() if v is not None})
    with open(arq, "w", encoding="utf-8") as f:
        json.dump(atual, f)
    try:
        os.chmod(arq, stat.S_IRUSR | stat.S_IWUSR)   # só o usuário do computador lê
    except Exception:
        pass
    return publico(atual)


def publico(cfg):
    """O que a tela pode ver: nunca a chave inteira."""
    k = cfg.get("chave") or ""
    return {"tem_chave": bool(k), "chave_fim": k[-4:] if k else "", "servico": cfg.get("servico"),
            "servico_nome": cfg.get("servico_nome")}


def _get(caminho, chave, params=None, timeout=60):
    import requests
    if not chave:
        raise ErroImei("Coloque a chave da IMEI.info em Ajustes.")
    p = {"API_KEY": chave}
    p.update(params or {})
    try:
        r = requests.get(BASE + caminho, params=p, headers={"accept": "application/json"}, timeout=timeout)
    except Exception as e:
        raise ErroImei("Sem conexão com a IMEI.info (%s)." % type(e).__name__)
    try:
        corpo = r.json()
    except Exception:
        corpo = {"texto": r.text[:2000]}
    if r.status_code in (401, 403):
        raise ErroImei("A IMEI.info recusou a chave. Confira a chave em Ajustes.")
    if r.status_code == 402:
        raise ErroImei("Sem crédito na conta da IMEI.info. Coloque crédito no painel deles.")
    if r.status_code >= 400:
        msg = corpo.get("detail") or corpo.get("message") or corpo.get("error") if isinstance(corpo, dict) else None
        raise ErroImei("A IMEI.info respondeu erro %d%s." % (r.status_code, (": " + str(msg)) if msg else ""))
    return corpo


def conta(chave):
    d = _get("/account/account/", chave)
    return {"email": d.get("email"), "saldo": d.get("balance"), "ativa": d.get("is_active"), "nivel": d.get("pricing_level")}


def servicos(chave):
    d = _get("/service/services/", chave)
    lista = d.get("results", d) if isinstance(d, dict) else d
    out = []
    for s in lista or []:
        if not isinstance(s, dict):
            continue
        sid = s.get("id") or s.get("service_id") or s.get("pk")
        nome = s.get("name") or s.get("title") or s.get("service_name") or str(sid)
        preco = s.get("price") or s.get("token_request_price") or s.get("cost")
        out.append({"id": sid, "nome": nome, "preco": preco, "fmi": bool(re.search(r"(?i)fmi|find ?my|icloud|activation", str(nome)))})
    out.sort(key=lambda x: (not x["fmi"], str(x["nome"]).lower()))
    return out


def _achata(d, pre="", out=None):
    out = {} if out is None else out
    if isinstance(d, dict):
        for k, v in d.items():
            _achata(v, (pre + "." if pre else "") + str(k), out)
    elif isinstance(d, list):
        for i, v in enumerate(d[:50]):
            _achata(v, "%s[%d]" % (pre, i), out)
    else:
        out[pre] = d
    return out


def _texto_html(v):
    return re.sub(r"<br\s*/?>", "\n", re.sub(r"<(?!br)[^>]+>", "", str(v)))


def interpreta(resp):
    """Tira do resultado os campos que a bancada usa. O formato varia por serviço,
    então procura pelos nomes e pelo texto (ex.: 'Find My iPhone: ON')."""
    plano = _achata(resp)
    linhas = []
    for k, v in plano.items():
        if v in (None, ""):
            continue
        t = _texto_html(v)
        for ln in t.split("\n"):
            ln = ln.strip()
            if ln:
                linhas.append((k, ln))
    tudo = "\n".join("%s: %s" % (k, v) for k, v in linhas)

    def acha(rx_chave, rx_txt=None):
        for k, v in plano.items():
            if re.search(rx_chave, k, re.I) and v not in (None, "") and not isinstance(v, (dict, list)):
                return _texto_html(v).strip()
        if rx_txt:
            m = re.search(rx_txt, tudo, re.I)
            if m:
                return m.group(1).strip()
        return None
    fmi = acha(r"fmi|find_?my|icloud", r"(?:find my iphone|fmi|icloud(?: lock| status)?)\s*[:=]\s*([A-Za-z]+)")
    fmi_on = None
    if fmi is not None:
        f = str(fmi).lower()
        fmi_on = True if f in ("on", "true", "1", "yes", "lost", "locked", "enabled") or "on" == f.split()[0] else \
            (False if f in ("off", "false", "0", "no", "clean", "disabled") or f.startswith("off") else None)
    return {
        "fmi": fmi, "fmi_on": fmi_on,
        "simlock": acha(r"sim_?lock|lock_?status", r"sim[- ]?lock\s*[:=]\s*([^\n]+)"),
        "operadora": acha(r"carrier|operator|network", r"(?:carrier|locked carrier|network)\s*[:=]\s*([^\n]+)"),
        "modelo": acha(r"model(?!_?nb)|device|description", r"model\s*[:=]\s*([^\n]+)"),
        "blacklist": acha(r"blacklist|gsma", r"blacklist\w*\s*[:=]\s*([^\n]+)"),
        "status": acha(r"^status$|\.status$"),
        "linhas": [{"campo": k, "valor": v} for k, v in linhas[:80]],
    }


def consulta(chave, servico, imei):
    imei = re.sub(r"\D", "", str(imei or ""))
    if not (14 <= len(imei) <= 16):
        raise ErroImei("IMEI inválido: precisa ter 15 números.")
    if not servico:
        raise ErroImei("Escolha em Ajustes o serviço de consulta (o que traz Buscar iPhone).")
    d = _get("/check/%s/" % servico, chave, {"imei": imei}, timeout=120)
    return {"imei": imei, "servico": servico, "bruto": d, "resumo": interpreta(d)}
