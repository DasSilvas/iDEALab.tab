# -*- coding: utf-8 -*-

__title__ = "2-Cálculo Pluviais"
__doc__ = "Lê as áreas EP_Drenar, calcula as caleiras, marca a rede pluvial e preenche os parâmetros. Não altera a geometria"
__author__ = "Joao Ferreira, OE nº 86233"

# ============================================================
# Sem tubos no modelo, calcula só as caleiras. Com a rede traçada ou
# modelada à mão, marca-a pelas ligações e calcula tudo.
# ============================================================

import os
import sys

raiz_tab = os.path.abspath(os.path.join(
    os.path.dirname(__file__), "..", "..", ".."))

if raiz_tab not in sys.path:
    sys.path.insert(0, raiz_tab)

from Autodesk.Revit.DB import *

import esgotos as esg
import pluviais as plu
import pluviais_marcas
import rpae_pluviais as regras

doc = __revit__.ActiveUIDocument.Document
avisos = []


def acumular_caixas(caixas):

    """
    Passa o caudal de caixa em caixa. O Revit só atualiza o caudal do
    tubo de saída depois de gravar, por isso repete até nada mudar.
    """

    ligacoes = [(c, plu.ligacoes_caixa(doc, c)[1]) for c in caixas]

    def passagem():
        mudou = False
        for caixa, entradas in ligacoes:
            total = sum([esg.caudal(t) for t in entradas])
            p = caixa.LookupParameter("Caudal acumulado")
            if abs(p.AsDouble() - total) > 0.001:
                p.Set(total)
                mudou = True
        return mudou

    for n in range(len(caixas) + 2):
        if not esg.executar(doc, "Caudal acumulado das caixas", passagem):
            return

    raise Exception("O caudal das caixas não estabiliza: verificar se há "
                    "caixas ligadas em círculo.")


def escrever(tubo, valores):

    for nome in ["Qcal", "Dcal", "Velocidade", "Tensao Arrastamento", "h/d"]:
        tubo.LookupParameter(nome).Set(float(valores.get(nome, 0)))


def calcular(tubos, marcas, caleiras, cheia):

    # A água que cada tubo de queda pode ter por cima: a menor das caleiras
    limites = {}
    for x in caleiras:
        nome = marcas.queda_da_caleira(x["e"])
        if nome:
            limites[nome] = min(limites.get(nome, 9), x["limite"])

    for t in tubos:

        tipo = esg.tipo_tubo(t)

        if not tipo:
            continue

        q = esg.caudal(t)
        nome = "{} (tubo {})".format(esg.troco(t), t.Id)

        if q <= 0:
            avisos.append("{}: sem caudal".format(nome))
            escrever(t, {})
            continue

        if tipo == "TQ":
            escrever(t, {"Qcal": q, "Dcal": regras.d_cal_tq(
                q, limites.get(esg.troco(t), 0.025))})
            continue

        # As descidas a 45° contam com a inclinação máxima
        i = esg.inclinacao(t)
        if esg.e_queda(t):
            i = regras.INCLINACAO_MAX

        d_int = t.get_Parameter(
            BuiltInParameter.RBS_PIPE_INNER_DIAM_PARAM).AsDouble() * 304.8
        h_d, v, tau = regras.escoamento(q, d_int, i)

        escrever(t, {"Qcal": q, "Dcal": regras.d_cal(q, i, cheia),
                     "h/d": h_d, "Velocidade": v,
                     "Tensao Arrastamento": tau})

        if i < regras.INCLINACAO_LIMITE - 0.0001:
            avisos.append("{}: {:.2f}%, abaixo do mínimo de 0,5%".format(
                nome, i * 100))
        elif i < regras.INCLINACAO_MIN - 0.0001:
            avisos.append("{}: {:.2f}%, abaixo de 1%, o aconselhado".format(
                nome, i * 100))
        elif i > regras.INCLINACAO_MAX + 0.0001:
            avisos.append("{}: {:.2f}%, acima de 4%".format(nome, i * 100))

        if h_d > 0.999:
            avisos.append("ATENÇÃO, {}: o caudal não cabe no tubo".format(
                nome))
        elif not cheia and h_d > 0.501:
            avisos.append("{}: h/D = {:.2f}, acima de meia secção".format(
                nome, h_d))


