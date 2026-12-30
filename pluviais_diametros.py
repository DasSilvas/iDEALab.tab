# -*- coding: utf-8 -*-
""" Diâmetros da rede pluvial: propõe o DN de cada tubo pelo cálculo e pelos
mínimos e muda-os no Revit, com os acessórios e as caixas.
"""

from Autodesk.Revit.DB import *

import esgotos as esg
import esgotos_criar as criador
import pluviais as plu
import pluviais_calculo as calculo
import pluviais_criar
import rpae_esgotos
import rpae_pluviais as regras
import rpae_pluviais_tracado as tracado

PE = esg.PE


def dn_atual(t):
    return int(round(t.Diameter * 304.8))


def comprimento(t):
    return t.Location.Curve.Length * PE


def comercial(d, minimo):
    return max(rpae_esgotos.dn_comercial(d), minimo)


def sentido(t, antes):
    """(início, fim) do tubo, a partir do ponto anterior. XYZ em pés."""
    o = [c.Origin for c in esg.conectores(t)]
    return tuple(sorted(o, key=lambda p: p.DistanceTo(antes)))


def canto(a, b, c, d):
    """Onde se cruzam os eixos ab e cd; None se forem o mesmo."""
    u, v, w = (b - a).Normalize(), (d - c).Normalize(), a - c
    k = u.DotProduct(v)
    if abs(k) > 0.9995:
        return None
    x = 1 - k * k
    s = (k * v.DotProduct(w) - u.DotProduct(w)) / x
    t = (v.DotProduct(w) - k * u.DotProduct(w)) / x
    return (a + u * s + c + v * t) / 2


class Queda(object):

    """Um tubo de queda como está: da caleira ao fim, sem ramificações."""

    def __init__(self, m, nome, caleiras):
        self.nome = nome
        self.tubos, self.caleira = [], None
        seus = set([i for i in m.tq if m.tq[i] == nome])
        if len(caleiras) != 1:
            return
        e = caleiras[0]["e"]
        lista = m._para_jusante(e.Id)
        lista = [t for t in lista if t.Id in seus]
        if set([t.Id for t in lista]) != seus:
            return
        antes = esg.conector_esgoto(e).Origin
        self.pontos, troco = [antes], None
        for t in lista:
            a, b = sentido(t, antes)
            if troco is not None:
                p = canto(troco[0], troco[1], a, b)
                if p is not None:
                    self.pontos.append(p)
            troco, antes = (a, b), b
        self.pontos.append(antes)
        self.tubos, self.caleira = lista, e

    def partes(self, pe):
        """
        (pontos até à prumada, pontos do pé): o pé começa na última mudança
        de direção no fim de um troço a prumo. Em metros.
        """
        p = [(x.X * PE, x.Y * PE, x.Z * PE) for x in self.pontos]
        if not pe:
            return p, []
        for n in range(len(p) - 2, 0, -1):
            a, b = p[n - 1], p[n]
            if (abs(a[0] - b[0]) + abs(a[1] - b[1])
                    < 0.05 * abs(a[2] - b[2])):
                return p[:n], p[n:]
        return p, []


