# -*- coding: utf-8 -*-

__title__ = "4-Apagar Rede Pluvial"
__doc__ = "Apaga só o que o botão 1 dos pluviais criou. As caleiras, as áreas e as caixas colocadas à mão ficam"
__author__ = "Joao Ferreira, OE nº 86233"

import os
import sys

raiz_tab = os.path.abspath(os.path.join(
    os.path.dirname(__file__), "..", "..", ".."))

if raiz_tab not in sys.path:
    sys.path.insert(0, raiz_tab)

from Autodesk.Revit.DB import *
from System.Collections.Generic import List

import esgotos as esg
import pluviais as plu

# Pelo MCP: MANTER = "nada" ou "caixas", em vez da janela
MANTER = globals().get("MANTER")

doc = __revit__.ActiveUIDocument.Document


def principal():

    feitos = esg.criados(doc, esg.GUID_PLUVIAL)
    minhas = set([c.Id for c in plu.caixas(doc)])
    finais = set([c.Id for c in plu.caixas_finais(plu.caixas(doc))])
    caixas = [e.Id for e in feitos if e.Id in minhas and e.Id not in finais]
    tubos = [e.Id for e in feitos if e.Id not in minhas]

    if not feitos:
        print("Não há nada criado pelo botão 1 dos pluviais.")
        return

    manter = MANTER

    if manter is None:
        from pyrevit import forms
        opcoes = {"Apagar tudo": "nada", "Manter as caixas": "caixas"}
        escolha = forms.alert(
            "Apagar a rede pluvial criada pelo botão 1?",
            sub_msg="{} tubos e peças e {} caixas. As caleiras, as áreas e a "
                    "última caixa ficam.".format(len(tubos), len(caixas)),
            title=__title__, options=["Apagar tudo", "Manter as caixas"])
        manter = opcoes.get(escolha)

    if manter not in ("nada", "caixas"):
        print("Nada foi apagado.")
        return

    ids = tubos + (caixas if manter == "nada" else [])

    def apagar():
        lista = List[ElementId]()
        for i in ids:
            if doc.GetElement(i) is not None:
                lista.Add(i)
        if lista.Count:
            doc.Delete(lista)

    esg.executar(doc, "Apagar Rede Pluvial", apagar)
    print("Apagados {} tubos e peças e {} caixas.".format(
        len(tubos), len(caixas) if manter == "nada" else 0))
    resto = plu.tubos(doc)
    if resto:
        print("Ficam {} tubos {} feitos à mão.".format(len(resto),
                                                       plu.SISTEMA))


principal()
