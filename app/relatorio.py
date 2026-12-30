# -*- coding: utf-8 -*-
"""Relatório de testes pelo cabo em PDF (fpdf2, fontes padrão latin-1)."""
import time
from fpdf import FPDF

COR = {"ok": (31, 157, 85), "atencao": (214, 140, 0), "falha": (214, 48, 49), "nc": (140, 140, 150), "info": (60, 110, 210), "rec": (60, 110, 210)}
ROT = {"ok": "OK", "atencao": "Atenção", "falha": "Falha", "nc": "Não confirmado", "info": "Info", "rec": "Peça reconhecida"}


def _t(s):
    return str(s if s is not None else "").replace("\u2019", "'").replace("\u2013", "-").replace("\u2014", "-") \
        .encode("latin-1", "replace").decode("latin-1")


def gera(caminho, dados, logo=None, loja=None):
    ap = dados.get("aparelho") or {}
    itens = dados.get("itens") or []
    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(True, 16)
    pdf.add_page()
    if logo:
        try:
            pdf.image(logo, x=15, y=12, h=13)
        except Exception:
            pass
    pdf.set_font("Helvetica", "B", 15)
    pdf.set_xy(80, 12)
    pdf.cell(115, 7, _t("Relatório de testes do aparelho"), align="R")
    pdf.set_font("Helvetica", "", 9)
    pdf.set_xy(80, 19)
    if loja:
        ident = " · ".join(x for x in (loja.get("nome"), loja.get("telefone"), loja.get("site")) if x)
        pdf.cell(115, 5, _t(time.strftime("%d/%m/%Y %H:%M") + " · " + ident), align="R")
        if loja.get("endereco"):
            pdf.set_xy(80, 24)
            pdf.cell(115, 4, _t(loja["endereco"]), align="R")
    else:
        pdf.cell(115, 5, _t(time.strftime("%d/%m/%Y %H:%M") + " · iFix Go · ifixgo.com.br"), align="R")
    pdf.set_draw_color(225, 225, 230)
    pdf.line(15, 30, 195, 30)
    pdf.set_y(34)
    linhas = [("Aparelho", ap.get("nome")), ("Modelo", ap.get("identificador")), ("iOS", ap.get("ios")),
              ("Número de série", ap.get("serie")), ("Capacidade", ap.get("capacidade")), ("Cliente", dados.get("cliente")),
              ("OS / referência", dados.get("os")), ("Técnico", dados.get("tecnico"))]
    linhas = [l for l in linhas if l[1]]
    pdf.set_font("Helvetica", "", 9.5)
    for i, (k, v) in enumerate(linhas):
        x = 15 + (i % 2) * 90
        if i % 2 == 0 and i:
            pdf.ln(6)
        pdf.set_x(x)
        pdf.set_text_color(120, 120, 130)
        pdf.cell(30, 6, _t(k))
        pdf.set_text_color(20, 20, 25)
        pdf.cell(58, 6, _t(v))
    pdf.ln(10)
    cont = {}
    for it in itens:
        cont[it["estado"]] = cont.get(it["estado"], 0) + 1
    pdf.set_font("Helvetica", "B", 10)
    pdf.set_x(15)
    for est in ("ok", "rec", "atencao", "falha", "nc"):
        if cont.get(est):
            pdf.set_fill_color(*COR[est])
            pdf.set_text_color(255, 255, 255)
            pdf.cell(33, 7, _t("%s: %d" % (ROT[est], cont[est])), fill=True, align="C")
            pdf.cell(3, 7, "")
    pdf.ln(11)
    pdf.set_text_color(20, 20, 25)
    for it in itens:
        if pdf.get_y() > 268:
            pdf.add_page()
        y = pdf.get_y()
        pdf.set_fill_color(*COR.get(it["estado"], COR["nc"]))
        pdf.ellipse(16, y + 1.8, 3.2, 3.2, style="F")
        pdf.set_xy(22, y)
        pdf.set_font("Helvetica", "B", 9.5)
        pdf.cell(60, 7, _t(it["titulo"]))
        pdf.set_font("Helvetica", "", 9.5)
        pdf.cell(55, 7, _t(it["valor"]))
        pdf.set_text_color(*COR.get(it["estado"], COR["nc"]))
        pdf.cell(0, 7, _t(ROT.get(it["estado"], "")), align="R")
        pdf.set_text_color(20, 20, 25)
        pdf.ln(7)
        if it.get("detalhe") and it["estado"] in ("atencao", "falha", "rec"):
            pdf.set_x(22)
            pdf.set_font("Helvetica", "", 8.5)
            pdf.set_text_color(110, 110, 120)
            pdf.multi_cell(173, 4.5, _t(it["detalhe"]))
            pdf.set_text_color(20, 20, 25)
            pdf.ln(1)
        pdf.set_draw_color(238, 238, 242)
        pdf.line(22, pdf.get_y(), 195, pdf.get_y())
    if dados.get("obs"):
        pdf.ln(5)
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(0, 6, _t("Observações"), new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 9.5)
        pdf.multi_cell(180, 5, _t(dados["obs"]))
    pdf.ln(6)
    pdf.set_font("Helvetica", "", 8)
    pdf.set_text_color(120, 120, 130)
    pdf.multi_cell(180, 4, _t("Testes feitos pelo cabo USB com o programa iFix Go Bancada. \"Peça reconhecida\" quer dizer que a "
                              "placa vê a peça, mas não prova que ela funciona. \"Não confirmado\" quer dizer que o aparelho não "
                              "informou o item pelo cabo; não indica defeito. Itens de tela, toque, áudio e câmera "
                              "devem ser conferidos também no próprio aparelho. "
                              + ((loja.get("garantia") or "") if loja else "Garantia de 1 ano nos reparos da iFix Go.")))
    pdf.output(caminho)
    return caminho
