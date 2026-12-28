# -*- coding: utf-8 -*-
""" Escreve o Excel dos esgotos: uma folha para os RNI, outra para os tubos
de queda e outra para os coletores. Mesmo aspeto do relatório de águas.
Não depende do Revit.
"""

import xlsxwriter

import rpae_esgotos as regras

# (título da coluna, chave, formato dos números)
ENTRADAS = [("Afluente", "nome", None), ("Compartimento", "sala", None),
            ("Caudal de descarga (l/min)", "q", "0")]
INICIO = [("Qacumulado (l/min)", "qa", "0"),
          ("Qcálculo (l/min)", "qcal", "0.00"),
          ("Dcálculo (mm)", "dcal", "0.00"), ("Dnominal (mm)", "dn", "0"),
          ("Dinterno (mm)", "dint", "0.0")]
HORIZONTAL = INICIO + [("Inclinação (%)", "i", "0.0"), ("h/D", "hd", "0.00"),
                       ("v (m/s)", "v", "0.00"),
                       ("Tensão de arrastamento (Pa)", "tau", "0.00")]
QUEDA = INICIO + [("Taxa de ocupação (%)", "taxa", "0.0"),
                  ("Taxa máxima (%)", "taxa_max", "0.0")]

FOLHAS = [("RNI", "RNI", "Ramais não individuais", HORIZONTAL),
          ("TQ", "Tubos de Queda", "Tubos de queda", QUEDA),
          ("COL", "Coletores", "Coletores", HORIZONTAL)]


TOLERANCIA = 0.0001

NOTAS = {
    "RNI": "A vermelho, o que não cumpre: h/D até {:.2f} e inclinação entre "
           "{:.0f}% e {:.0f}%.".format(
               regras.H_D_MAX, regras.INCLINACAO_MIN * 100,
               regras.INCLINACAO_MAX * 100),
    "TQ": "A vermelho, o que não cumpre: taxa de ocupação até à taxa máxima, "
          "só com ventilação primária."}
NOTAS["COL"] = NOTAS["RNI"][:-1] + (
    ", v de pelo menos {:.1f} m/s e tensão de arrastamento de pelo menos "
    "{:.2f} Pa.".format(regras.VELOCIDADE_MIN, regras.TENSAO_MIN))


def falhas(tipo, e):

    """{coluna: explicação} do que não cumpre num elemento."""

    r = {}

    if tipo == "TQ":
        if e["taxa"] != "-" and e["taxa"] > e["taxa_max"] + 0.01:
            r["taxa"] = "taxa de ocupação de {:.1f}%, máximo {:.1f}%".format(
                e["taxa"], e["taxa_max"])
        return r

    if e["hd"] > regras.H_D_MAX + 0.001:
        r["hd"] = "h/D de {:.2f}, máximo {:.2f}".format(
            e["hd"], regras.H_D_MAX)
    if (e["i"] / 100 < regras.INCLINACAO_MIN - TOLERANCIA
            or e["i"] / 100 > regras.INCLINACAO_MAX + TOLERANCIA):
        r["i"] = "inclinação de {:.1f}%, fora de {:.0f}% a {:.0f}%".format(
            e["i"], regras.INCLINACAO_MIN * 100, regras.INCLINACAO_MAX * 100)
    if tipo == "COL":
        if e["v"] < regras.VELOCIDADE_MIN:
            r["v"] = "velocidade de {:.2f} m/s, mínimo {:.1f}".format(
                e["v"], regras.VELOCIDADE_MIN)
        if e["tau"] < regras.TENSAO_MIN:
            r["tau"] = "tensão de arrastamento de {:.2f} Pa, mínimo " \
                "{:.2f}".format(e["tau"], regras.TENSAO_MIN)
    return r


def escrever(caminho, dados):

    """
    dados: {"RNI", "TQ" ou "COL": [dict(nome, afluentes, qa, qcal, ...)]},
    com afluentes = [dict(nome, sala, q)].
    """

    livro = xlsxwriter.Workbook(caminho)
    titulo = livro.add_format({
        "bold": True, "align": "center", "valign": "vcenter",
        "bg_color": "#0a5e55", "border": 1, "font_color": "#ffffff"})
    cabecalho = livro.add_format({
        "bold": True, "bg_color": "#08544c", "border": 1, "align": "center",
        "font_color": "#ffffff", "rotation": 90, "text_wrap": True})
    nota = livro.add_format({"italic": True, "font_color": "#595959"})
    formatos = {}

    def formato(numero, negrito=False, mau=False):
        k = (numero, negrito, mau)
        if k not in formatos:
            f = {"border": 1, "valign": "vcenter", "align": "center"}
            if numero:
                f["num_format"] = numero
            if negrito or mau:
                f["bold"] = True
            if mau:
                f.update({"bg_color": "#ffc7ce", "font_color": "#9c0006"})
            formatos[k] = livro.add_format(f)
        return formatos[k]

    for tipo, nome, texto, resultados in FOLHAS:

        folha = livro.add_worksheet(nome)
        colunas = [("Elemento", "nome", None)] + ENTRADAS + resultados
        folha.merge_range(0, 0, 0, len(colunas) - 1, texto, titulo)

        for c, x in enumerate(colunas):
            folha.write(1, c, x[0], cabecalho)
        folha.set_row(1, 100)

        linha = 2

        for e in dados.get(tipo, []):

            seus = e["afluentes"] or [{"nome": "-", "sala": "", "q": ""}]
            ultima = linha + len(seus) - 1

            for n, a in enumerate(seus):
                for c, (t, chave, numero) in enumerate(ENTRADAS):
                    folha.write(linha + n, c + 1, a[chave], formato(numero))

            maus = falhas(tipo, e)
            fixas = [(0, e["nome"], formato(None, True))]
            fixas += [(c + 1 + len(ENTRADAS), e[chave],
                       formato(numero, mau=chave in maus))
                      for c, (t, chave, numero) in enumerate(resultados)]

            for c, valor, f in fixas:
                if ultima > linha:
                    folha.merge_range(linha, c, ultima, c, valor, f)
                else:
                    folha.write(linha, c, valor, f)

            linha = ultima + 1

        folha.write(linha + 1, 0, NOTAS[tipo], nota)
        afluentes = [a for e in dados.get(tipo, []) for a in e["afluentes"]]
        folha.set_column(0, 0, 10)
        for c, chave in ((1, "nome"), (2, "sala")):
            folha.set_column(c, c, max(
                [14] + [len(a[chave]) + 2 for a in afluentes]))
        folha.set_column(3, len(colunas) - 1, 9)
        folha.freeze_panes(2, 1)
        folha.set_landscape()
        folha.set_paper(9)
        folha.fit_to_pages(1, 0)
        folha.repeat_rows(0, 1)

    livro.close()
