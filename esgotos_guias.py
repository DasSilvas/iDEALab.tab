# -*- coding: utf-8 -*-
""" Guias de RNI no Revit: tubos com RNI ligado e sem aparelhos, que dizem
por onde o ramal tem de passar. O botão 1 troca-os pelo RNI certo; o 4 volta
a pô-los.
"""

import json

from Autodesk.Revit.DB import *
from Autodesk.Revit.DB.Plumbing import Pipe

import esgotos as esg
import esgotos_criar as criador
import rpae_esgotos as regras
import rpae_guias as contas

PE = esg.PE
PARAM_NEGRAS = "Aguas Negras"     # Sim/Não nos tubos: RNI de sanitas


def _planta(v):
    return (v.X * PE, v.Y * PE)


def _da_queda(e):
    """
    Tubo de queda, mesmo que ainda não esteja marcado. Só com mais de 2 m:
    as descidas dos aparelhos também são a prumo.
    """
    return isinstance(e, Pipe) and (esg.tipo_tubo(e) == "TQ" or (
        esg.tipo_tubo(e) == "" and esg.a_prumo(e)
        and e.Location.Curve.Length * PE > 2.0))


def _vizinhos(e):
    return [o.Owner for c in esg.conectores(e) for o in c.AllRefs
            if o.Owner.Id != e.Id
            and o.ConnectorType != ConnectorType.Logical]


def _conjunto(tubo):
    """
    Tudo o que está ligado a um tubo RNI, sem passar pelos tubos de queda.
    """
    x = {"tubos": [], "pecas": [], "entradas": [], "aparelhos": 0,
         "alheios": []}
    vistos, fila = set([tubo.Id]), [tubo]
    while fila:
        e = fila.pop()
        if isinstance(e, Pipe):
            x["tubos"].append(e)
        else:
            if [o for o in _vizinhos(e) if _da_queda(o)]:
                x["entradas"].append(e)     # o tê no tubo de queda
                continue
            x["pecas"].append(e)
        for o in _vizinhos(e):
            if o.Id in vistos or _da_queda(o):
                continue
            vistos.add(o.Id)
            if esg.e_categoria(o, BuiltInCategory.OST_PlumbingFixtures):
                x["aparelhos"] += 1
            elif isinstance(o, Pipe) and esg.tipo_tubo(o) != "RNI":
                x["alheios"].append(o)
                fila.append(o)
            elif isinstance(o, Pipe) or esg.e_categoria(
                    o, BuiltInCategory.OST_PipeFitting):
                fila.append(o)
    return x, vistos


def _soltas(x):
    """Pontas livres dos tubos, para juntar troços que não se ligaram."""
    return [c.Origin for t in x["tubos"] for c in esg.conectores(t)
            if not c.IsConnected]