def propor(m, caleiras, cheia, avisos):
    """
    ({id do tubo: DN}, {id da caleira: DN}, {TQP.nn: (DN, DN do pé)}). O pé
    vem a None se não contar como coletor.
    """
    dn, boca, quedas = {}, {}, {}
    acima = dict([(t.Id, []) for t in m.tubos])
    for x in caleiras:
        boca[x["e"].Id] = x["dn"]
        if x["area"] is None or x["e"].Id not in m.jus:
            continue
        boca[x["e"].Id] = tracado.dn_queda(
            x["q"], x["limite"], max(x["dn"], regras.DN_MIN_TQ))
        for t in m._para_jusante(x["e"].Id):
            acima[t.Id].append(x)

    def pelo_caudal(t):
        return regras.d_cal(esg.caudal(t), esg.inclinacao(t)
                            if not esg.e_queda(t) and not esg.a_prumo(t)
                            else regras.INCLINACAO_MAX, cheia)

    # Ramais das caleiras: os individuais e os RNP
    for t in m.tubos:
        if t.Id in m.tq or t.Id in m.col:
            continue
        dn[t.Id] = max([boca[x["e"].Id] for x in acima[t.Id]]
                       or [dn_atual(t)])
        if t.Id in m.rni:
            dn[t.Id] = comercial(pelo_caudal(t),
                                 max(dn[t.Id], regras.DN_MIN_RNI))
    for nome in set(m.rni.values()):
        seus = [i for i in m.rni if m.rni[i] == nome]
        maior = max([dn[i] for i in seus])
        for i in seus:
            dn[i] = maior

    # Tubos de queda, com o mesmo DN em toda a altura, e os seus pés
    for nome in sorted(set(m.tq.values())):
        seus = [m.el[i] for i in m.tq if m.tq[i] == nome]
        dele = dict([(x["e"].Id, x) for t in seus for x in acima[t.Id]])
        if not dele:
            avisos.append("{}: sem caleiras, fica como está".format(nome))
            dn.update([(t.Id, dn_atual(t)) for t in seus])
            continue
        entra = [dn[t.Id] for t in m.tubos if t.Id in dn
                 and [j for j in m._para_jusante(t.Id)[:1]
                      if m.tq.get(j.Id) == nome]]
        q = max([esg.caudal(t) for t in seus])
        d = tracado.dn_queda(q, min([x["limite"] for x in dele.values()]),
                             max([boca[i] for i in dele] + entra))
        dn.update([(t.Id, d) for t in seus])
        if len(dele) == 1:
            boca[list(dele)[0]] = max(boca[list(dele)[0]], d)
        quedas[nome] = (d, None)
        x = calculo.pe_coletor(m, seus)
        if x is None:
            continue
        novo = max(tracado.dn_pe(q, d, x[1], cheia),
                   comercial(pelo_caudal(x[0]), d))
        quedas[nome] = (d, novo)
        # A jusante da última prumada é tudo pé. O troço a prumo por baixo
        # da redução já tem o DN do pé
        dn[x[0].Id] = novo
        dn.update([(t.Id, novo) for t in m._para_jusante(x[0].Id)
                   if t.Id in m.tq])

    # Coletores, de montante para jusante: nunca diminuem
    for c in m.ordem:
        seus = [m.el[i] for i in m.col if m.col[i] == c]
        if not seus:
            continue
        chega = [dn[i] for i in m.entra if m.entra[i] == c and i in dn]
        d = max([regras.DN_MIN_COLETOR] + chega
                + [comercial(pelo_caudal(t), 0) for t in seus])
        dn.update([(t.Id, d) for t in seus])

    for t in m.tubos:
        if (t.Id in dn and not esg.a_prumo(t) and not esg.e_queda(t)
                and (t.Id in m.col or t.Id in m.rni)
                and pelo_caudal(t) > plu.interior(dn[t.Id])):
            avisos.append("ATENÇÃO, {}: precisa de {:.0f} mm e o maior tubo é "
                          "DN{}. Dividir a rede".format(
                              m.col.get(t.Id) and m.marca[m.col[t.Id]]
                              or m.rni.get(t.Id), pelo_caudal(t), dn[t.Id]))
    return dn, boca, quedas


def acessorios(doc):
    r = []
    for f in esg.obter(doc, BuiltInCategory.OST_PipeFitting):
        if [t for t in esg.tubos_ligados(f) if esg.sistema(t) == plu.SISTEMA]:
            r.append(f)
    return r


def soltas(doc):
    return len([1 for e in plu.tubos(doc) + acessorios(doc)
                for c in esg.conectores(e) if not c.IsConnected])


