# -*- coding: utf-8 -*-

__title__ = "4-Apagar Rede"
__doc__ = "Apaga o que o botão 1 criou, para voltar a traçar. Pode manter as caixas e os tubos de queda"
__author__ = "Joao Ferreira, OE nº 86233"

# ============================================================
# Só apaga o que o botão 1 criou (leva uma marca invisível) e as linhas
# ESG_Tracado. Ficam sempre a caixa de ramal, a caixa pública, os aparelhos
# e o que foi colocado à mão.
#
# Um tubo de queda mantido fica só com a prumada, inteira e com a marca.
# As guias dos RNI (o que foi desenhado à mão e o botão 1 trocou pelo RNI
# certo) podem voltar, para as mover e traçar outra vez.
# ============================================================

import os
import sys

raiz_tab = os.path.abspath(os.path.join(
    os.path.dirname(__file__), "..", "..", ".."))

if raiz_tab not in sys.path:
    sys.path.insert(0, raiz_tab)

from Autodesk.Revit.DB import *
from Autodesk.Revit.DB.Plumbing import Pipe

import esgotos as esg
import esgotos_criar as criador
import esgotos_guias as guias

ESTILO = "ESG_Tracado"
PE = esg.PE

# Pelo MCP: MANTER = "nada", "caixas", "quedas" ou "ambos", em vez da janela
MANTER = globals().get("MANTER")
# GUIAS = False para não repor as guias dos RNI
GUIAS = globals().get("GUIAS")

doc = __revit__.ActiveUIDocument.Document


def ler():

    marcados = esg.criados(doc)
    ids = set([e.Id for e in marcados])
    caixas = [c for c in esg.obter_caixas(doc) if c.Id in ids]
    protegidas = [c.Id for c in esg.caixas_finais(esg.obter_caixas(doc))
                  + esg.caixas_publicas(esg.obter_caixas(doc))]
    caixas = [c for c in caixas if c.Id not in protegidas]
    fora = set([c.Id for c in caixas] + protegidas)
    linhas = [c for c in FilteredElementCollector(doc).OfClass(CurveElement)
              if isinstance(c, ModelCurve) and c.LineStyle.Name == ESTILO]

    return {"caixas": caixas, "linhas": linhas,
            "tubos": [e for e in marcados if isinstance(e, Pipe)],
            "pecas": [e for e in marcados if not isinstance(e, Pipe)
                      and e.Id not in fora]}


def prumadas(tubos_marcados):

    """
    As prumadas de tubo de queda: dict(p, z0, z1, dn, marca, tubos, minha).
    minha: foi toda criada pelo script.
    """

    ids = set([t.Id for t in tubos_marcados])
    r = []

    for t in esg.tubos_esgoto(doc):
        if esg.tipo_tubo(t) != "TQ" or not esg.a_prumo(t):
            continue
        o = [c.Origin for c in esg.conectores(t)]
        z = [v.Z for v in o]
        x = None
        for q in r:
            if abs(q["p"].X - o[0].X) + abs(q["p"].Y - o[0].Y) < 0.1 / PE:
                x = q
        if x is None:
            x = {"p": o[0], "z0": min(z), "z1": max(z), "dn": t.Diameter,
                 "marca": "", "tubos": [], "minha": True}
            r.append(x)
        x["z0"], x["z1"] = min(z + [x["z0"]]), max(z + [x["z1"]])
        x["dn"] = max(x["dn"], t.Diameter)
        x["marca"] = x["marca"] or esg.nome_queda([t])
        x["tubos"].append(t.Id)
        x["minha"] = x["minha"] and t.Id in ids

    return r


def religar(tubo):

    """Num tubo de queda com desvio, volta a ligar às curvas que ficaram."""

    doc.Regenerate()

    for c in esg.conectores(tubo):
        for f in esg.obter(doc, BuiltInCategory.OST_PipeFitting):
            for k in esg.conectores(f):
                if (not c.IsConnected and not k.IsConnected
                        and k.Origin.DistanceTo(c.Origin) * PE < 0.002):
                    c.ConnectTo(k)


