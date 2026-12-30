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

import pluviais_calculo

pluviais_calculo.calcular(__revit__.ActiveUIDocument.Document)