def mostrar(caleiras, opcoes, nomes):

    print("Região {} | {} anos | {:.2f} l/min por m2 | {}".format(
        opcoes["regiao"], opcoes["retorno"], opcoes["chuva"],
        "secção cheia" if opcoes["cheia"] else "meia secção"))
    print("")
    print("CALEIRAS")

    def ordem(x):
        n = x["area"].Number if x["area"] is not None else "~"
        return (len(n), n)

    for x in sorted(caleiras, key=ordem):
        if x["area"] is None:
            print("caleira {} | sem área".format(x["e"].Id))
            continue
        print("área {}{} | {:.1f} m2 | {:.0f} l/min | {} a {}% leva {:.0f}, "
              "chegam {:.0f} ({:.0f}% de um lado) | água {:.0f} de {:.0f} mm "
              "| DN{}".format(
                  x["area"].Number,
                  " " + nomes[x["e"].Id] if nomes.get(x["e"].Id) else "",
                  x["m2"], x["q"], x["nome"], x["i"], x["capacidade"],
                  x["q"] * x["parte"], x["parte"] * 100, x["agua"] * 1000,
                  x["limite"] * 1000, x["dn"]))

    print("Total: {:.1f} m2, {:.0f} l/min".format(
        sum([x["m2"] for x in caleiras]), sum([x["q"] for x in caleiras])))
    print("")


def principal():

    caleiras, lidos, opcoes = plu.ler_caleiras(doc)
    avisos.extend(lidos)

    tubos = plu.tubos(doc)
    caixas = plu.caixas(doc)
    marcas = None
    nomes = {}

    if tubos:
        esg.validar_parametros(tubos, caixas)
        for c in caixas:
            n = len(plu.ligacoes_caixa(doc, c)[0])
            if n > 1:
                raise Exception(
                    "A caixa {} tem {} tubos ligados ao conector. Só o de "
                    "saída deve estar ligado; as entradas só tocam na "
                    "caixa.".format(c.Id, n))

    def caudais():
        for x in caleiras:
            plu.escrever_caleira(x)

    tg = TransactionGroup(doc, "Cálculo Pluviais")
    tg.Start()

    try:
        esg.executar(doc, "Caudal das caleiras", caudais)

        if tubos:
            marcas = pluviais_marcas.Marcas(doc, tubos, caixas)
            marcas.ler()

            def marcar():
                marcas.escrever()
                for x in caleiras:
                    nomes[x["e"].Id] = marcas.queda_da_caleira(x["e"])
                    if x["area"] is not None and nomes[x["e"].Id]:
                        plu.dar_nome(x["area"], nomes[x["e"].Id])

            esg.executar(doc, "Marcas dos pluviais", marcar)
            if caixas:
                acumular_caixas(caixas)
            esg.executar(doc, "Parâmetros dos pluviais", lambda: calcular(
                tubos, marcas, caleiras, opcoes["cheia"]))
        tg.Assimilate()
    except:
        tg.RollBack()
        print("ERRO, o modelo não foi alterado.")
        raise

    mostrar(caleiras, opcoes, nomes)

    if marcas is not None:
        marcas.resumo()
        avisos.extend(marcas.avisos)
        for x in caleiras:
            if x["area"] is not None and not nomes.get(x["e"].Id):
                avisos.append("área {}: a caleira não está ligada a nenhum "
                              "tubo de queda".format(x["area"].Number))
    else:
        print("Ainda não há tubos {}: calculadas só as caleiras.".format(
            plu.SISTEMA))

    avisos.sort(key=lambda a: not a.startswith("ATENÇÃO"))

    for a in avisos:
        print("AVISO: " + a)

    if not avisos:
        print("Sem avisos.")


principal()