def ler(doc):

    """
    (guias, avisos). Cada guia: dict(id, tubos, pecas, entradas, z, dn,
    negras, trocos, linha, erro). trocos e linha em planta; erro é o motivo
    se não servir; negras é None se não houver o parâmetro.
    """

    conjuntos, avisos, vistos = [], [], set()

    for t in esg.tubos_esgoto(doc):
        if t.Id in vistos or esg.tipo_tubo(t) != "RNI":
            continue
        x, seus = _conjunto(t)
        vistos |= seus
        if x["aparelhos"]:
            continue                    # já é rede feita
        if x["alheios"]:
            avisos.append("o RNI do tubo {} não tem aparelhos mas está ligado "
                          "a tubos sem RNI ({}): não é uma guia, não lhe "
                          "mexo".format(t.Id, x["alheios"][0].Id))
            continue
        conjuntos.append(x)

    for t in esg.obter(doc, BuiltInCategory.OST_PipeCurves):
        if esg.tipo_tubo(t) == "RNI" and esg.sistema(t) != esg.SISTEMA:
            avisos.append("o tubo {} tem RNI ligado mas não é do sistema {}: "
                          "ignorado".format(t.Id, esg.SISTEMA))

    # Troços desenhados à parte, com as pontas no mesmo sítio
    n = 0
    while n < len(conjuntos):
        a = conjuntos[n]
        for b in conjuntos[n + 1:]:
            if [1 for p in _soltas(a) for q in _soltas(b)
                    if regras.distancia(_planta(p), _planta(q)) < 0.12
                    and abs(p.Z - q.Z) * PE < 0.5]:
                for k in ("tubos", "pecas", "entradas"):
                    a[k] += b[k]
                conjuntos = [c for c in conjuntos if c is not b]
                n = -1
                break
        n += 1

    guias = []

    for x in conjuntos:
        tubos = sorted(x["tubos"], key=lambda t: t.Id.Value)
        g = {"id": tubos[0].Id, "tubos": tubos, "pecas": x["pecas"],
             "entradas": x["entradas"], "linha": None, "erro": None,
             "dn": int(round(max([t.Diameter for t in tubos]) * 304.8)),
             "negras": bool([t for t in tubos
                             if esg.marcado(t, PARAM_NEGRAS)])}
        cotas, trocos = [], []
        for t in tubos:
            p, q = [c.Origin for c in esg.conectores(t)][:2]
            if not esg.vertical(t):
                trocos.append((_planta(p), _planta(q)))
                cotas += [p.Z * PE, q.Z * PE]
        g["trocos"] = trocos
        g["z"] = sum(cotas) / len(cotas) if cotas else 0.0
        if tubos[0].LookupParameter(PARAM_NEGRAS) is None:
            g["erro"] = "falta o parâmetro {} nos tubos".format(PARAM_NEGRAS)
            g["negras"] = None
        else:
            try:
                g["linha"] = contas.juntar(trocos)
                contas.conferir(g["linha"])
            except contas.GuiaInvalida as e:
                g["erro"] = str(e)
        guias.append(g)

    return guias, avisos


def soltar(doc, guia):

    """
    Tira o tê com que a guia ficou presa ao tubo de queda e volta a unir a
    prumada.
    """

    for te in guia["entradas"]:
        lados = [o.Owner for c in esg.conectores(te) for o in c.AllRefs
                 if _da_queda(o.Owner)]
        onde = te.Location.Point
        doc.Delete(te.Id)
        doc.Regenerate()
        if len(lados) != 2:
            continue
        a, b = [min(esg.conectores(t), key=lambda c: c.Origin.DistanceTo(
            onde)) for t in lados]
        a.Origin = b.Origin
        doc.Regenerate()
        criador.boca(lados[0], b.Origin).ConnectTo(
            criador.boca(lados[1], b.Origin))
        doc.Regenerate()


def apagar(doc, guia):

    for e in guia["pecas"] + guia["tubos"]:
        if e.IsValidObject and doc.GetElement(e.Id) is not None:
            doc.Delete(e.Id)
    doc.Regenerate()


def em_texto(guia):

    """O que se guarda no RNI criado, para o botão 4 repor a guia."""

    return json.dumps({
        "pontos": [[round(v, 4) for v in p] for p in guia["linha"]],
        "z": round(guia["z"], 4), "dn": guia["dn"],
        "negras": guia["negras"]}, sort_keys=True)


def guardadas(elementos):

    """As guias que deram origem a estes elementos, sem repetir."""

    textos = []
    for e in elementos:
        t = esg.origem(e)
        if "|" in t and t.split("|", 1)[1] not in textos:
            textos.append(t.split("|", 1)[1])
    return [json.loads(t) for t in sorted(textos)]


def repor(doc, g):

    """Volta a desenhar uma guia. Fica como se fosse feita à mão."""

    pontos = [(p[0], p[1], g["z"]) for p in g["pontos"]]
    st = SubTransaction(doc)
    st.Start()
    try:
        rede = criador.Rede(doc)
        tubos = rede.cadeia(pontos, g["dn"])
        rede.conferir()
        st.Commit()
    except Exception:
        # Sem espaço para as curvas: só os tubos, com as pontas a tocar
        st.RollBack()
        rede = criador.Rede(doc)
        tubos = [rede.tubo(a, b, g["dn"])
                 for a, b in zip(pontos[:-1], pontos[1:])]
    for t in tubos:
        criador.por(t, "RNI", 1)
        criador.por(t, PARAM_NEGRAS, 1 if g["negras"] else 0)
