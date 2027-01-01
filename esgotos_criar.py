# -*- coding: utf-8 -*-
""" Criação de tubos de esgoto no Revit: cadeias de tubos com curvas e
entroncamentos. Pontos em metros, (x, y, z). Só dentro de uma transação.
"""

import math

from Autodesk.Revit.DB import *
from Autodesk.Revit.DB.Plumbing import (Pipe, PipeType, PipingSystemType,
                                        PlumbingUtils)

import esgotos as esg
import rpae_esgotos as regras

PE = esg.PE
TIPO_TUBO = "PVC"
# Primeira curva à saída de um aparelho na parede: a da Plimat tem uma boca
# que fica de fora. Sem esta família no modelo, usa-se a da Plimat.
CURVA_SAIDA = "M_Elbow - Generic"


def por_nome(doc, classe, nome):
    for e in FilteredElementCollector(doc).OfClass(classe):
        if Element.Name.GetValue(e) == nome:
            return e
    raise Exception("Falta no projeto: {}.".format(nome))


def por(e, nome, valor):
    p = e.LookupParameter(nome)
    if p is None or p.IsReadOnly:
        raise Exception("Parâmetro em falta ou bloqueado: {} (id {}).".format(
            nome, e.Id))
    p.Set(valor)


def por_marca(e, valor):
    e.get_Parameter(BuiltInParameter.ALL_MODEL_MARK).Set(valor)


def xyz(p):
    return XYZ(p[0] / PE, p[1] / PE, p[2] / PE)


def ponto(v):
    return (v.X * PE, v.Y * PE, v.Z * PE)


def nivel(doc, z):
    """O nível mais próximo da cota, em metros."""
    return min(list(FilteredElementCollector(doc).OfClass(Level)),
               key=lambda n: abs(n.Elevation * PE - z))


def boca(e, ponto):
    """Conector livre do elemento mais próximo do ponto (XYZ)."""
    livres = [c for c in esg.conectores(e) if not c.IsConnected]
    if not livres:
        raise Exception("tubo {} sem ponta livre".format(e.Id))
    return min(livres, key=lambda c: c.Origin.DistanceTo(ponto))


