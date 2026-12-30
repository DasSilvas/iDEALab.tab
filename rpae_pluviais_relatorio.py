# -*- coding: utf-8 -*-
""" Escreve o Excel dos pluviais: dados, caleiras, tubos de queda e coletores.
Mesmo aspeto do relatório dos esgotos. Não depende do Revit.
"""

import rpae_pluviais as regras
import rpae_relatorio

# (título da coluna, chave, formato dos números)
CALEIRA = [("Tubo de queda", "tq", None), ("Área drenada (m²)", "m2", "0.0"),
           ("Caudal (l/min)", "q", "0.0"), ("Caleira (mm)", "tipo", None),
           ("Inclinação (%)", "i", "0.0"),
           ("Caudal do lado maior (l/min)", "lado", "0.0"),
           ("Capacidade (l/min)", "cap", "0.0"),
           ("Água sobre o tubo de queda (mm)", "agua", "0"),
           ("Água máxima (mm)", "limite", "0")]
AFLUENTES = [("Afluente", "nome", None), ("Área drenada (m²)", "m2", "0.0"),
             ("Caudal (l/min)", "q", "0.0")]
TUBO = [("Qacumulado (l/min)", "qa", "0.0"), ("Dcálculo (mm)", "dcal", "0.0"),
        ("Dnominal (mm)", "dn", "0"), ("Dinterno (mm)", "dint", "0.0")]
QUEDA = TUBO + [("Água na caleira (mm)", "agua", "0"),
                ("Água máxima (mm)", "limite", "0"),
                ("Pé como coletor: comprimento (m)", "pe_l", "0.0"),
                ("Pé: inclinação (%)", "pe_i", "0.0"),
                ("Pé: Dcálculo (mm)", "pe_dcal", "0.0"),
                ("Pé: Dnominal (mm)", "pe_dn", "0"),
                ("Pé: Dinterno (mm)", "pe_dint", "0.0"),
                ("Descarrega em", "para", None)]
HORIZONTAL = TUBO[:1] + [("Inclinação (%)", "i", "0.0")] + TUBO[1:] + [
    ("Descarrega em", "para", None)]

FOLHAS = [("CAL", "Caleiras", "Caleiras", CALEIRA, ()),
          ("RNP", "RNP", "Ramais não individuais", HORIZONTAL, AFLUENTES),
          ("TQ", "Tubos de Queda", "Tubos de queda", QUEDA, AFLUENTES),
          ("COL", "Coletores", "Coletores", HORIZONTAL,
           AFLUENTES[:1] + AFLUENTES[2:])]


def notas(tipo):

    if tipo == "CAL":
        return ["Capacidade com a água a {:.0f}/10 da altura. O caudal do "
                "lado maior é o que chega à descarga pelo lado da caleira que "
                "traz mais água.".format(regras.LAMINA * 10),
                "A vermelho, o que não cumpre."]
    if tipo == "TQ":
        return ["O pé conta como coletor quando tem mais de {} vezes o DN do "
                "tubo de queda, da prumada à face da caixa.".format(
                    regras.DIAMETROS_PE),
                "A vermelho, o que não cumpre: DN de pelo menos {}, água até "
                "à máxima, e pé com DN de pelo menos {}, inclinação e "
                "diâmetro.".format(regras.DN_MIN_TQ, regras.DN_MIN_PE)]
    return ["A vermelho, o que não cumpre: Dinterno de pelo menos o Dcálculo"
            "{} e inclinação entre {:.1f}% e {:.0f}%.".format(
                ", DN de pelo menos {}".format(regras.DN_MIN_COLETOR)
                if tipo == "COL" else "", regras.INCLINACAO_LIMITE * 100,
                regras.INCLINACAO_MAX * 100)]


