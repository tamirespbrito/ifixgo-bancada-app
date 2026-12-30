# -*- coding: utf-8 -*-
"""
iFix Go Bancada · leitura do iPhone/iPad pelo cabo.

Usa o pymobiledevice3, que já vai dentro do programa: no Mac não precisa de Homebrew;
no Windows precisa só do driver da Apple (app Apple Devices, da Microsoft Store).

Este módulo SÓ LÊ. Não restaura, não instala nada no aparelho, não apaga panic logs e
não mexe em Buscar iPhone nem em Bloqueio de Ativação: esses dois aparecem apenas como
estado, para registrar na entrada do aparelho.
"""
import asyncio
import base64
import glob
import os
import tempfile
import time

from pymobiledevice3.usbmux import list_devices
from pymobiledevice3.lockdown import create_using_usbmux


class ErroLeitura(Exception):
    """Erro com mensagem pronta para o técnico."""
    def __init__(self, codigo, msg):
        super().__init__(msg)
        self.codigo = codigo
        self.msg = msg


def _num(d, *chaves):
    for c in chaves:
        v = (d or {}).get(c)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return v
    return None


def _bool(v):
    return v if isinstance(v, bool) else None


async def _fecha(obj, *nomes):
    for n in nomes:
        f = getattr(obj, n, None)
        if f:
            try:
                await f()
            except Exception:
                pass
            return


async def _lista():
    try:
        devs = await list_devices()
    except Exception as e:  # sem usbmuxd: no Windows é o driver da Apple que falta
        raise ErroLeitura("sem_driver", "Não consegui falar com o serviço de dispositivos da Apple (%s)." % e)
    usb = [d for d in devs if getattr(d, "connection_type", "USB") == "USB"]
    return usb or devs


async def _conecta(serial=None):
    devs = await _lista()
    if not devs:
        raise ErroLeitura("sem_aparelho", "Nenhum aparelho no cabo.")
    alvo = serial or devs[0].serial
    try:
        return await create_using_usbmux(serial=alvo, autopair=True, pair_timeout=40)
    except Exception as e:
        nome = type(e).__name__
        if "Password" in nome:
            raise ErroLeitura("senha", "Desbloqueie a tela do aparelho e tente de novo.")
        if "Pairing" in nome or "NotPaired" in nome or "UserDenied" in nome or "Trust" in nome:
            raise ErroLeitura("confiar", "Toque em Confiar no aparelho, digite o código dele e tente de novo.")
        raise ErroLeitura("conexao", "O aparelho não respondeu (%s: %s)." % (nome, e))


async def _opcional(fn, *a):
    """Leitura opcional: se o aparelho não entregar, segue sem ela."""
    try:
        return await fn(*a)
    except Exception:
        return None


async def lista_aparelhos():
    devs = await _lista()
    return [{"serial": d.serial, "conexao": getattr(d, "connection_type", "USB")} for d in devs]