class Rede(object):

    def __init__(self, doc, sistema=esg.SISTEMA):
        self.doc = doc
        self.tipo = por_nome(doc, PipeType, TIPO_TUBO)
        self.sistema = por_nome(doc, PipingSystemType, sistema)
        self.feitos = []        # (tubo, sentido) para conferir
        self.desvios = []       # acertos de posição dos tês (m)
        self.saidas = []        # conectores dos aparelhos na parede (m)
        self.curva_saida = self._curva_saida()

    def _curva_saida(self):
        for s in FilteredElementCollector(self.doc).OfClass(
                FamilySymbol).OfCategory(BuiltInCategory.OST_PipeFitting):
            if s.Family.Name == CURVA_SAIDA:
                return s
        return None

    def tubo(self, a, b, dn):
        t = Pipe.Create(self.doc, self.sistema.Id, self.tipo.Id,
                        nivel(self.doc, b[2]).Id, xyz(a), xyz(b))
        t.LookupParameter("Diameter").Set(dn / 304.8)
        self.feitos.append((t, (xyz(b) - xyz(a)).Normalize()))
        return t

    def conferir(self):
        """Curvas que não cabem viram o tubo ao contrário: não aceitar."""
        for t, v in self.feitos:
            c = t.Location.Curve
            d = c.GetEndPoint(1) - c.GetEndPoint(0)
            if d.GetLength() * PE < 0.005 or d.DotProduct(v) <= 0:
                raise Exception(
                    "não há espaço para as curvas num troço curto de "
                    "DN{:.0f}".format(t.Diameter * 304.8))

    def cadeia(self, pontos, dn, dns=None):
        """
        Tubos seguidos pelos pontos, com uma curva em cada mudança de
        direção. dns: DN de cada troço, se não for igual em todos; onde
        mudar em linha reta, leva uma redução.
        """
        limpos, tam = [pontos[0]], []
        curto = xyz(pontos[1]).DistanceTo(xyz(pontos[0])) * PE < 0.13
        for n, p in enumerate(pontos[1:]):
            if xyz(p).DistanceTo(xyz(limpos[-1])) * PE > 0.02:
                limpos.append(p)
                tam.append(dns[n] if dns else dn)

        def alinhado(n):
            u = (xyz(limpos[n]) - xyz(limpos[n - 1])).Normalize()
            v = (xyz(limpos[n + 1]) - xyz(limpos[n])).Normalize()
            return u.DotProduct(v) > 0.9995

        # Pontos alinhados com o mesmo DN não precisam de nada
        n = 1
        while n < len(limpos) - 1:
            if alinhado(n) and tam[n - 1] == tam[n]:
                limpos.pop(n)
                tam.pop(n)
            else:
                n += 1
        tubos = [self.tubo(limpos[n], limpos[n + 1], tam[n])
                 for n in range(len(limpos) - 1)]
        self.doc.Regenerate()
        for n in range(len(tubos) - 1):
            p = xyz(limpos[n + 1])
            a, b = boca(tubos[n], p), boca(tubos[n + 1], p)
            if alinhado(n + 1):
                self.doc.Create.NewTransitionFitting(a, b)
            else:
                f = self.doc.Create.NewElbowFitting(a, b)
                if n == 0 and curto:
                    self._a_saida(f, tubos[0], limpos[0], p)
        self.doc.Regenerate()
        return tubos

    def _a_saida(self, curva, toco, inicio, p):
        """
        Encostada a um aparelho na parede, a curva é a genérica, que não
        tem boca. Nos outros casos, a da Plimat virada para o lado curto.
        """
        aparelho = [1 for s in self.saidas
                    if xyz(s).DistanceTo(xyz(inicio)) * PE < 0.005]
        # Virar primeiro: com o lado comprido não cabe, e a troca desligava-a
        self._lado_curto(curva, toco, inicio, p)
        if not aparelho or self.curva_saida is None:
            return
        if not self.curva_saida.IsActive:
            self.curva_saida.Activate()
        curva.ChangeTypeId(self.curva_saida.Id)
        self.doc.Regenerate()
        if [c for c in esg.conectores(curva) if not c.IsConnected]:
            raise Exception("a curva genérica não ligou à saída do aparelho")

    def _lado_curto(self, curva, toco, inicio, p):
        """
        À saída do aparelho há pouco espaço: a boca da curva fica para o
        outro lado, se a família o permitir.
        """
        inverter = curva.LookupParameter("Invert_Orientation")
        if inverter is None or inverter.IsReadOnly:
            return
        self.doc.Regenerate()
        lados = dict([(c.Origin.DistanceTo(p), c)
                      for c in esg.conectores(curva)])
        meu = min(esg.conectores(curva),
                  key=lambda c: c.Origin.DistanceTo(xyz(inicio)))
        if meu.Origin.DistanceTo(p) > min(lados) + 0.001:
            inverter.Set(1 - inverter.AsInteger())
            self.doc.Regenerate()

    def tampar(self, tubo):
        """Tampa na ponta livre do tubo (o terminal na cobertura)."""
        PlumbingUtils.PlaceCapOnOpenEnds(
            self.doc, tubo.Id, ElementId.InvalidElementId)
        self.doc.Regenerate()

    def tampar_em(self, tubos, onde):
        """Tampa na ponta livre que estiver neste ponto."""
        for t in tubos:
            for c in esg.conectores(t):
                if (not c.IsConnected and c.Origin.DistanceTo(xyz(onde))
                        * PE < 0.02):
                    self.tampar(t)
                    return
        raise Exception("não encontrei a ponta da boca de limpeza")

    def no_fim(self, tubos, onde):
        """O tubo com a ponta livre neste ponto."""
        for t in tubos:
            for c in esg.conectores(t):
                if (not c.IsConnected and c.Origin.DistanceTo(xyz(onde))
                        * PE < 0.02):
                    return t
        raise Exception("o ramal não chega ao tubo de queda")

    def mudar_dn(self, tubos, pecas, dn):
        """Muda o DN de um tubo de queda modelado, com as suas curvas."""
        def soltas():
            return len([1 for t in tubos for c in esg.conectores(t)
                        if not c.IsConnected])
        antes = soltas()
        for t in tubos:
            t.LookupParameter("Diameter").Set(dn / 304.8)
        self.doc.Regenerate()
        for f in pecas:
            p = f.LookupParameter("Nominal Radius") if f.IsValidObject \
                else None
            if p is not None and not p.IsReadOnly:
                p.Set(dn / 304.8 / 2.0)
        self.doc.Regenerate()
        if soltas() != antes or [t for t in tubos if abs(
                t.Diameter * 304.8 - dn) > 0.5]:
            raise Exception("não consegui passar o tubo de queda {} para "
                            "DN{}: mudar à mão".format(tubos[0].Id, dn))

    def subir_topo(self, tubos, z):
        """
        Prolonga um tubo de queda modelado até à cota de saída. Devolve
        False se o topo estiver ligado a outra coisa que não uma tampa.
        """
        t = max(tubos, key=lambda t: max(
            [k.Origin.Z for k in esg.conectores(t)]))
        c = max(esg.conectores(t), key=lambda k: k.Origin.Z)
        if c.Origin.Z * PE > z - 0.01:
            return True
        for o in list(c.AllRefs):
            e = o.Owner
            if e.Id == t.Id or not isinstance(e, FamilyInstance):
                continue
            if len(esg.conectores(e)) > 1:
                return False
            self.doc.Delete(e.Id)
            self.doc.Regenerate()
        c = max(esg.conectores(t), key=lambda k: k.Origin.Z)
        c.Origin = XYZ(c.Origin.X, c.Origin.Y, z / PE)
        self.doc.Regenerate()
        self.tampar(t)
        return True

    def acrescentar_pe(self, tubos, pontos):
        """
        Uma prumada já no modelo, solta em baixo: acerta-se a ponta e
        faz-se o pé até à caixa. pontos: os de pe_de_tubo.
        """
        t = min(tubos, key=lambda t: min(
            [c.Origin.Z for c in esg.conectores(t)]))
        c = min(esg.conectores(t), key=lambda c: c.Origin.Z)
        alto = max([k.Origin.Z for k in esg.conectores(t)])
        if c.IsConnected:
            return tubos
        p = xyz(pontos[1])
        if alto * PE < pontos[1][2] + 0.3:
            raise Exception("o tubo de queda {} está todo abaixo da "
                            "caixa".format(t.Id))
        c.Origin = XYZ(c.Origin.X, c.Origin.Y, p.Z)
        self.doc.Regenerate()
        pe = self.cadeia(pontos[1:], int(round(t.Diameter * 304.8)))
        self.doc.Create.NewElbowFitting(boca(t, p), boca(pe[0], p))
        self.doc.Regenerate()
        topo = max(tubos, key=lambda t: max(
            [k.Origin.Z for k in esg.conectores(t)]))
        if not max(esg.conectores(topo),
                   key=lambda k: k.Origin.Z).IsConnected:
            self.tampar(topo)
        return tubos + pe

    def ligar_aparelho(self, conector, tubo):
        b = boca(tubo, conector.Origin)
        if b.Origin.DistanceTo(conector.Origin) * PE > 0.01:
            raise Exception("o tubo não chegou ao conector do aparelho")
        b.ConnectTo(conector)

    def entroncar(self, principais, ponto, ramal):
        """
        Liga a ponta do ramal a uma linha de tubos, no ponto. Devolve a
        linha com os dois pedaços do tubo cortado.
        """
        p = xyz(ponto)
        alvo = min(principais,
                   key=lambda t: t.Location.Curve.Distance(p))
        curva = alvo.Location.Curve
        corte = curva.Project(p).XYZPoint
        if corte.DistanceTo(p) * PE > 0.03:
            raise Exception("o ramal não encontra a linha principal")
        if min(corte.DistanceTo(curva.GetEndPoint(0)),
               corte.DistanceTo(curva.GetEndPoint(1))) * PE < 0.05:
            raise Exception("entronca em cima de uma curva")
        novo = self.doc.GetElement(
            PlumbingUtils.BreakCurve(self.doc, alvo.Id, corte))
        self.feitos.append((novo, (curva.GetEndPoint(1)
                                   - curva.GetEndPoint(0)).Normalize()))
        self.doc.Regenerate()
        self._te(boca(alvo, corte), boca(novo, corte), ramal, corte)
        self.doc.Regenerate()
        return principais + [novo]

    def _te(self, a, b, ramal, p):
        """
        O Revit só monta o tê a 90° pela API: monta-se com um tubo
        provisório, acerta-se o ângulo no conector e liga-se o ramal.
        """
        par = tuple([int(round(t * 304.8 * 2)) for t in (
            a.Radius, boca(ramal, p).Radius)])
        if par[0] <= 125 and par not in regras.FORQUILHAS:
            raise Exception("não há forquilha a 45° de {}x{}".format(*par))
        c = boca(ramal, p)
        longe = max([k.Origin for k in esg.conectores(ramal)],
                    key=lambda o: o.DistanceTo(p))
        u = (longe - p).Normalize()
        w = (a.Origin - b.Origin)
        if w.GetLength() < 1e-6:
            w = a.CoordinateSystem.BasisZ
        w = w.Normalize()
        cos = u.DotProduct(w)
        perp = (u - w.Multiply(cos)).Normalize()
        angulo = math.acos(max(-1.0, min(1.0, cos)))

        provisorio = Pipe.Create(
            self.doc, self.sistema.Id, self.tipo.Id, ramal.ReferenceLevel.Id,
            p, p + perp.Multiply(1.0 / PE))
        # Com o DN do ramal, o Revit põe logo a redução no tê
        provisorio.LookupParameter("Diameter").Set(ramal.Diameter)
        self.doc.Regenerate()
        te = self.doc.Create.NewTeeFitting(a, b, boca(provisorio, p))
        self.doc.Delete(provisorio.Id)
        self.doc.Regenerate()

        # Se houver redução, soltá-la enquanto o tê muda de ângulo
        reducao = None
        for k in esg.conectores(te):
            if abs(k.CoordinateSystem.BasisZ.DotProduct(perp)) < 0.99:
                continue
            for o in list(k.AllRefs):
                if o.Owner.Id != te.Id and isinstance(
                        o.Owner, FamilyInstance):
                    reducao = o.Owner
                    k.DisconnectFrom(o)

        def derivacao():
            return max(esg.conectores(te), key=lambda k: abs(
                k.CoordinateSystem.BasisZ.DotProduct(perp)))

        for x in (angulo, math.pi - angulo):
            if abs(derivacao().CoordinateSystem.BasisZ.DotProduct(u)
                   - 1) > 1e-5:
                derivacao().Angle = x
                self.doc.Regenerate()
        d = derivacao()
        if d.CoordinateSystem.BasisZ.DotProduct(u) < 0.9999:
            raise Exception("o tê não aceita {:.0f}°".format(
                math.degrees(angulo)))

        # Com o ângulo mudado, o eixo da derivação já não passa no ponto:
        # o tê desliza na linha principal até ficar no eixo do ramal
        fora = d.Origin - p
        lado = fora.DotProduct(perp) / u.DotProduct(perp)
        desvio = fora.DotProduct(w) - lado * u.DotProduct(w)
        if abs(desvio) * PE > 0.0005:
            ElementTransformUtils.MoveElement(
                self.doc, te.Id, w.Multiply(-desvio))
            self.doc.Regenerate()
            d = derivacao()
        self.desvios.append(round(desvio * PE, 4))

        if reducao is not None:
            topo = max(esg.conectores(reducao), key=lambda k: k.Radius)
            eixo = perp.CrossProduct(u)
            if eixo.GetLength() > 1e-6:
                ElementTransformUtils.RotateElement(
                    self.doc, reducao.Id, Line.CreateUnbound(
                        topo.Origin, eixo.Normalize()), perp.AngleTo(u))
                self.doc.Regenerate()
            topo = max(esg.conectores(reducao), key=lambda k: k.Radius)
            ElementTransformUtils.MoveElement(
                self.doc, reducao.Id, d.Origin - topo.Origin)
            self.doc.Regenerate()
            max(esg.conectores(reducao),
                key=lambda k: k.Radius).ConnectTo(d)
            d = boca(reducao, longe)
            if d.CoordinateSystem.BasisZ.DotProduct(u) < 0.9999:
                raise Exception("a redução não ficou alinhada com o ramal")

        # Encurtar o ramal até à boca livre: a do tê ou a da redução
        if d.Origin.DistanceTo(p) >= longe.DistanceTo(p) - 0.01 / PE:
            raise Exception("troço curto de mais para entroncar")
        c.Origin = d.Origin
        self.doc.Regenerate()
        boca(ramal, d.Origin).ConnectTo(d)


