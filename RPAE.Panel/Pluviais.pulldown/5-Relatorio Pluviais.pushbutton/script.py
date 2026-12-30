# -*- coding: utf-8 -*-

__title__ = "5-Relatório Pluviais"
__doc__ = "Exporta para Excel os dados da chuva, as caleiras, os tubos de queda e os coletores. Correr depois do botão 2. Não altera o modelo"
__author__ = "Joao Ferreira, OE nº 86233"

# ============================================================
# Só lê os parâmetros que o botão 2 preencheu: não volta a calcular.
# Grava na pasta dos pluviais do projeto; se não existir, pergunta onde.
# ============================================================

import os
import sys

raiz_tab = os.path.abspath(os.path.join(
    os.path.dirname(__file__), "..", "..", ".."))

if raiz_tab not in sys.path:
    sys.path.insert(0, raiz_tab)

import pluviais as plu
import pluviais_relatorio
import rpae_pluviais_relatorio as excel

FICHEIRO = "Calculo_Pluviais.xlsx"

# Pelo MCP: caminho completo do ficheiro, para não abrir janelas
SAIDA = globals().get("SAIDA")

doc = __revit__.ActiveUIDocument.Document


def onde_gravar():

    # A pasta dos pluviais: SR - Esgoto Pluvial, ou outra com esse nome
    mae = os.path.join(os.path.dirname(os.path.dirname(doc.PathName)),
                       "03-DISCIPLINE_FOLDERS", "PH-Aguas e Esgotos")

    if doc.PathName and os.path.isdir(mae):
        for nome in sorted(os.listdir(mae)):
            if ("pluvia" in plu._simples(nome)
                    and os.path.isdir(os.path.join(mae, nome))):
                return os.path.join(mae, nome, FICHEIRO)

    from pyrevit import forms
    return forms.save_file(file_ext="xlsx", default_name=FICHEIRO)


def principal():

    dados, avisos = pluviais_relatorio.ler(doc)
    caminho = SAIDA or onde_gravar()

    if not caminho:
        print("Cancelado: nada foi gravado.")
        return

    try:
        excel.escrever(caminho, dados)
    except Exception as erro:
        raise Exception("Não foi possível gravar {}. Fechar o ficheiro no "
                        "Excel e confirmar a pasta. ({})".format(
                            caminho, erro))

    print("Gravado: {}".format(caminho))
    print("Caleiras {}, RNP {}, tubos de queda {}, coletores {}".format(
        *[len(dados[t]) for t in ("CAL", "RNP", "TQ", "COL")]))
    maus = ["{}: {}".format(e["nome"], ", ".join(sorted(
        excel.falhas(t, e).values())))
        for t in ("CAL", "RNP", "TQ", "COL") for e in dados[t]
        if excel.falhas(t, e)]
    for m in maus:
        print("NÃO CUMPRE: " + m)
    if not maus:
        print("Tudo dentro dos limites.")
    for a in avisos:
        print("AVISO: " + a)

    if SAIDA is None:
        from pyrevit import forms
        forms.alert("Relatório gravado.", sub_msg="\n\n".join(
            [caminho] + ["NÃO CUMPRE: " + m for m in maus[:4]]
            + ["AVISO: " + a for a in avisos[:4]]),
            title=__title__, warn_icon=bool(avisos or maus))


try:
    principal()
except Exception as erro:
    if SAIDA is None:
        from pyrevit import forms
        forms.alert("O relatório não foi feito.", sub_msg=str(erro),
                    title=__title__)
    raise