async def le_aparelho(serial=None):
    ld = await _conecta(serial)
    log = []
    try:
        info = dict(ld.all_values or {})
        log.append(("OK", "Pareamento confiável · %s" % (info.get("ProductType") or "?")))

        bat = await _opcional(ld.get_value, "com.apple.mobile.battery") or {}
        disco = await _opcional(ld.get_value, "com.apple.disk_usage") or {}
        fmip = await _opcional(ld.get_value, "com.apple.fmip") or {}
        if not (isinstance(fmip, dict) and "IsAssociated" in fmip):
            _ia = await _opcional(ld.get_value, "com.apple.fmip", "IsAssociated")
            fmip = {"IsAssociated": _ia} if _ia is not None else {}

        io = {}
        try:
            from pymobiledevice3.services.diagnostics import DiagnosticsService
            diag = DiagnosticsService(ld)
            io = await diag.get_battery() or {}
            await _fecha(diag, "close", "aclose")
        except Exception as e:
            log.append(("INFO", "Diagnóstico da bateria indisponível (%s)" % type(e).__name__))

        bd = io.get("BatteryData") if isinstance(io.get("BatteryData"), dict) else {}
        proj = _num(io, "DesignCapacity") or _num(bd, "DesignCapacity")
        atual = _num(io, "NominalChargeCapacity", "AppleRawMaxCapacity") or _num(bd, "NominalChargeCapacity")
        ciclos = _num(io, "CycleCount") or _num(bd, "CycleCount")
        saude = round(atual / proj * 100, 1) if (proj and atual) else None
        temp = _num(io, "Temperature")
        if saude is not None:
            log.append(("OK", "Bateria: %s%% de saúde · %s ciclos" % (saude, ciclos if ciclos is not None else "?")))
        else:
            log.append(("INFO", "Bateria: o aparelho não entregou capacidade/ciclos"))

        # imagem da tela inicial do próprio aparelho, para o cartão ficar com a cara dele
        papel = None
        try:
            from pymobiledevice3.services.springboard import SpringBoardServicesService
            sb = SpringBoardServicesService(ld)
            png = await sb.get_wallpaper_preview_image("homescreen")
            if png:
                papel = "data:image/png;base64," + base64.b64encode(png).decode()
                log.append(("OK", "Fundo de tela lido (%d KB)" % (len(png) // 1024)))
            await _fecha(sb, "close", "aclose")
        except Exception as e:
            log.append(("INFO", "Fundo de tela indisponível (%s)" % type(e).__name__))

        # Espaço: o TotalDataAvailable conta como livre o que o iPhone ainda pode apagar sozinho
        # (cache, fotos otimizadas do iCloud). O Ajustes mostra o livre de verdade, que vem no
        # AmountDataAvailable. Mando os dois e todos os números do disco para conferência.
        disco_num = {k: v for k, v in (disco or {}).items()
                     if isinstance(v, (int, float)) and not isinstance(v, bool)}
        livre_real = _num(disco, "AmountDataAvailable")
        livre_total = _num(disco, "TotalDataAvailable")
        if livre_real is not None or livre_total is not None:
            log.append(("INFO", "Disco: livre %s GB · livre + liberável %s GB" % (
                "?" if livre_real is None else round(livre_real / 1e9, 1),
                "?" if livre_total is None else round(livre_total / 1e9, 1))))

        buscar = _bool(fmip.get("IsAssociated")) if isinstance(fmip, dict) else None
        log.append(("INFO", "Buscar iPhone: %s" % ({True: "ativado", False: "desativado"}.get(buscar, "não informado"))))

        return {
            "ifixgo": "relatorio-aparelho",
            "versao": 2,
            "origem": "app-bancada",
            "quando": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "aparelho": {
                "identificador": info.get("ProductType"),
                "nome": info.get("DeviceName"),
                "serie": info.get("SerialNumber"),
                "ios": info.get("ProductVersion"),
                "build": info.get("BuildVersion"),
                "imei": info.get("InternationalMobileEquipmentIdentity"),
                "imei2": info.get("InternationalMobileEquipmentIdentity2"),
                "ativacao": info.get("ActivationState"),
                "buscar": buscar,
                "modelo": ((info.get("ModelNumber") or "") + (info.get("RegionInfo") or "")) or None,
                "regiao": info.get("RegionInfo"),
                "cor": info.get("DeviceColor"),
                "classe": info.get("DeviceClass"),
                "armazenamento_total": _num(disco, "TotalDiskCapacity") or info.get("TotalDiskCapacity"),
                "armazenamento_livre": livre_ajustes(livre_real, livre_total),
                "armazenamento_livre_agora": livre_real,
                "armazenamento_liberavel": (livre_total - livre_real) if (livre_real is not None and livre_total is not None and livre_total > livre_real) else None,
                "disco": disco_num,
                "armazenamento_dados": _num(disco, "TotalDataCapacity"),
            },
            "bateria": {
                "porcentagem": _num(bat, "BatteryCurrentCapacity"),
                "carregando": _bool(bat.get("BatteryIsCharging")),
                "no_carregador": _bool(bat.get("ExternalConnected")),
                "ciclos": ciclos,
                "capacidade_projeto_mah": proj,
                "capacidade_atual_mah": atual,
                "saude_pct": saude,
                "temperatura_c": round(temp / 100, 1) if temp else None,
            },
            "papel_de_parede": papel,
            "panics": [],
            "log": None,
            "registro": log,
        }
    finally:
        await _fecha(ld, "close", "aclose")


async def le_carga(serial=None):
    """Leitura rápida da energia, para o Analisador USB e a Análise térmica (ao vivo).
    Vem do IOPMPowerSource do próprio aparelho: corrente, tensão, carregador e temperatura."""
    from pymobiledevice3.services.diagnostics import DiagnosticsService
    ld = await _conecta(serial)
    try:
        diag = DiagnosticsService(ld)
        io = await diag.get_battery() or {}
        await _fecha(diag, "close", "aclose")
    finally:
        await _fecha(ld, "close", "aclose")
    bd = io.get("BatteryData") if isinstance(io.get("BatteryData"), dict) else {}
    ad = io.get("AdapterDetails") if isinstance(io.get("AdapterDetails"), dict) else {}
    temp = _num(io, "Temperature") or _num(bd, "Temperature")
    def txt(d, k):
        v = d.get(k)
        return v if isinstance(v, str) else None
    return {
        "quando": time.time(),
        "corrente_ma": _num(io, "InstantAmperage", "Amperage"),
        "tensao_mv": _num(io, "Voltage", "AppleRawBatteryVoltage") or _num(bd, "Voltage"),
        "porcentagem": _num(io, "CurrentCapacity"),
        "carregando": _bool(io.get("IsCharging")),
        "no_carregador": _bool(io.get("ExternalConnected")),
        "cheia": _bool(io.get("FullyCharged")),
        "temperatura_c": round(temp / 100, 1) if temp else None,
        "carga_corrente_ma": _num(bd, "ChargingCurrent") or _num(io, "ChargingCurrent"),
        "carga_tensao_mv": _num(bd, "ChargingVoltage") or _num(io, "ChargingVoltage"),
        # capacidades em mAh, para a janela de detalhes da bateria
        "capacidade_projeto_mah": _num(io, "DesignCapacity") or _num(bd, "DesignCapacity"),
        "capacidade_max_mah": _num(io, "AppleRawMaxCapacity", "NominalChargeCapacity") or _num(bd, "MaximumCapacity", "NominalChargeCapacity"),
        "carga_completa_mah": _num(io, "NominalChargeCapacity", "FullChargeCapacity") or _num(bd, "MaximumFCC", "FullChargeCapacity"),
        "carga_atual_mah": _num(io, "AppleRawCurrentCapacity") or _num(bd, "RawCurrentCapacity"),
        "ciclos": _num(io, "CycleCount") or _num(bd, "CycleCount"),
        "tensao_partida_mv": _num(bd, "StartupVoltage", "BootVoltage") or _num(io, "BootVoltage"),
        "carregador": {
            "watts": _num(ad, "Watts"),
            "tensao_mv": _num(ad, "AdapterVoltage", "Voltage"),
            "corrente_ma": _num(ad, "Current"),
            "nome": txt(ad, "Name") or txt(ad, "Description"),
            "fabricante": txt(ad, "Manufacturer"),
            "sem_fio": _bool(ad.get("IsWireless")),
        } if ad else None,
    }


async def le_panics(serial=None, quantos=8):
    """Copia os panic logs. erase=False: nada é apagado do aparelho do cliente."""
    from pymobiledevice3.services.crash_reports import CrashReportsManager
    ld = await _conecta(serial)
    pasta = tempfile.mkdtemp(prefix="ifixgo-panic-")
    try:
        cr = CrashReportsManager(ld)
        await cr.pull(pasta, "/", erase=False, match=r"(?i)panic", progress_bar=False)
        await _fecha(cr, "aclose", "close")
    finally:
        await _fecha(ld, "close", "aclose")
    saida = []
    arqs = sorted(glob.glob(os.path.join(pasta, "**", "*"), recursive=True), key=os.path.getmtime, reverse=True)
    for c in arqs:
        if not os.path.isfile(c) or "panic" not in os.path.basename(c).lower():
            continue
        try:
            with open(c, "r", errors="replace") as f:
                saida.append({"arquivo": os.path.basename(c), "texto": f.read(200000),
                              "quando": time.strftime("%d/%m/%Y %H:%M", time.localtime(os.path.getmtime(c)))})
        except Exception:
            continue
        if len(saida) >= quantos:
            break
    return saida


def roda(coro):
    return asyncio.run(coro)


# ======================================================================= etapa 1
# Testes pelo cabo, panics dos últimos 30 dias, ações (reiniciar, desligar, apagar
# panics), apps instalados e registro do sistema ao vivo.

import re as _re
import threading as _th
from datetime import datetime as _dt, timedelta as _td

# classes do IORegistry que, quando existem, mostram que a peça foi reconhecida pela placa.
# Ausência não quer dizer defeito: o nome muda por modelo, então fica "não confirmado".
IOREG_PECAS = {
    "faceid": ["ApplePearlSEPDriver"],
    "touchid": ["AppleMesaSEPDriver"],
    "nfc": ["AppleStockholmControl"],
    "cameras": ["AppleH16CamIn", "AppleH13CamIn", "AppleH10CamIn", "AppleH9CamIn", "AppleH6CamIn"],
    "prox": ["AppleProxHIDEventDriver", "AppleSPUProxDriver"],
    "luz": ["AppleALSColorSensor", "AppleSPUALSDriver", "AppleARMALS"],
    "acel": ["AppleSPUAccelerometer", "AppleSPUHIDDriver"],
    "giro": ["AppleSPUGyro", "AppleSPUHIDDriver"],
    "bussola": ["AppleSPUCompass", "AppleSPUHIDDriver"],
    "taptic": ["AppleHapticsSupportCallan", "AppleHapticsSupportLEAP", "AppleVibratorHapticsSupport"],
}

_DATA_PANIC = _re.compile(r"(\d{4})-(\d{2})-(\d{2})-(\d{2})(\d{2})(\d{2})")


async def _ioreg_tem(diag, classes):
    for c in classes:
        try:
            r = await diag.ioregistry(ioclass=c)
            if r:
                return c
        except Exception:
            continue
    return None


# O Ajustes soma ao livre de agora só uma parte do que o iOS pode liberar.
# Medido em 2 aparelhos (12 mini e 15 Pro Max, iOS 26/27): ~21% desse valor.
FATOR_AJUSTES = 0.21


def livre_ajustes(agora, comlib):
    if agora is None:
        return comlib
    if comlib is None or comlib <= agora:
        return agora
    return agora + (comlib - agora) * FATOR_AJUSTES


def painel_serial(painel_id):
    """Panel_ID = 'SERIAL+...'. Devolve (serial, valido)."""
    if not painel_id:
        return None, False
    prim = str(painel_id).split("+")[0].strip()
    if _re.fullmatch(r"[A-Z0-9]{12,20}", prim) and not _re.fullmatch(r"0+", prim):
        return prim, True
    return None, False


async def le_panel_id(diag):
    for cl in ("AppleCLCD2", "AppleCLCD", "IOMobileFramebuffer"):
        try:
            r = await diag.ioregistry(ioclass=cl)
        except Exception:
            r = None
        if r:
            v = _texto(_acha_chave(r, "Panel_ID"))
            if v:
                return v, True
            tem = True
        else:
            tem = False
        if tem:
            return None, True
    return None, False


def _acha_chave(no, chave, prof=0):
    if prof > 10:
        return None
    if isinstance(no, dict):
        if chave in no:
            return no[chave]
        for v in no.values():
            r = _acha_chave(v, chave, prof + 1)
            if r is not None:
                return r
    elif isinstance(no, list):
        for v in no[:100]:
            r = _acha_chave(v, chave, prof + 1)
            if r is not None:
                return r
    return None


async def autoteste_faceid(diag):
    """PearlSelfTestResult publicado pelo driver do Face ID: 0 = autoteste passou; outro valor = falhou."""
    try:
        r = await diag.ioregistry(ioclass="ApplePearlSEPDriver")
    except Exception:
        return None
    v = _acha_chave(r or {}, "PearlSelfTestResult")
    try:
        return int(v) if v is not None else None
    except Exception:
        return None


async def lista_panics(ld, dias=30):
    """Panics dos últimos `dias` dias. Copia (sem apagar) para uma pasta temporária, igual ao Panic full,
    porque listar a pasta de relatórios direto falha em alguns iOS."""
    from pymobiledevice3.services.crash_reports import CrashReportsManager
    pasta = tempfile.mkdtemp(prefix="ifixgo-teste-")
    cr = CrashReportsManager(ld)
    erro = None
    try:
        await cr.pull(pasta, "/", erase=False, match=r"(?i)panic", progress_bar=False)
    except Exception as e:
        erro = e
    finally:
        await _fecha(cr, "aclose", "close")
    if erro is not None and not glob.glob(os.path.join(pasta, "**", "*panic*"), recursive=True):
        raise erro
    lim = time.time() - dias * 86400
    saida = []
    for c in glob.glob(os.path.join(pasta, "**", "*"), recursive=True):
        b = os.path.basename(c)
        if not os.path.isfile(c) or "panic" not in b.lower():
            continue
        m = _DATA_PANIC.search(b)
        ts = _dt(*map(int, m.groups())).timestamp() if m else os.path.getmtime(c)
        if ts < lim:
            continue
        try:
            with open(c, "r", errors="replace") as f:
                txt = f.read(300000)
        except Exception:
            txt = ""
        saida.append({"arquivo": b, "ts": ts, "quando": time.strftime("%d/%m/%Y %H:%M", time.localtime(ts)),
                      "faceid": bool(_re.search(r"(?i)pearl|romeo|\bjasper\b|facetime ?hd ?ir|FaceID", txt))})
    saida.sort(key=lambda x: -x["ts"])
    return saida


async def testes_cabo(serial=None):
    """Bateria de testes que dá para fazer só pelo cabo. Cada item: estado ok/atencao/falha/nc."""
    from pymobiledevice3.services.diagnostics import DiagnosticsService
    ld = await _conecta(serial)
    itens, tec = [], {}
    def add(i, t, est, val, det=""):
        itens.append({"id": i, "titulo": t, "estado": est, "valor": val, "detalhe": det})
    try:
        info = dict(ld.all_values or {})
        add("usb", "Comunicação USB", "ok", "OK", "Pareado e respondendo pelo cabo.")
        bat = await _opcional(ld.get_value, "com.apple.mobile.battery") or {}
        disco = await _opcional(ld.get_value, "com.apple.disk_usage") or {}
        fmip = await _opcional(ld.get_value, "com.apple.fmip") or {}
        if not (isinstance(fmip, dict) and "IsAssociated" in fmip):
            _ia = await _opcional(ld.get_value, "com.apple.fmip", "IsAssociated")
            fmip = {"IsAssociated": _ia} if _ia is not None else {}
        diag = DiagnosticsService(ld)
        io = {}
        try:
            io = await diag.get_battery() or {}
        except Exception:
            pass
        bd = io.get("BatteryData") if isinstance(io.get("BatteryData"), dict) else {}
        proj = _num(io, "DesignCapacity") or _num(bd, "DesignCapacity")
        atual = _num(io, "AppleRawMaxCapacity", "NominalChargeCapacity") or _num(bd, "NominalChargeCapacity")
        cic = _num(io, "CycleCount") or _num(bd, "CycleCount")
        sau = round(atual / proj * 100, 1) if (proj and atual) else None
        if sau is None:
            add("bat", "Saúde da bateria", "nc", "Sem número", "O aparelho não informou capacidade: bateria não original ou não reconhecida, ou iOS que não entrega pelo cabo.")
        else:
            add("bat", "Saúde da bateria", "ok" if sau >= 80 else "atencao", "%s%% · %s ciclos" % (str(sau).replace(".", ","), cic if cic is not None else "?"),
                "Abaixo de 80% a troca é recomendada.")
        ad = io.get("AdapterDetails") if isinstance(io.get("AdapterDetails"), dict) else {}
        if io.get("IsCharging"):
            add("carga", "Carga", "ok", "Carregando" + (" (%s W)" % ad.get("Watts") if ad.get("Watts") else ""), "")
        elif io.get("ExternalConnected"):
            pc = io.get("CurrentCapacity")
            if isinstance(pc, (int, float)) and pc >= 75:
                add("carga", "Carga", "info", "Pausada em %s%%" % pc, "Normal: limite de carga em 80% ou Carregamento Otimizado. A entrada de carga está respondendo.")
            else:
                add("carga", "Carga", "atencao", "Conectado, sem carregar", "Pode ser Carregamento Otimizado, temperatura alta, cabo/carregador ou conector de carga.")
        else:
            add("carga", "Carga", "info", "Na bateria", "Ligue num carregador para testar a entrada de carga.")
        t = _num(io, "Temperature") or _num(bd, "Temperature")
        if t:
            tc = round(t / 100, 1)
            add("temp", "Temperatura", "ok" if tc < 40 else "atencao", ("%s °C" % tc).replace(".", ","), "")
        else:
            add("temp", "Temperatura", "nc", "Não informada", "Este aparelho não informa a temperatura pelo cabo.")
        tot = _num(disco, "TotalDataCapacity")
        agora, comlib = _num(disco, "AmountDataAvailable"), _num(disco, "TotalDataAvailable")
        livre = livre_ajustes(agora, comlib)
        if tot and livre is not None:
            pl = livre / tot * 100
            g = lambda x: ("%.1f GB" % (x / 1e9)).replace(".", ",")
            det = "Com menos de 10% livre o iOS fica lento e pode falhar atualização."
            if agora is not None and livre > agora:
                det = ("Disponível como no Ajustes (aproximado). Livre neste instante: %s. " % g(agora)) + det
            add("disco", "Armazenamento", "ok" if pl >= 10 else "atencao", "≈ " + g(livre) + " disponíveis", det)
        bb = info.get("BasebandVersion")
        add("baseband", "Modem (baseband)", "ok" if bb else "falha", "Detectado" if bb else "Sem resposta",
            ("Versão " + bb) if bb else "Sem versão do modem: suspeite do baseband (sem IMEI/sem serviço).")
        imei = info.get("InternationalMobileEquipmentIdentity")
        add("imei", "IMEI", "ok" if imei else ("info" if info.get("DeviceClass") == "iPad" else "falha"),
            "Presente" if imei else "Ausente", "" if imei else "Sem IMEI: problema de baseband ou modelo sem celular.")
        sim = str(info.get("SIMStatus") or "")
        if sim:
            add("sim", "SIM", "ok" if "Ready" in sim else "atencao",
                "SIM pronto" if "Ready" in sim else ("Sem SIM" if "Absent" in sim or "NotInserted" in sim else sim.replace("kCTSIMSupportSIMStatus", "")), "")
        else:
            add("sim", "SIM", "nc", "Não informado", "")
        add("wifi", "Wi-Fi", "ok" if info.get("WiFiAddress") else "falha", "Detectado" if info.get("WiFiAddress") else "Sem endereço",
            "" if info.get("WiFiAddress") else "Sem endereço Wi-Fi: chip Wi-Fi/BT não respondeu.")
        add("bt", "Bluetooth", "ok" if info.get("BluetoothAddress") else "falha", "Detectado" if info.get("BluetoothAddress") else "Sem endereço", "")
        pecas = {}
        nomes = set()
        try:
            arv = await diag.ioregistry(plane="IOService")
            def junta(no, prof=0):
                if prof > 40:
                    return
                if isinstance(no, dict):
                    for ch in ("IOClass", "IORegistryEntryName", "IOObjectClass", "name"):
                        v = no.get(ch)
                        if isinstance(v, (str, bytes)):
                            nomes.add(v.decode("ascii", "ignore") if isinstance(v, bytes) else v)
                    for v in no.values():
                        if isinstance(v, (dict, list)):
                            junta(v, prof + 1)
                elif isinstance(no, list):
                    for v in no:
                        junta(v, prof + 1)
            junta(arv or {})
        except Exception as e:
            tec["erro_arvore"] = repr(e)
        tec["nomes_ioreg"] = len(nomes)
        PADROES = {"cameras": r"CamIn|[Cc]amera", "faceid": r"Pearl|Romeo|Rosaline", "touchid": r"Mesa",
                   "prox": r"[Pp]rox", "luz": r"ALS|[Aa]mbient|[Ll]ux|ColorSensor|[Ll]ight[Ss]ensor|\bals", "acel": r"[Aa]ccel",
                   "giro": r"[Gg]yro", "bussola": r"[Cc]ompass|[Mm]agnetometer|[Mm]agnet", "nfc": r"Stockholm|NFC",
                   "taptic": r"[Hh]aptic|[Vv]ibrator|Taptic"}
        for k, rx in PADROES.items():
            hit = next((n for n in nomes if _re.search(rx, n)), None)
            pecas[k] = hit
        for k, cl in IOREG_PECAS.items():          # reserva: consulta direta por classe
            if not pecas.get(k):
                pecas[k] = await _ioreg_tem(diag, cl)
        tec["ioreg"] = pecas
        rot = [("cameras", "Câmeras", "abra a Câmera e troque entre as lentes, frontal e traseira"),
               ("faceid", "Face ID", "Ajustes › Face ID e Código › Configurar Face ID (precisa concluir o cadastro do rosto)"),
               ("touchid", "Touch ID", "Ajustes › Touch ID e Código › Adicionar Digital"),
               ("prox", "Sensor de proximidade", "numa ligação, cubra a parte de cima: a tela tem que apagar"),
               ("luz", "Sensor de luz", "com Brilho Automático ligado, cubra o topo e veja o brilho cair"),
               ("acel", "Acelerômetro", "gire o aparelho com a rotação liberada"),
               ("giro", "Giroscópio", "app Bússola ou nível (Medida)"),
               ("bussola", "Bússola", "app Bússola"),
               ("nfc", "NFC", "aproxime um cartão de aproximação ou tag NFC"),
               ("taptic", "Taptic Engine", "Ajustes › Sons e Tato: ligue a vibração e mexa nos controles")]
        for k, t2, teste in rot:
            if k == "touchid" and not pecas.get(k):
                continue
            if info.get("DeviceClass") == "iPad" and k in ("nfc", "taptic", "prox") and not pecas.get(k):
                continue
            if k == "faceid" and not pecas.get(k) and pecas.get("touchid"):
                continue
            if pecas.get(k):
                add(k, t2, "ok", "Detectado", "")
            else:
                add(k, t2, "nc", "Não confirmado", "O programa não achou esta peça na lista da placa. Pode ser só o nome diferente neste modelo: confira no aparelho antes de condenar a peça.")
        st_fid = await autoteste_faceid(diag)
        tec["pearl_selftest"] = st_fid
        if st_fid is not None:
            for it in itens:
                if it["id"] == "faceid":
                    if st_fid == 0:
                        it.update(estado="ok", valor="Autoteste OK", detalhe="O próprio Face ID informou que passou no autoteste.")
                    else:
                        it.update(estado="falha", valor="Autoteste falhou",
                                  detalhe="O Face ID informou falha no autoteste (código %d). Projetor de pontos, câmera infravermelha ou flex." % st_fid)
            if not any(i["id"] == "faceid" for i in itens):
                add("faceid", "Face ID", "ok" if st_fid == 0 else "falha", "Autoteste OK" if st_fid == 0 else "Autoteste falhou",
                    "" if st_fid == 0 else "Código %d no autoteste do Face ID." % st_fid)
        pid, tem_tela = await le_panel_id(diag)
        tec["panel_id"] = pid
        ps, pv = painel_serial(pid)
        if pv:
            add("tela", "Tela", "ok", "Identificada", "Serial do painel " + ps + ". Original ou não, confirme em Ajustes › Geral › Sobre › Peças e Histórico de Serviço.")
            itens[-1]["serial"] = ps
        elif tem_tela:
            add("tela", "Tela", "falha", "Sem identificação de fábrica",
                "A tela não informa o código de fábrica do painel (Panel_ID). Isso é típico de tela paralela. Confirme em Ajustes › Geral › Sobre › Peças e Histórico de Serviço.")
        else:
            add("tela", "Tela", "info", "Conferir no aparelho", "Toque, True Tone e Peças e Histórico de Serviço: confira em Ajustes.")
        at = info.get("ActivationState")
        add("ativ", "Ativação", "ok" if at == "Activated" else "falha", "Ativado" if at == "Activated" else (at or "?"),
            "" if at == "Activated" else "Não ativado ou em Bloqueio de Ativação: registre na OS. A iFix Go não remove bloqueio.")
        bu = fmip.get("IsAssociated") if isinstance(fmip, dict) else None
        add("buscar", "Buscar iPhone", "atencao" if bu else ("ok" if bu is False else "nc"),
            "Ativado" if bu else ("Desativado" if bu is False else "Não informado"),
            "Confirme que o aparelho é do cliente. Se o reparo exigir, o próprio cliente desativa." if bu else
            ("" if bu is False else "Este iOS não informa pelo cabo. Confira no aparelho: Ajustes › nome do usuário › Buscar."))
        try:
            ldp = await _conecta(serial)          # conexão nova: o serviço de relatórios falha na conexão já usada
            try:
                pans = await lista_panics(ldp, 30)
            finally:
                await _fecha(ldp, "close", "aclose")
        except Exception as e:
            pans = None
            tec["erro_panics"] = "%s: %s" % (type(e).__name__, e)
        if pans:
            fid = [p for p in pans if p.get("faceid")]
            if fid:
                for it in itens:
                    if it["id"] == "faceid":
                        it.update(estado="falha", valor="Panic citando Face ID",
                                  detalhe="%d panic(s) nos últimos 30 dias mencionam o Face ID (Pearl/Romeo). Abra Panic full para ver." % len(fid))
        if pans is None:
            add("panics", "Reinícios (panics)", "nc", "Não lidos", "Não deu para copiar os panics (%s). Tente em Panic full." % tec.get("erro_panics", "?"))
        else:
            add("panics", "Reinícios (panics)", "ok" if not pans else ("atencao" if len(pans) <= 2 else "falha"),
                "Nenhum em 30 dias" if not pans else "%d em 30 dias" % len(pans), "Abra Panic full para ver a causa provável de cada um.")
        await _fecha(diag, "close", "aclose")
        tec.update({"modelo": info.get("ProductType"), "ios": info.get("ProductVersion"), "build": info.get("BuildVersion"),
                    "chaves_bateria": sorted(list(io.keys()))[:80], "chaves_disco": {k: v for k, v in disco.items() if isinstance(v, (int, float))}})
        return {"itens": itens, "tecnico": tec, "panics": pans or [], "serie": info.get("SerialNumber")}
    finally:
        await _fecha(ld, "close", "aclose")


async def acao(serial, qual):
    from pymobiledevice3.services.diagnostics import DiagnosticsService
    ld = await _conecta(serial)
    try:
        d = DiagnosticsService(ld)
        if qual == "reiniciar":
            await d.restart()
        elif qual == "desligar":
            await d.shutdown()
        else:
            raise ErroLeitura("acao", "Ação desconhecida.")
        return True
    finally:
        await _fecha(ld, "close", "aclose")


async def apagar_panics(serial=None):
    """Apaga do aparelho só os registros de panic (a tela pede confirmação antes)."""
    from pymobiledevice3.services.crash_reports import CrashReportsManager
    ld = await _conecta(serial)
    try:
        antes = len(await lista_panics(ld, 3650))
        cr = CrashReportsManager(ld)
        await cr.clear("/", match=r"(?i)panic")
        await _fecha(cr, "aclose", "close")
        return {"apagados": antes}
    finally:
        await _fecha(ld, "close", "aclose")


async def lista_apps(serial=None):
    from pymobiledevice3.services.installation_proxy import InstallationProxyService
    ld = await _conecta(serial)
    try:
        ip = InstallationProxyService(lockdown=ld)
        apps = await ip.get_apps(application_type="User", calculate_sizes=True)
        await _fecha(ip, "close", "aclose")
        icones = {}
        try:
            from pymobiledevice3.services.springboard import SpringBoardServicesService
            sb = SpringBoardServicesService(ld)
            for bid in list((apps or {}).keys())[:400]:
                try:
                    d = await sb.get_icon_pngdata(bid)
                    if d:
                        icones[bid] = "data:image/png;base64," + base64.b64encode(d).decode()
                except Exception:
                    continue
            await _fecha(sb, "close", "aclose")
        except Exception:
            pass
    finally:
        await _fecha(ld, "close", "aclose")
    out = []
    for bid, a in (apps or {}).items():
        tam = (a.get("StaticDiskUsage") or 0) + (a.get("DynamicDiskUsage") or 0)
        out.append({"nome": a.get("CFBundleDisplayName") or a.get("CFBundleName") or bid, "id": bid,
                    "versao": a.get("CFBundleShortVersionString") or a.get("CFBundleVersion"), "tamanho": tam or None,
                    "icone": icones.get(bid)})
    out.sort(key=lambda x: str(x["nome"]).lower())
    return out


# ---- registro do sistema ao vivo (syslog), lido numa linha de execução própria
SYSLOG = {"ativo": False, "linhas": [], "seq": 0, "erro": None, "fio": None}


def syslog_iniciar(serial=None):
    if SYSLOG["ativo"]:
        return True
    SYSLOG.update(ativo=True, erro=None)

    def corre():
        async def ler():
            from pymobiledevice3.services.syslog import SyslogService
            ld = await _conecta(serial)
            try:
                async for ln in SyslogService(ld).watch():
                    if not SYSLOG["ativo"]:
                        break
                    if isinstance(ln, bytes):
                        ln = ln.decode("utf-8", "replace")
                    SYSLOG["seq"] += 1
                    SYSLOG["linhas"].append((SYSLOG["seq"], ln[:600]))
                    if len(SYSLOG["linhas"]) > 4000:
                        del SYSLOG["linhas"][:1000]
            finally:
                await _fecha(ld, "close", "aclose")
        try:
            asyncio.run(ler())
        except Exception as e:
            SYSLOG["erro"] = "%s: %s" % (type(e).__name__, e)
        SYSLOG["ativo"] = False
    t = _th.Thread(target=corre, daemon=True)
    SYSLOG["fio"] = t
    t.start()
    return True


def syslog_parar():
    SYSLOG["ativo"] = False
    return True


def syslog_ler(desde=0):
    return {"ativo": SYSLOG["ativo"], "erro": SYSLOG["erro"],
            "linhas": [l for l in SYSLOG["linhas"] if l[0] > desde][-800:]}


# ======================================================================= tarefas longas
# Backup, fotos e firmware rodam numa linha de execução própria; a tela pergunta o andamento.
PASTA_REGISTROS = None
TAREFA = {"tipo": None, "ativo": False, "pct": 0, "msg": "", "erro": None, "fim": None, "log": [], "parar": False}


def _tlog(msg):
    TAREFA["msg"] = msg
    TAREFA["log"].append(time.strftime("%H:%M:%S ") + msg)
    del TAREFA["log"][:-300]


def tarefa_estado():
    return {k: TAREFA[k] for k in ("tipo", "ativo", "pct", "msg", "erro", "fim")} | {"log": TAREFA["log"][-60:]}


def tarefa_parar():
    TAREFA["parar"] = True
    return True


def _inicia(tipo, coro_fn):
    if TAREFA["ativo"]:
        raise ErroLeitura("ocupado", "Já tem uma tarefa rodando (%s). Espere terminar." % TAREFA["tipo"])
    TAREFA.update(tipo=tipo, ativo=True, pct=0, msg="Começando…", erro=None, fim=None, log=[], parar=False)

    def corre():
        try:
            TAREFA["fim"] = asyncio.run(coro_fn())
            if TAREFA["pct"] < 100 and not TAREFA["parar"]:
                TAREFA["pct"] = 100
        except ErroLeitura as e:
            TAREFA["erro"] = e.msg
        except Exception as e:
            TAREFA["erro"] = "%s: %s" % (type(e).__name__, e)
        if TAREFA["erro"]:
            _tlog("Erro: " + TAREFA["erro"])
        try:
            if PASTA_REGISTROS:
                os.makedirs(PASTA_REGISTROS, exist_ok=True)
                nome = "%s-%s-%s.txt" % (time.strftime("%Y%m%d-%H%M%S"), tipo, "erro" if TAREFA["erro"] else "ok")
                with open(os.path.join(PASTA_REGISTROS, nome), "w", encoding="utf-8") as f:
                    f.write("\n".join(TAREFA["log"]))
        except Exception:
            pass
        TAREFA["ativo"] = False
    _th.Thread(target=corre, daemon=True).start()
    return True


def backup_iniciar(serial, pasta):
    async def faz():
        from pymobiledevice3.services.mobilebackup2 import Mobilebackup2Service
        ld = await _conecta(serial)
        try:
            _tlog("Backup completo em " + pasta + ". Deixe o aparelho desbloqueado e no cabo.")
            mb = Mobilebackup2Service(ld)

            def prog(p):
                try:
                    TAREFA["pct"] = round(float(p), 1)
                    TAREFA["msg"] = "Copiando… %s%%" % str(TAREFA["pct"]).replace(".", ",")
                except Exception:
                    pass
            await mb.backup(full=True, backup_directory=pasta, progress_callback=prog)
            await _fecha(mb, "close", "aclose")
            _tlog("Backup terminado.")
            return {"pasta": os.path.join(pasta, ld.udid)}
        finally:
            await _fecha(ld, "close", "aclose")
    os.makedirs(pasta, exist_ok=True)
    return _inicia("backup", faz)


def fotos_iniciar(serial, pasta):
    async def faz():
        from pymobiledevice3.services.afc import AfcService
        ld = await _conecta(serial)
        try:
            afc = AfcService(ld)
            _tlog("Contando fotos e vídeos…")
            total = 0
            async for _r, _d, arqs in afc.walk("/DCIM"):
                total += len(arqs)
            if not total:
                _tlog("Nenhuma foto encontrada no rolo da câmera (DCIM). Se o cliente usa Fotos do iCloud com "
                      "'Otimizar armazenamento', as originais estão na nuvem.")
                return {"pasta": pasta, "copiados": 0}
            feito = {"n": 0}

            async def cb(_src, _dst):
                feito["n"] += 1
                TAREFA["pct"] = round(feito["n"] / total * 100, 1)
                TAREFA["msg"] = "%d de %d arquivos" % (feito["n"], total)
                if TAREFA["parar"]:
                    raise ErroLeitura("parado", "Cópia interrompida: %d de %d arquivos já estão na pasta." % (feito["n"], total))
            _tlog("%d arquivos. Copiando para %s" % (total, pasta))
            await afc.pull("/DCIM", pasta, callback=cb, ignore_errors=True, progress_bar=False)
            await _fecha(afc, "close", "aclose")
            _tlog("Pronto: %d arquivos copiados." % feito["n"])
            return {"pasta": os.path.join(pasta, "DCIM"), "copiados": feito["n"]}
        finally:
            await _fecha(ld, "close", "aclose")
    os.makedirs(pasta, exist_ok=True)
    return _inicia("fotos", faz)


# ======================================================================= firmware
IPSWME = "https://api.ipsw.me/v4/device/"


def firmwares_assinados(identificador):
    """Só versões que a Apple ainda assina (a lista vem do ipsw.me; o arquivo vem do servidor da Apple)."""
    import requests
    r = requests.get(IPSWME + identificador, params={"type": "ipsw"}, headers={"Accept": "application/json"}, timeout=30)
    r.raise_for_status()
    out = []
    for f in r.json().get("firmwares", []):
        if not f.get("signed"):
            continue
        url = f.get("url") or ""
        if not (url.startswith("https://updates.cdn-apple.com/") or url.startswith("http://updates-http.cdn-apple.com/")
                or ".apple.com/" in url):
            continue
        out.append({"versao": f.get("version"), "build": f.get("buildid"), "url": url, "tamanho": f.get("filesize"),
                    "sha256": f.get("sha256sum"), "data": (f.get("releasedate") or "")[:10]})
    return out


def _baixa_ipsw(fw, pasta):
    import hashlib
    import requests
    os.makedirs(pasta, exist_ok=True)
    nome = fw["url"].split("/")[-1]
    final = os.path.join(pasta, nome)
    if os.path.isfile(final):
        _tlog("Usando o arquivo já baixado: " + nome)
        return final
    parte = final + ".part"
    ja = os.path.getsize(parte) if os.path.isfile(parte) else 0
    cab = {"Range": "bytes=%d-" % ja} if ja else {}
    _tlog("Baixando %s da Apple…" % nome)
    with requests.get(fw["url"], headers=cab, stream=True, timeout=60) as r:
        r.raise_for_status()
        tot = int(r.headers.get("Content-Length") or 0) + (ja if r.status_code == 206 else 0)
        modo = "ab" if r.status_code == 206 else "wb"
        feito = ja if r.status_code == 206 else 0
        with open(parte, modo) as f:
            for bloco in r.iter_content(1 << 20):
                if TAREFA["parar"]:
                    raise ErroLeitura("parado", "Download pausado. Na próxima vez ele continua de onde parou.")
                f.write(bloco)
                feito += len(bloco)
                if tot:
                    TAREFA["pct"] = round(feito / tot * 60, 1)   # download = 0–60%
                    TAREFA["msg"] = "Baixando %.1f de %.1f GB" % (feito / 1e9, tot / 1e9)
    if fw.get("sha256"):
        _tlog("Conferindo o arquivo (SHA-256)…")
        h = hashlib.sha256()
        with open(parte, "rb") as f:
            for bloco in iter(lambda: f.read(1 << 22), b""):
                h.update(bloco)
        if h.hexdigest().lower() != fw["sha256"].lower():
            os.remove(parte)
            raise ErroLeitura("ipsw", "O arquivo baixado não confere com o da Apple e foi descartado. Tente de novo.")
    os.replace(parte, final)
    return final


def firmware_iniciar(serial, fw, apagar, pasta):
    """Atualiza (mantém dados) ou restaura (apaga tudo) com uma versão assinada pela Apple.
    Não contorna Bloqueio de Ativação: depois de restaurar, o aparelho pede o Apple ID do dono se estiver vinculado."""
    async def faz():
        caminho = _baixa_ipsw(fw, pasta)
        from ipsw_parser.ipsw import IPSW
        from pymobiledevice3.restore.device import Device
        from pymobiledevice3.restore.recovery import Behavior
        from pymobiledevice3.restore.restore import Restore
        import logging

        class _H(logging.Handler):
            def emit(self, rec):
                try:
                    m = rec.getMessage()
                except Exception:
                    return
                if m:
                    _tlog(m[:200])
                    if TAREFA["pct"] < 98:
                        TAREFA["pct"] = min(98, TAREFA["pct"] + 0.3)
        h = _H(level=logging.INFO)
        lg = logging.getLogger("pymobiledevice3")
        lg.addHandler(h)
        lg.setLevel(logging.INFO)
        try:
            ld = await _conecta(serial)
            dev = Device(lockdown=ld)
            await dev.get_is_image4_supported()
            TAREFA["pct"] = 62
            _tlog(("Restaurando (apaga tudo) para iOS %s…" if apagar else "Atualizando para iOS %s (mantém os dados)…") % fw["versao"])
            await Restore(IPSW.create_from_path(caminho), dev, behavior=Behavior.Erase if apagar else Behavior.Update).update()
            _tlog("Terminado. O aparelho vai reiniciar sozinho.")
            return {"versao": fw["versao"]}
        finally:
            lg.removeHandler(h)
    return _inicia("firmware", faz)


async def entrar_recovery(serial=None):
    ld = await _conecta(serial)
    try:
        await ld.enter_recovery()
        return True
    finally:
        await _fecha(ld, "close", "aclose")


def sair_recovery():
    try:
        from pymobiledevice3.irecv import IRecv
        ir = IRecv(timeout=10)
        ir.set_autoboot(True)
        ir.reboot()
        return True
    except Exception as e:
        raise ErroLeitura("recovery", "Não achei aparelho em modo Recovery (%s). No Windows isso pode exigir o driver libusb; "
                                      "use o Apple Devices como alternativa." % type(e).__name__)



# ======================================================================= teste guiado pelo cabo
# O técnico faz a ação no aparelho (desbloquear com o rosto, abrir a câmera…) e o programa escuta o
# registro do sistema pelo cabo nesse tempo, procurando o que o iOS diz sobre aquela peça.
GUIADO = {
    "faceid": {"proc": r"(?i)biometrickit|pearl|romeo|BiometricKit|coreauthd|FaceID",
               "falha": r"(?i)(unavailable|not available|indispon|fail|error|fault|timeout|time out|calibrat|hardware|not present|disabled|abort)",
               "ok": r"(?i)(match(ed)?\b|success|unlock(ed)?\b|authenticated|enroll(ed|ment) (complete|done))"},
    "touchid": {"proc": r"(?i)biometrickit|mesa|BiometricKit|coreauthd|TouchID",
                "falha": r"(?i)(unavailable|fail|error|fault|timeout|calibrat|hardware|not present|disabled)",
                "ok": r"(?i)(match(ed)?\b|success|unlock(ed)?\b|authenticated)"},
    "cameras": {"proc": r"(?i)camera|mediaserverd|cameracaptured|AppleH\d+CamIn|isp\b|AVCapture",
                "falha": r"(?i)(fail|error|fault|timeout|not responding|power ?off|unavailable|-1\d{4})",
                "ok": r"(?i)(streaming|started|startRunning|session running|preview started)"},
    "prox": {"proc": r"(?i)prox|backboardd|SpringBoard.*prox",
             "falha": r"(?i)(fail|error|fault|timeout|unavailable)",
             "ok": r"(?i)(proximity.*(1|true|detected|near|covered)|prox.*state)"},
}


async def teste_guiado(serial, alvo, segundos=20):
    from pymobiledevice3.services.syslog import SyslogService
    cfg = GUIADO.get(alvo)
    if not cfg:
        raise ErroLeitura("acao", "Teste guiado não disponível para este item.")
    rp, rf, ro = _re.compile(cfg["proc"]), _re.compile(cfg["falha"]), _re.compile(cfg["ok"])
    ld = await _conecta(serial)
    linhas, falhas, oks, total = [], 0, 0, 0
    try:
        svc = SyslogService(ld)
        fim = time.time() + max(5, min(60, int(segundos)))

        async def escuta():
            nonlocal falhas, oks, total
            async for ln in svc.watch():
                if isinstance(ln, bytes):
                    ln = ln.decode("utf-8", "replace")
                total += 1
                if not rp.search(ln):
                    continue
                tipo = "falha" if rf.search(ln) else ("ok" if ro.search(ln) else "")
                falhas += tipo == "falha"
                oks += tipo == "ok"
                linhas.append([tipo, ln[:400]])
                del linhas[:-400]
                if time.time() > fim:
                    break
        try:
            await asyncio.wait_for(escuta(), timeout=max(5, min(60, int(segundos))) + 2)
        except asyncio.TimeoutError:
            pass
    finally:
        await _fecha(ld, "close", "aclose")
    if not linhas:
        veredito = "sem_sinal"
    elif falhas and falhas >= oks:
        veredito = "falha"
    elif oks:
        veredito = "ok"
    else:
        veredito = "inconclusivo"
    return {"alvo": alvo, "veredito": veredito, "falhas": falhas, "oks": oks, "linhas": linhas, "total_lidas": total}


# ======================================================================= peças e números de série
# O iOS não tem um "isto é original" pelo cabo. O que dá para ler: o número de série que cada peça
# informa (bateria, câmeras, Face ID…) e, quando o aparelho expõe, o número gravado na placa na fábrica
# (syscfg). Serial da peça = serial gravado → peça do próprio aparelho. Diferente → peça trocada.
_RX_SERIAL = _re.compile(r"(?i)(serial|sn$|SrNm|ModuleSerialNum)")
SYSCFG = {"Batt": "bateria", "BCMS": "camera_traseira", "FCMS": "camera_frontal", "NvSn": "faceid", "NSrN": "faceid",
          "LCM#": "tela", "DClr": None, "MtSN": "placa", "Mod#": None}


def _texto(v):
    if isinstance(v, bytes):
        try:
            t = v.split(b"\x00")[0].decode("ascii")
            return t if t.isprintable() and len(t) >= 4 else None
        except Exception:
            return None
    if isinstance(v, str):
        return v.strip() or None
    return None


def _varre(no, caminho="", achados=None, prof=0):
    """Procura chaves com cara de número de série em qualquer nível do IORegistry."""
    achados = [] if achados is None else achados
    if prof > 12 or len(achados) > 400:
        return achados
    if isinstance(no, dict):
        for k, v in no.items():
            ks = str(k)
            if _RX_SERIAL.search(ks) or ks in SYSCFG:
                t = _texto(v)
                if t and 5 <= len(t) <= 40:
                    achados.append({"caminho": (caminho + "/" + ks).strip("/"), "chave": ks, "valor": t})
            if isinstance(v, (dict, list)):
                _varre(v, caminho + "/" + ks, achados, prof + 1)
    elif isinstance(no, list):
        for i, v in enumerate(no[:200]):
            _varre(v, caminho + "[%d]" % i, achados, prof + 1)
    return achados


PECAS_CLASSES = {
    "camera": ["AppleH16CamIn", "AppleH13CamIn", "AppleH10CamIn", "AppleH9CamIn", "AppleH6CamIn"],
    "faceid": ["ApplePearlSEPDriver", "AppleProxHIDEventDriver", "AppleSEPManager"],
    "tela": ["AppleCLCD2", "AppleCLCD", "IOMobileFramebuffer"],
    "toque": ["AppleMultitouchSPI", "AppleMultitouchDevice"],
}


async def le_pecas(serial=None, completo=False):
    from pymobiledevice3.services.diagnostics import DiagnosticsService
    ld = await _conecta(serial)
    bruto = {}
    try:
        info = dict(ld.all_values or {})
        diag = DiagnosticsService(ld)
        io = {}
        try:
            io = await diag.get_battery() or {}
        except Exception as e:
            bruto["erro_bateria"] = repr(e)
        bd = io.get("BatteryData") if isinstance(io.get("BatteryData"), dict) else {}
        bat_serial = _texto(io.get("Serial")) or _texto(bd.get("Serial")) or _texto(io.get("BatterySerialNumber"))
        nos = {}
        for grupo, classes in PECAS_CLASSES.items():
            for c in classes:
                try:
                    r = await diag.ioregistry(ioclass=c)
                except Exception:
                    r = None
                if r:
                    nos.setdefault(grupo, {})[c] = r
        arvore = None
        try:
            arvore = await diag.ioregistry(plane="IODeviceTree")
        except Exception as e:
            bruto["erro_devicetree"] = repr(e)
        servico = None
        try:
            servico = await diag.ioregistry(plane="IOService")
        except Exception as e:
            bruto["erro_ioservice"] = repr(e)
        tela_serial = None
        def acha_tela(no, prof=0):
            nonlocal tela_serial
            if tela_serial or prof > 40:
                return
            if isinstance(no, dict):
                for k, v in no.items():
                    if isinstance(v, (dict, list)):
                        acha_tela(v, prof + 1)
                    elif _re.search(r"(?i)(panel.?serial|serial.?panel|raw-panel|DisplaySerial|panel-id-serial)", str(k)):
                        t = _texto(v)
                        if t and 6 <= len(t) <= 64:
                            tela_serial = t
                            return
            elif isinstance(no, list):
                for v in no:
                    acha_tela(v, prof + 1)
        acha_tela(arvore or {})
        acha_tela(servico or {})
        gestalt = None
        try:
            gestalt = await diag.mobilegestalt(["BatterySerialNumber", "FrontFacingCameraModuleSerialNumber",
                                                "RearFacingCameraModuleSerialNumber", "PearlIDCapability", "SerialNumber"])
        except Exception as e:
            bruto["erro_gestalt"] = type(e).__name__
        fmip_chave = await _opcional(ld.get_value, "com.apple.fmip", "IsAssociated")
        await _fecha(diag, "close", "aclose")

        # serial gravado na placa (syscfg), quando o aparelho mostra
        gravado = {}
        for a in _varre(arvore or {}):
            alvo = SYSCFG.get(a["chave"])
            if alvo:
                gravado.setdefault(alvo, a["valor"])
        for k, v in (gestalt or {}).items():
            t = _texto(v)
            if not t:
                continue
            if k == "BatterySerialNumber":
                gravado.setdefault("bateria_gestalt", t)

        pecas = []
        def peca(id_, nome, lido, gravado_v, nota):
            if lido and gravado_v:
                est = "ok" if lido.upper() == gravado_v.upper() else "falha"
                val = "Original do aparelho" if est == "ok" else "Trocada ou não pareada"
            elif lido:
                est, val = "rec", "Serial lido"
            else:
                est, val = "nc", "Não informado"
            pecas.append({"id": id_, "nome": nome, "serial": lido, "gravado": gravado_v, "estado": est, "valor": val, "nota": nota})

        peca("bateria", "Bateria", bat_serial, gravado.get("bateria") or gravado.get("bateria_gestalt"),
             "Compara o serial da bateria com o gravado na placa.")
        cam = _varre(nos.get("camera", {}))
        def cam_serial(rx):
            for a in cam:
                if _re.search(rx, a["chave"]):
                    return a["valor"]
            return None
        tras = cam_serial(r"(?i)(back|rear|wide|tele)") 
        front = cam_serial(r"(?i)(front|fcam)")
        peca("camera_traseira", "Câmera traseira", tras, gravado.get("camera_traseira"), "")
        peca("camera_frontal", "Câmera frontal", front, gravado.get("camera_frontal"), "")
        fid = _varre(nos.get("faceid", {}))
        peca("faceid", "Face ID (câmera infravermelha / projetor)", fid[0]["valor"] if fid else None, gravado.get("faceid"), "")
        stf = _acha_chave(nos.get("faceid", {}), "PearlSelfTestResult")
        if stf is not None:
            for p_ in pecas:
                if p_["id"] == "faceid":
                    ok_ = str(stf) == "0"
                    p_.update(estado="ok" if ok_ else "falha", valor="Autoteste OK" if ok_ else "Autoteste falhou (código %s)" % stf,
                              nota="Resultado do autoteste que o próprio Face ID publica (PearlSelfTestResult = %s)." % stf)
        tl = _varre(nos.get("tela", {}))
        # Panel_ID (AppleCLCD2/IOMobileFramebuffer): "SERIAL+...+...". O 1º bloco é o serial do painel.
        painel_id = _texto(_acha_chave(nos.get("tela", {}), "Panel_ID")) or ""
        painel_ok = None
        if painel_id:
            ps_, painel_ok = painel_serial(painel_id)
            if painel_ok:
                tela_serial = tela_serial or ps_
        elif nos.get("tela"):
            painel_ok = False
        peca("tela", "Tela", tela_serial or (tl[0]["valor"] if tl else None), gravado.get("tela"),
             "O iOS não diz pelo cabo se a tela é original. Confira em Ajustes › Geral › Sobre › Peças e Histórico de Serviço.")
        for p_ in pecas:
            if p_["id"] == "tela":
                p_["painel_id"] = painel_id or None
                if painel_ok is False:
                    p_.update(estado="falha", valor="Sem identificação de fábrica",
                              nota="A tela não informa o código de fábrica do painel (Panel_ID vazio ou inválido). "
                                   "Isso é típico de tela paralela. Confirme em Ajustes › Geral › Sobre › Peças e Histórico de Serviço.")

        # Face ID: propriedades de autoteste/estado que o driver publica
        fid_estado = []
        def busca_estado(no, caminho=""):
            if isinstance(no, dict):
                for k, v in no.items():
                    if _re.search(r"(?i)(selftest|self-test|status|state|fault|fail|error|calib)", str(k)) and isinstance(v, (str, int, bool)):
                        fid_estado.append([caminho + "/" + str(k), v])
                    if isinstance(v, (dict, list)):
                        busca_estado(v, caminho + "/" + str(k))
            elif isinstance(no, list):
                for v in no[:100]:
                    busca_estado(v, caminho)
        busca_estado(nos.get("faceid", {}))

        res = {"pecas": pecas, "aparelho_serie": info.get("SerialNumber"), "faceid_estado": fid_estado[:60], "buscar": fmip_chave,
               "seriais_encontrados": (_varre(nos) + _varre(arvore or {}))[:200], "gravado": gravado}
        if completo:
            res["bruto"] = {"lockdown": info, "bateria": io, "ioreg": nos, "gestalt": gestalt, "erros": bruto,
                            "devicetree_tem": bool(arvore)}
            res["bruto_arvore"] = arvore
            nomes_ = []
            def nm(no, prof=0):
                if prof > 40 or len(nomes_) > 6000:
                    return
                if isinstance(no, dict):
                    n_ = no.get("IOObjectClass") or no.get("IOClass") or no.get("IORegistryEntryName")
                    if n_:
                        nomes_.append(str(n_))
                    for v in no.values():
                        if isinstance(v, (dict, list)):
                            nm(v, prof + 1)
                elif isinstance(no, list):
                    for v in no:
                        nm(v, prof + 1)
            nm(servico or {})
            res["bruto"]["nomes_ioservice"] = sorted(set(nomes_))
        return res
    finally:
        await _fecha(ld, "close", "aclose")


# ======================================================================= 1.6: tela simulada, NAND, arquivos
async def tela_simulada(serial=None, max_icones=80):
    """Ícones da tela inicial na ordem do aparelho + fundo de tela."""
    from pymobiledevice3.services.springboard import SpringBoardServicesService
    ld = await _conecta(serial)
    try:
        sb = SpringBoardServicesService(ld)
        estado = await sb.get_icon_state()
        papel, papel_tipo = None, None
        # Fundo puro (sem ícones). A "preview" do iOS novo já vem com os ícones desenhados.
        for nome in ("get_wallpaper_pngdata", "get_home_screen_wallpaper_pngdata"):
            f = getattr(sb, nome, None)
            if not f or papel:
                continue
            try:
                png = f()
                if hasattr(png, "__await__"):
                    png = await png
                if png:
                    papel, papel_tipo = "data:image/png;base64," + base64.b64encode(png).decode(), "puro"
            except Exception:
                pass
        if not papel:
            try:
                png = await sb.get_wallpaper_preview_image("homescreen")
                if png:
                    papel, papel_tipo = "data:image/png;base64," + base64.b64encode(png).decode(), "previa"
            except Exception:
                pass

        TAM = {"small": (2, 2), "medium": (4, 2), "large": (4, 4), "extralarge": (4, 4)}

        def item(x):
            if isinstance(x, dict):
                if x.get("iconLists"):  # pasta
                    filhos = [i for lst in x["iconLists"] for i in lst if isinstance(i, dict)]
                    return {"tipo": "pasta", "nome": x.get("displayName") or "Pasta",
                            "ids": [f.get("bundleIdentifier") for f in filhos[:9] if f.get("bundleIdentifier")]}
                bid = x.get("bundleIdentifier")
                if bid:
                    return {"tipo": "app", "nome": x.get("displayName") or bid.split(".")[-1], "id": bid}
                if x.get("elementType") == "widget" or x.get("iconType") == "custom" or x.get("gridSize"):
                    c, l = TAM.get(str(x.get("gridSize") or "small").lower(), (2, 2))
                    return {"tipo": "widget", "nome": x.get("displayName") or "Widget", "c": c, "l": l}
            return None
        doca = [i for i in (item(x) for x in (estado[0] if estado else [])) if i]
        paginas = [[i for i in (item(x) for x in pg) if i] for pg in (estado[1:] if estado else [])]
        ids = []
        for i in doca + [i for p in paginas for i in p]:
            if i["tipo"] == "app":
                ids.append(i["id"])
            elif i["tipo"] == "pasta":
                ids.extend(i["ids"])
        icones = {}
        for bid in list(dict.fromkeys(ids))[:max_icones]:
            try:
                d = await sb.get_icon_pngdata(bid)
                if d:
                    icones[bid] = "data:image/png;base64," + base64.b64encode(d).decode()
            except Exception:
                continue
        await _fecha(sb, "close", "aclose")
        return {"doca": doca, "paginas": paginas, "icones": icones, "papel": papel, "papel_tipo": papel_tipo}
    finally:
        await _fecha(ld, "close", "aclose")


NAND_CLASSES = ["AppleANS3NVMeController", "AppleANS3CGv2NVMeController", "AppleANS2NVMeController",
                "AppleANS2CGNVMeController", "AppleEmbeddedNVMeController", "IONVMeController", "IONVMeBlockStorageDevice"]
FAB = [("SAMSUNG", "Samsung"), ("KIOXIA", "Kioxia"), ("TOSHIBA", "Toshiba (Kioxia)"), ("HYNIX", "SK hynix"),
       ("SANDISK", "SanDisk / WD"), ("MICRON", "Micron"), ("YMTC", "YMTC"), ("WESTERN", "Western Digital")]


async def le_nand(serial=None):
    from pymobiledevice3.services.diagnostics import DiagnosticsService
    ld = await _conecta(serial)
    try:
        disco = await _opcional(ld.get_value, "com.apple.disk_usage") or {}
        diag = DiagnosticsService(ld)
        props = {}
        for c in NAND_CLASSES:
            try:
                r = await diag.ioregistry(ioclass=c)
            except Exception:
                r = None
            if not r:
                continue

            def junta(no, prof=0):
                if prof > 6:
                    return
                if isinstance(no, dict):
                    for k, v in no.items():
                        if isinstance(v, (dict, list)):
                            junta(v, prof + 1)
                        elif _re.search(r"(?i)(model|vendor|serial|firmware|revision|capacity|size|cell|tlc|mlc|qlc|"
                                        r"manufacturer|nand|die|chip|lifetime|wear|percentage|spare|endurance)", str(k)):
                            t = _texto(v) if isinstance(v, (str, bytes)) else v
                            if t not in (None, "") and not isinstance(t, (dict, list)):
                                props.setdefault(str(k), t)
                elif isinstance(no, list):
                    for v in no[:50]:
                        junta(v, prof + 1)
            junta(r)
        await _fecha(diag, "close", "aclose")
        afc_info = {}
        try:
            from pymobiledevice3.services.afc import AfcService
            afc = AfcService(ld)
            r_ = afc.get_device_info()
            if hasattr(r_, "__await__"):
                r_ = await r_
            afc_info = {k: v for k, v in (r_ or {}).items() if k.startswith("FS")}
            await _fecha(afc, "close", "aclose")
        except Exception as e:
            afc_info = {"erro": type(e).__name__}
        texto = " ".join(str(v) for v in props.values()).upper()
        fab = next((n for k, n in FAB if k in texto), None)
        celula = next((t for t in ("QLC", "TLC", "MLC", "SLC") if t in texto), None)
        modelo = next((props[k] for k in props if _re.search(r"(?i)model", k)), None)
        fw = next((props[k] for k in props if _re.search(r"(?i)firmware|revision", k)), None)
        desgaste = next((props[k] for k in props if _re.search(r"(?i)percentage|wear|lifetime", k)), None)
        return {"fabricante": fab, "celula": celula, "modelo": modelo, "firmware": fw, "desgaste": desgaste,
                "capacidade": _num(disco, "TotalDiskCapacity"), "dados_total": _num(disco, "TotalDataCapacity"),
                "livre": _num(disco, "AmountDataAvailable"), "livre_total": _num(disco, "TotalDataAvailable"),
                "sistema": _num(disco, "TotalSystemCapacity"),
                "disco": {k: v for k, v in disco.items() if isinstance(v, (int, float)) and not isinstance(v, bool)},
                "afc": afc_info,
                "propriedades": props}
    finally:
        await _fecha(ld, "close", "aclose")


async def arquivos_lista(serial=None, pasta="/"):
    """Pasta de mídia do aparelho (a mesma que o Finder/Fotos enxergam pelo cabo)."""
    from pymobiledevice3.services.afc import AfcService
    ld = await _conecta(serial)
    try:
        afc = AfcService(ld)
        itens = []
        for n in sorted(await afc.listdir(pasta)):
            if n in (".", ".."):
                continue
            c = (pasta.rstrip("/") + "/" + n) if pasta != "/" else "/" + n
            try:
                st = await afc.stat(c)
            except Exception:
                st = {}
            itens.append({"nome": n, "caminho": c, "pasta": st.get("st_ifmt") == "S_IFDIR",
                          "tamanho": int(st.get("st_size") or 0)})
        await _fecha(afc, "close", "aclose")
        itens.sort(key=lambda x: (not x["pasta"], x["nome"].lower()))
        return {"pasta": pasta, "itens": itens}
    finally:
        await _fecha(ld, "close", "aclose")


def arquivos_baixar_iniciar(serial, origem, destino):
    async def faz():
        from pymobiledevice3.services.afc import AfcService
        ld = await _conecta(serial)
        try:
            afc = AfcService(ld)
            _tlog("Copiando %s…" % origem)
            n = {"x": 0}

            async def cb(_s, _d):
                n["x"] += 1
                TAREFA["msg"] = "%d arquivos copiados" % n["x"]
                if TAREFA["parar"]:
                    raise ErroLeitura("parado", "Cópia interrompida.")
            await afc.pull(origem, destino, callback=cb, ignore_errors=True, progress_bar=False)
            await _fecha(afc, "close", "aclose")
            _tlog("Pronto: %d arquivo(s) em %s" % (n["x"], destino))
            return {"pasta": destino}
        finally:
            await _fecha(ld, "close", "aclose")
    os.makedirs(destino, exist_ok=True)
    return _inicia("arquivos", faz)
