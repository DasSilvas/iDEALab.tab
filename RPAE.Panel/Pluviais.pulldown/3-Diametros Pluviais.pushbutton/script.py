# -*- coding: utf-8 -*-

__title__ = "3-Diâmetros Pluviais"
__doc__ = "Acerta os diâmetros dos tubos, acessórios, caixas e caleiras pelo cálculo e pelos mínimos. Só é preciso se a rede for feita ou mudada à mão"
__author__ = "Joao Ferreira, OE nº 86233"

# ============================================================
# Correr depois do botão 2. No fim, faz outra vez o cálculo do 2.
# Tubos de queda pelo caudal e pela água na caleira; pés com mais de
# 10 x DN como coletores; coletores com o caudal e a inclinação reais.
# ============================================================

import os
import sys

raiz_tab = os.path.abspath(os.path.join(
    os.path.dirname(__file__), "..", "..", ".."))

if raiz_tab not in sys.path:
    sys.path.insert(0, raiz_tab)

from Autodesk.Revit.DB import *

import esgotos as esg
import pluviais_calculo as calculo
import pluviais_diametros as diametros

CONFIRMAR = globals().get("CONFIRMAR", True)

doc = __revit__.ActiveUIDocument.Document


def principal():

    caleiras, avisos, opcoes, m = calculo.confirmar(doc)
    dn, boca, quedas = diametros.propor(m, caleiras, opcoes["cheia"], avisos)
    refazer = diametros.a_refazer(m, dn, quedas, caleiras)
    atual = diametros.dn_atual
    a_mudar = [t for t in m.tubos if t.Id in dn and dn[t.Id] != atual(t)
               and t.Id not in m.tq]

    faltam = set([dn[t.Id] for t in a_mudar])
    for nome in refazer:
        faltam |= set([n for n in quedas[nome] if n])
    if faltam:
        ha = set([int(round(s.NominalDiameter * 304.8))
                  for s in m.tubos[0].PipeSegment.GetSizes()])
        if faltam - ha:
            raise Exception("O tipo de tubo não tem DN{}. Acrescentar o "
                            "tamanho ao segmento no Revit.".format(
                                ", DN".join([str(n) for n in
                                             sorted(faltam - ha)])))

    print("DIÂMETROS PROPOSTOS")
    resumo = {}
    for t in a_mudar:
        k = (esg.troco(t) or "ramal", atual(t), dn[t.Id])
        resumo[k] = resumo.get(k, 0) + 1
    for k in sorted(resumo):
        print("{} | DN{} -> DN{} | {} tubo(s)".format(*(k + (resumo[k],))))
    for nome in sorted(refazer):
        d, pe = quedas[nome]
        tem = sorted(set([atual(m.el[i]) for i in m.tq if m.tq[i] == nome]))
        print("{} | DN{} -> DN{}{}{}".format(
            nome, "/".join([str(n) for n in tem]), d,
            ", com o pé em DN{}".format(pe) if pe and pe != d else "",
            "" if refazer[nome] else " | ramificado, muda no sítio"))
    bocas = [x for x in caleiras if boca[x["e"].Id] != x["dn"]]
    for x in bocas:
        print("área {} | caleira DN{} -> DN{}".format(
            x["area"].Number, x["dn"], boca[x["e"].Id]))
    saidas = []
    for c in m.ordem:
        s = [i for i in m.col if m.col[i] == c]
        d = int(round(m.caixas[c].LookupParameter(
            "Diâmetro").AsDouble() * 304.8))
        if s and dn[s[0]] != d:
            saidas.append(c)
            print("{} | caixa DN{} -> DN{}".format(m.marca[c], d, dn[s[0]]))
    print("")

    mensagem = "{} tubos, {} tubos de queda, {} caleiras e {} caixas a " \
        "mudar.".format(len(a_mudar), len(refazer), len(bocas), len(saidas))

    if not (a_mudar or refazer or bocas or saidas):
        print("Os diâmetros já estão certos.")
        for a in avisos:
            print("AVISO: " + a)
        return

    print(mensagem)

    if CONFIRMAR:
        from pyrevit import forms
        if not forms.alert(
                mensagem + "\n\nA lista está na janela de resultados. "
                "Alterar o modelo?", title=__title__, yes=True, no=True):
            print("Cancelado: o modelo não foi alterado.")
            return

    antes = diametros.soltas(doc)
    tg = TransactionGroup(doc, "Diâmetros Pluviais")
    tg.Start()

    try:
        final = esg.executar(doc, "Diâmetros Pluviais", lambda: (
            diametros.mudar(
                doc, m, dn, boca, quedas, refazer, caleiras)))
        if diametros.soltas(doc) > antes:
            raise Exception("Perderam-se ligações entre tubos.")
        errados = [i for i in final if atual(doc.GetElement(i)) != final[i]]
        if errados:
            raise Exception("{} tubos não ficaram com o diâmetro proposto: "
                            "ids {}.".format(len(errados), ", ".join(
                                [str(i) for i in errados])))
        print("Diâmetros alterados.")
        print("")
        print("=== CÁLCULO ===")
        calculo.calcular(doc)
        tg.Assimilate()
    except:
        tg.RollBack()
        print("ERRO, o modelo não foi alterado.")
        raise


principal()