def apagar(d, manter, repor):

    rede = criador.Rede(doc)
    ficam = [q for q in prumadas(d["tubos"])
             if manter in ("quedas", "ambos") or not q["minha"]]
    # As que ficam foram cortadas nas entradas: refazer inteiras
    cortadas = [q for q in ficam
                if q["minha"] or set(q["tubos"]) & set(
                    [t.Id for t in d["tubos"]])]
    ids = [e.Id for e in d["tubos"] + d["pecas"] + d["linhas"]]

    if manter not in ("caixas", "ambos"):
        ids += [c.Id for c in d["caixas"]]
    for q in cortadas:
        ids += q["tubos"]

    for i in set(ids):
        # Ao apagar um, o Revit pode já ter apagado o vizinho
        if doc.GetElement(i) is not None:
            doc.Delete(i)

    doc.Regenerate()

    for q in cortadas:
        p = [(q["p"].X * PE, q["p"].Y * PE, z * PE)
             for z in (q["z1"], q["z0"])]
        t = rede.tubo(p[0], p[1], int(round(q["dn"] * 304.8)))
        criador.por(t, "Troço", q["marca"])
        criador.por(t, "Tubo de Queda", 1)
        if q["minha"]:
            esg.marcar_criado(t)
        religar(t)

    for g in repor:
        guias.repor(doc, g)

    return len(ficam)


def principal():

    d = ler()
    total = sum([len(d[k]) for k in d])
    resumo = ("{} tubos, {} acessórios, {} caixas e {} linhas criados pelo "
              "botão 1.".format(len(d["tubos"]), len(d["pecas"]),
                                len(d["caixas"]), len(d["linhas"])))
    print(resumo)

    if not total:
        texto = ("Não há nada criado pelo botão 1. Uma rede feita antes "
                 "desta versão tem de ser apagada à mão.")
        print(texto)
        if MANTER is None:
            from pyrevit import forms
            forms.alert(texto, title=__title__)
        return

    manter = MANTER

    if manter is None:
        from pyrevit import forms
        opcoes = [("Apagar tudo", "nada"),
                  ("Manter as caixas", "caixas"),
                  ("Manter os tubos de queda", "quedas"),
                  ("Manter as caixas e os tubos de queda", "ambos")]
        escolha = forms.alert(
            resumo + "\n\nO que queres apagar?",
            sub_msg="Ficam sempre a caixa de ramal, a caixa pública, os "
            "aparelhos e o que foi colocado à mão. O que ajustaste à mão "
            "numa peça criada pelo botão 1 perde-se.",
            title=__title__, options=[o[0] for o in opcoes] + ["Cancelar"])
        manter = dict(opcoes).get(escolha)

    if manter not in ("nada", "caixas", "quedas", "ambos"):
        print("Cancelado: o modelo não foi alterado.")
        return

    repor = guias.guardadas(d["tubos"])

    if repor and GUIAS is None and MANTER is None:
        from pyrevit import forms
        sim = "Voltar a pôr as guias"
        escolha = forms.alert(
            "Há {} RNI feitos a partir de uma guia tua.".format(len(repor)),
            sub_msg="As guias voltam ao sítio onde as desenhaste, para as "
            "mudares e correres o botão 1 outra vez.",
            title=__title__, options=[sim, "Apagar também", "Cancelar"])
        if escolha not in (sim, "Apagar também"):
            print("Cancelado: o modelo não foi alterado.")
            return
        repor = repor if escolha == sim else []
    elif GUIAS is False:
        repor = []

    n = esg.executar(doc, "Apagar Rede de Esgotos",
                     lambda: apagar(d, manter, repor))

    print("Apagado. Ficaram {} caixas criadas pelo botão 1 e {} tubos de "
          "queda.".format(len(d["caixas"]) if manter in ("caixas", "ambos")
                          else 0, n))
    if repor:
        print("Guias de RNI repostas: {}.".format(len(repor)))
    print("Mover o que for preciso e correr o botão 1.")


principal()
