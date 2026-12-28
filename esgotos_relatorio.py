# -*- coding: utf-8 -*-
""" Lê do modelo o que o botão 2 calculou e o que chega a cada RNI, tubo de
queda e coletor. Não altera nada nem volta a calcular.
"""

from Autodesk.Revit.DB import *
from Autodesk.Revit.DB.Plumbing import Pipe

import esgotos as esg
import esgotos_marcas
import rpae_esgotos as regras


def _valor(tubo, nome):
    p = tubo.LookupParameter(nome)
    return p.AsDouble() if p is not None else None


def _grupos(m):
    """{id do tubo: (tipo, marca)}, pelas ligações."""
    r = dict([(i, ("COL", m.marca[m.col[i]])) for i in m.col])
    r.update([(i, ("TQ", m.tq[i])) for i in m.tq])
    r.update([(i, ("RNI", m.rni[i])) for i in m.rni])
    return r


def _a_seguir(m, grupos, i, meu=None):
    """Onde entra um aparelho ou um elemento: (tipo, marca), ou None."""
    ultimo = i
    while i is not None:
        g = grupos.get(i)
        if g is not None and g != meu:
            return g
        ultimo, i = i, m.jus[i]
    caixa = m.entra[m.raiz[ultimo]]
    if caixa in m.marca and caixa in m.col.values():
        return ("COL", m.marca[caixa])
    return None


def _caudal_aparelho(m, a):
    """O caudal que o aparelho descarrega no primeiro tubo do seu ramal."""
    i = m.jus[a.Id]
    while i is not None:
        if isinstance(m.el[i], Pipe):
            return esg.caudal(m.el[i])
        i = m.jus[i]
    return 0.0


def _mais_carregado(tipo, tubos):
    """
    O tubo que representa o elemento: o de maior caudal. As descidas a 45°
    só contam se não houver mais nenhum.
    """
    if tipo == "TQ":
        bons = [t for t in tubos if esg.a_prumo(t)]
    else:
        bons = [t for t in tubos if not esg.e_queda(t)]
    return max(bons or tubos, key=lambda t: (
        round(esg.caudal(t), 3), t.get_Parameter(
            BuiltInParameter.CURVE_ELEM_LENGTH).AsDouble()))


def ler(doc):

    """(dados para rpae_relatorio.escrever, avisos)."""

    tubos, caixas = esg.tubos_esgoto(doc), esg.obter_caixas(doc)
    esg.validar_parametros(tubos, caixas)
    m = esgotos_marcas.Marcas(doc, tubos, caixas)
    m.ler()
    grupos = _grupos(m)

    if not grupos:
        raise Exception("Não há RNI, tubos de queda nem coletores.")

    trocadas = [i for i in grupos if (esg.tipo_tubo(m.el[i]), esg.troco(
        m.el[i])) != grupos[i]]
    if trocadas:
        raise Exception(
            "A rede mudou desde o último cálculo: {} tubos com a marca por "
            "acertar. Correr primeiro o botão 2.".format(len(trocadas)))

    seus = {}
    for i in grupos:
        seus.setdefault(grupos[i], []).append(m.el[i])

    escolhido = dict([(g, _mais_carregado(g[0], seus[g])) for g in seus])
    por_calcular = sorted([g[1] for g in escolhido
                           if not _valor(escolhido[g], "Qcal")])
    if por_calcular:
        raise Exception("Falta o cálculo de {}. Correr primeiro o botão "
                        "2.".format(", ".join(por_calcular)))

    avisos = list(m.avisos)
    chega = dict([(g, []) for g in seus])

    # Cada elemento e cada aparelho aparecem uma só vez: onde entram primeiro
    for g in sorted(seus):
        t = max(seus[g], key=lambda t: m.conta[t.Id])
        x = _a_seguir(m, grupos, t.Id, g)
        if x is not None:
            chega[x].append({"ordem": (0, g[0] != "COL", g[1], ""),
                             "nome": g[1], "sala": "-",
                             "q": round(esg.caudal(escolhido[g]), 1)})

    for i in m.jus:
        a = m.el[i]
        if not esg.e_categoria(a, BuiltInCategory.OST_PlumbingFixtures):
            continue
        x = _a_seguir(m, grupos, i)
        nome, sala = Element.Name.GetValue(a), esg.nome_sala(a) or "-"
        if x is None:
            avisos.append("{} (id {}) não chega a nenhum elemento "
                          "calculado".format(nome, a.Id))
            continue
        chega[x].append({"ordem": (1, False, sala, nome), "nome": nome,
                         "sala": sala, "q": round(_caudal_aparelho(m, a), 1)})

    soltos = [a for a in esg.obter_aparelhos(doc)
              if a.Id not in m.jus]
    if soltos:
        avisos.append("{} aparelhos por ligar não entram no relatório: ids "
                      "{}".format(len(soltos), ", ".join(
                          [str(a.Id) for a in soltos])))

    dados = {"RNI": [], "TQ": [], "COL": []}
    sem_taxa = False

    for g in sorted(seus):
        t = escolhido[g]
        dn = int(round(t.Diameter * 304.8))
        x = {"nome": g[1], "dn": dn, "qa": round(esg.caudal(t), 1),
             "qcal": _valor(t, "Qcal"), "dcal": _valor(t, "Dcal"),
             "dint": t.get_Parameter(
                 BuiltInParameter.RBS_PIPE_INNER_DIAM_PARAM).AsDouble()
             * 304.8,
             "afluentes": sorted(chega[g], key=lambda a: a["ordem"])}
        if g[0] == "TQ":
            taxa = _valor(t, "Taxa Ocupacao")
            sem_taxa = sem_taxa or not taxa
            x["taxa"] = taxa * 100 if taxa else "-"
            x["taxa_max"] = regras.taxa_maxima(dn) * 100
        else:
            x.update({"i": esg.inclinacao(t) * 100, "hd": _valor(t, "h/d"),
                      "v": _valor(t, "Velocidade"),
                      "tau": _valor(t, "Tensao Arrastamento")})
        soma = sum([a["q"] for a in x["afluentes"]])
        if abs(soma - x["qa"]) > 0.5:
            avisos.append("{}: os afluentes somam {:.0f} l/min e o "
                          "Qacumulado é {:.0f}. Correr o botão 2 outra "
                          "vez".format(g[1], soma, x["qa"]))
        dados[g[0]].append(x)

    if sem_taxa:
        avisos.append("tubos de queda sem Taxa Ocupacao: criar o parâmetro "
                      "(Número) nos tubos e correr o botão 2")

    return dados, avisos
