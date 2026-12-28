# -*- coding: utf-8 -*-

__title__ = "5-Relatório Esgotos"
__doc__ = "Exporta para Excel os RNI, os tubos de queda e os coletores, com o que chega a cada um. Correr depois do botão 2. Não altera o modelo"
__author__ = "Joao Ferreira, OE nº 86233"

# ============================================================
# Só lê os parâmetros que o botão 2 preencheu: não volta a calcular.
# Grava na pasta de esgotos do projeto; se não existir, pergunta onde.
# ============================================================

import os
import sys

raiz_tab = os.path.abspath(os.path.join(
    os.path.dirname(__file__), "..", "..", ".."))

if raiz_tab not in sys.path:
    sys.path.insert(0, raiz_tab)

import esgotos as esg
import esgotos_arq as arq
import esgotos_relatorio
import rpae_relatorio

FICHEIRO = "Calculo_Esgotos.xlsx"

# Pelo MCP: caminho completo do ficheiro, para não abrir janelas
SAIDA = globals().get("SAIDA")

doc = __revit__.ActiveUIDocument.Document


def onde_gravar():

    pasta = os.path.join(
        os.path.dirname(os.path.dirname(doc.PathName)),
        "03-DISCIPLINE_FOLDERS", "PH-Aguas e Esgotos",
        "DR - Esgoto Doméstico")

    if doc.PathName and os.path.isdir(pasta):
        return os.path.join(pasta, FICHEIRO)

    from pyrevit import forms
    return forms.save_file(file_ext="xlsx", default_name=FICHEIRO)


def principal():

    arq.ler_nomes(doc, esg.obter_aparelhos(doc))
    dados, avisos = esgotos_relatorio.ler(doc)
    caminho = SAIDA or onde_gravar()

    if not caminho:
        print("Cancelado: nada foi gravado.")
        return

    try:
        rpae_relatorio.escrever(caminho, dados)
    except Exception as erro:
        raise Exception("Não foi possível gravar {}. Fechar o ficheiro no "
                        "Excel e confirmar a pasta. ({})".format(
                            caminho, erro))

    print("Gravado: {}".format(caminho))
    print("RNI {}, tubos de queda {}, coletores {}".format(
        len(dados["RNI"]), len(dados["TQ"]), len(dados["COL"])))
    maus = ["{}: {}".format(e["nome"], ", ".join(sorted(
        rpae_relatorio.falhas(t, e).values())))
        for t in ("RNI", "TQ", "COL") for e in dados[t]
        if rpae_relatorio.falhas(t, e)]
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
