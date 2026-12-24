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
                "armazenamento_livre": livre_real if livre_real is not None else livre_total,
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