def pe_de_tubo(topo, centro, face, z, inclinacao, raio):
    """
    Pontos de uma descida que passa a horizontal com duas curvas de 45° e
    segue até 5 cm para dentro da caixa.
    topo: (x, y, z); centro: (x, y) da caixa; face: do centro à face
    z: cota do eixo à entrada da caixa; raio: avanço da diagonal
    """
    dx, dy = centro[0] - topo[0], centro[1] - topo[1]
    n = math.sqrt(dx * dx + dy * dy)
    ux, uy = dx / n, dy / n
    fim = n - face + 0.05
    if fim < raio + 0.10:
        raio = max(fim - 0.10, 0.05)

    def cota(s):
        return z + inclinacao * (fim - s)

    return [topo, (topo[0], topo[1], cota(raio) + raio),
            (topo[0] + ux * raio, topo[1] + uy * raio, cota(raio)),
            (topo[0] + ux * fim, topo[1] + uy * fim, z)]


def mudar_saida(doc, p, novo, caixa, tubo):

    """
    Com outro diâmetro, a boca da caixa sobe para a soleira ficar na mesma
    cota. O tubo solta-se, acompanha a boca e volta a ligar-se.
    """

    par = [(k, r) for k in esg.conectores(caixa) for r in k.AllRefs
           if r.Owner.Id == tubo.Id]

    if not par:
        p.Set(novo)
        return

    ponta = par[0][1]
    onde = ponta.Origin
    par[0][0].DisconnectFrom(ponta)
    p.Set(novo)
    doc.Regenerate()
    boca = min(esg.conectores(caixa),
               key=lambda k: k.Origin.DistanceTo(onde))
    ElementTransformUtils.MoveElement(doc, tubo.Id, boca.Origin - onde)
    doc.Regenerate()
    ponta = min(esg.conectores(tubo),
                key=lambda k: k.Origin.DistanceTo(boca.Origin))
    ponta.ConnectTo(boca)
