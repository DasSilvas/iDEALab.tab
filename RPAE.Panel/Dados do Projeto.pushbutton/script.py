# -*- coding: utf-8 -*-

__title__ = "Dados do\nProjeto"
__doc__ = "Preenche os dados do projeto numa janela. Ficam em Project Information, onde também se podem mudar à mão"
__author__ = "Joao Ferreira, OE nº 86233"

import os
import sys

raiz_tab = os.path.abspath(os.path.join(
    os.path.dirname(__file__), "..", ".."))

if raiz_tab not in sys.path:
    sys.path.insert(0, raiz_tab)

from System.Windows.Interop import WindowInteropHelper

import dados_projeto
import esgotos as esg

doc = __revit__.ActiveUIDocument.Document


def principal():

    j = dados_projeto.Janela(doc, "Dados do Projeto")
    WindowInteropHelper(j.window).Owner = __revit__.MainWindowHandle
    j.window.ShowDialog()

    if not j.aceite:
        return

    mudou = j.mudancas()

    def gravar():
        for nome, p, texto in mudou:
            dados_projeto.escrever(p, texto)

    if mudou:
        esg.executar(doc, "Dados do Projeto", gravar)


principal()