def _horizontal(e, dn_min, k=""):
    r = {}
    if e[k + "dcal"] > e[k + "dint"] + 0.05:
        r[k + "dint"] = "diâmetro interior de {:.0f} mm, precisa de " \
            "{:.0f}".format(e[k + "dint"], e[k + "dcal"])
    if e[k + "dn"] < dn_min:
        r[k + "dn"] = "DN{}, mínimo DN{}".format(e[k + "dn"], dn_min)
    if not (regras.INCLINACAO_LIMITE * 100 - 0.01 <= e[k + "i"]
            <= regras.INCLINACAO_MAX * 100 + 0.01):
        r[k + "i"] = "inclinação de {:.1f}%, fora de {:.1f}% a " \
            "{:.0f}%".format(e[k + "i"], regras.INCLINACAO_LIMITE * 100,
                             regras.INCLINACAO_MAX * 100)
    return r


def falhas(tipo, e):

    """{coluna: explicação} do que não cumpre num elemento."""

    if tipo == "COL":
        return _horizontal(e, regras.DN_MIN_COLETOR)
    if tipo == "RNP":
        return _horizontal(e, regras.DN_MIN_RNI)
    r = {}
    if e["agua"] > e["limite"] + 0.5:
        r["agua"] = "{:.0f} mm de água na caleira, máximo {:.0f}".format(
            e["agua"], e["limite"])
    if tipo == "CAL":
        if e["lado"] > e["cap"] + 0.1:
            r["lado"] = "chegam {:.0f} l/min e a caleira leva {:.0f}".format(
                e["lado"], e["cap"])
        if not regras.CALEIRA_MIN <= e["i"] <= regras.CALEIRA_MAX:
            r["i"] = "caleira com {:.1f}%, fora de {} a {}%".format(
                e["i"], regras.CALEIRA_MIN, regras.CALEIRA_MAX)
        return r
    if e["dn"] < regras.DN_MIN_TQ:
        r["dn"] = "DN{}, mínimo DN{}".format(e["dn"], regras.DN_MIN_TQ)
    if e["pe_l"] != "-":
        pe = _horizontal(e, max(regras.DN_MIN_PE, e["dn"]), "pe_")
        r.update([(k, "pé com " + pe[k]) for k in pe])
    return r


def _dados(livro, o):

    """A folha com o que serve de base às contas."""

    a, b = regras.CURVAS[o["retorno"]][o["regiao"]]
    linhas = [
        ("Região pluviométrica", o["regiao"]),
        ("Período de retorno (anos)", o["retorno"]),
        ("Duração da chuvada (min)", regras.DURACAO),
        ("a", a), ("b", b),
        ("Intensidade (mm/h)", round(o["chuva"] * 60, 2)),
        ("Intensidade (l/min por m²)", round(o["chuva"], 3)),
        ("Coeficiente de escoamento", regras.ESCOAMENTO),
        ("Entrada do tubo de queda, α e β", "{} e {}".format(
            regras.ALFA, regras.BETA)),
        ("Coletores", "secção cheia" if o["cheia"] else "meia secção"),
        ("Ks dos coletores", regras.KS),
        ("DN mínimo dos tubos de queda", regras.DN_MIN_TQ),
        ("DN mínimo dos coletores", regras.DN_MIN_COLETOR),
        ("DN mínimo dos pés que contam como coletor", regras.DN_MIN_PE)]
    folha = livro.livro.add_worksheet("Dados")
    folha.merge_range(0, 0, 0, 1, "Drenagem de águas pluviais", livro.titulo)
    for n, (nome, valor) in enumerate(linhas):
        folha.write(n + 1, 0, nome, livro.formato(None, True))
        folha.write(n + 1, 1, valor, livro.formato(None))
    folha.write(len(linhas) + 2, 0, "Decreto Regulamentar 23/95 e Vítor "
                "Pedroso, Manual dos Sistemas Prediais.", livro.nota)
    folha.set_column(0, 0, 44)
    folha.set_column(1, 1, 16)
    folha.set_paper(9)


def escrever(caminho, dados):

    """dados: o que pluviais_relatorio.ler devolve."""

    livro = rpae_relatorio.Livro(caminho)
    _dados(livro, dados["opcoes"])
    for tipo, nome, texto, resultados, entradas in FOLHAS:
        if tipo == "RNP" and not dados[tipo]:
            continue
        livro.tabela(nome, texto, resultados, dados[tipo],
                     lambda e, tipo=tipo: falhas(tipo, e), notas(tipo),
                     entradas, largas=("tipo", "para"))
    livro.fechar()