def a_refazer(m, dn, quedas, caleiras):
    """
    {TQP.nn: Queda} dos que têm algum DN errado e se podem refazer; os
    ramificados mudam-se no sítio.
    """
    r = {}
    for nome in quedas:
        seus = [m.el[i] for i in m.tq if m.tq[i] == nome]
        d, pe = quedas[nome]
        certos = [t for t in seus if dn_atual(t) == dn[t.Id] or (
            pe and dn_atual(t) == pe and not esg.a_prumo(t)) or (
            pe and dn_atual(t) == pe and comprimento(t) < 0.60)]
        if pe and pe != d:
            # A diagonal do pé também tem de ter o DN dele
            certos = [t for t in certos if not (
                esg.e_queda(t) and dn_atual(t) != pe
                and [j for j in m._para_jusante(t.Id)
                     if j.Id in m.tq and dn[j.Id] == pe])]
        if len(certos) == len(seus):
            continue
        minhas = [x for x in caleiras if x["area"] is not None
                  and m.queda_da_caleira(x["e"]) == nome]
        x = Queda(m, nome, minhas)
        r[nome] = x if x.tubos else None
    return r


def _refazer(doc, m, x, d, pe, criados):
    """Apaga o tubo de queda e volta a criá-lo pelos mesmos pontos."""
    inicio, fim = x.partes(pe)
    ids = [t.Id for t in x.tubos]
    pecas = set()
    for t in x.tubos:
        for v in esg._vizinhos(t):
            if esg.e_categoria(v, BuiltInCategory.OST_PipeFitting):
                pecas.add(v.Id)
    era = [i for i in ids if i in criados]
    for i in list(pecas) + ids:
        if doc.GetElement(i) is not None:
            doc.Delete(i)
    doc.Regenerate()
    antes = pluviais_criar.tudo(doc)
    obra = pluviais_criar.Criador(doc)
    if not obra.tentar(x.nome, lambda: obra.queda(
            x.caleira, inicio, d, x.nome, None, fim, pe)):
        raise Exception(obra.falhas[0])
    if era:
        for i in pluviais_criar.tudo(doc) - antes:
            esg.marcar_criado(doc.GetElement(i), "", esg.GUID_PLUVIAL)


def mudar(doc, m, dn, boca, quedas, refazer, caleiras):
    """Só dentro de uma transação. Devolve {id do tubo: DN} dos que ficam."""
    criados = set([getattr(x, "Id", x) for x in esg.criados(
        doc, guid=esg.GUID_PLUVIAL)])
    feitos = [n for n in refazer if refazer[n] is not None]
    final = dict([(i, dn[i]) for i in dn if m.tq.get(i) not in feitos])

    for x in caleiras:
        p = plu.parametro(x["e"], "Diâmetro")
        novo = boca[x["e"].Id]
        if abs(p.AsDouble() * 304.8 - novo) > 0.5:
            p.Set(novo / 304.8)
    doc.Regenerate()
    for nome in feitos:
        d, pe = quedas[nome]
        _refazer(doc, m, refazer[nome], d, pe, criados)
    for i in final:
        t = doc.GetElement(i)
        if dn_atual(t) != final[i] and not (
                m.tq.get(i) and m.tq[i] not in refazer):
            t.LookupParameter("Diameter").Set(final[i] / 304.8)
    doc.Regenerate()

    # As peças genéricas não acompanham o tubo sozinhas
    for f in acessorios(doc):
        raio = f.LookupParameter("Nominal Radius")
        seus = [final[t.Id] for t in esg.tubos_ligados(f) if t.Id in final]
        if raio is None or raio.IsReadOnly or not seus:
            continue
        novo = max(seus) / 304.8 / 2
        if abs(novo - raio.AsDouble()) > 0.00001:
            raio.Set(novo)
    doc.Regenerate()

    for c in m.ordem:
        seus = [i for i in m.col if m.col[i] == c]
        e = m.caixas[c]
        saidas = [t for t in plu.ligacoes_caixa(doc, e)[0] if t.Id in seus]
        p = e.LookupParameter("Diâmetro")
        if saidas and abs(p.AsDouble() * 304.8 - final[saidas[0].Id]) > 0.5:
            criador.mudar_saida(doc, p, final[saidas[0].Id] / 304.8, e,
                                saidas[0])
    doc.Regenerate()
    return dict([(i, final[i]) for i in final
                 if not (m.tq.get(i) and m.tq[i] not in refazer)])
