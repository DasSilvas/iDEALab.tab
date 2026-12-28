# -*- coding: utf-8 -*-
""" Leitura da arquitetura para os esgotos: do link carregado ou, sem link
com compartimentos, do próprio modelo. Só a fase mais recente e só o que
não está demolido. Não altera nada. Coordenadas do modelo, em metros.
"""

from Autodesk.Revit.DB import *

import esgotos as esg
import rpae_esgotos as regras
import rpae_proposta as proposta

PE = 0.3048

# Um Room com uma destas palavras no nome é terraço
TERRACOS = ["terraço", "terraco", "varanda"]


def _lista(d, categoria):
    return list(FilteredElementCollector(d).OfCategory(categoria)
                .WhereElementIsNotElementType())


def _atual(e):
    try:
        return e.DemolishedPhaseId == ElementId.InvalidElementId
    except:
        return True


class Arquitetura(object):

    def __init__(self, doc):
        fontes = [(doc, Transform.Identity)]
        for link in FilteredElementCollector(doc).OfClass(RevitLinkInstance):
            d = link.GetLinkDocument()
            if d is not None:
                fontes.append((d, link.GetTotalTransform()))
        self.salas = []
        self.terracos = []          # Rooms de terraço: não são casa
        for d, t in fontes:
            self._ler_salas(d, t)
        self._ler_paredes(fontes)
        self._ler_solidos(fontes)

    def _ler_salas(self, d, t):
        fases = list(d.Phases)
        for r in _lista(d, BuiltInCategory.OST_Rooms):
            if r.Area <= 0:
                continue
            f = r.get_Parameter(BuiltInParameter.ROOM_PHASE)
            if f is not None and fases and f.AsElementId() != fases[-1].Id:
                continue
            limites = r.GetBoundarySegments(SpatialElementBoundaryOptions())
            if not limites:
                continue
            pol = []
            for s in limites[0]:
                p = t.OfPoint(s.GetCurve().GetEndPoint(0))
                pol.append((p.X * PE, p.Y * PE))
            z = t.OfPoint(XYZ(0, 0, r.Level.Elevation)).Z * PE
            nome = r.get_Parameter(BuiltInParameter.ROOM_NAME).AsString()
            s = {"id": str(r.Id), "nome": nome or "",
                 "cota": round(z, 3), "pol": pol}
            if [1 for n in TERRACOS if n in s["nome"].lower()]:
                self.terracos.append(s)
            else:
                self.salas.append(s)

    def no_piso(self, cota):
        """Compartimentos do piso com esta cota (tolerância de 0,60 m)."""
        return [s for s in self.salas if abs(s["cota"] - cota) <= 0.6]

    def _ler_paredes(self, fontes):
        self.exteriores = []        # (a, b, espessura, zmin, zmax)
        self.paredes = []           # todas, com os mesmos dados
        self.vaos_z = []            # (ponto, largura, zmin, zmax)
        self.vaos = []              # (ponto, largura)
        duvida = []
        larguras = [BuiltInParameter.FAMILY_WIDTH_PARAM,
                    BuiltInParameter.DOOR_WIDTH,
                    BuiltInParameter.WINDOW_WIDTH]
        for d, t in fontes:
            for w in FilteredElementCollector(d).OfClass(Wall):
                if not _atual(w) or not isinstance(w.Location, LocationCurve):
                    continue
                bb = w.get_BoundingBox(None)
                if bb is None:
                    continue
                c = w.Location.Curve
                a, b = [t.OfPoint(c.GetEndPoint(n)) for n in (0, 1)]
                w_ = ((a.X * PE, a.Y * PE), (b.X * PE, b.Y * PE), w.Width * PE,
                      (bb.Min.Z + t.Origin.Z) * PE,
                      (bb.Max.Z + t.Origin.Z) * PE)
                self.paredes.append(w_)
                if w.WallType.Function == WallFunction.Exterior:
                    self.exteriores.append(w_)
            for cat in [BuiltInCategory.OST_Doors,
                        BuiltInCategory.OST_Windows]:
                for e in _lista(d, cat):
                    if not _atual(e) or not isinstance(
                            e.Location, LocationPoint):
                        continue
                    larg = 0.0
                    for o in (e, e.Symbol):
                        for bp in larguras:
                            p = o.get_Parameter(bp)
                            if p is not None:
                                larg = max(larg, p.AsDouble() * PE)
                    q = t.OfPoint(e.Location.Point)
                    q = (q.X * PE, q.Y * PE)
                    bb = e.get_BoundingBox(None)
                    if bb is not None:
                        self.vaos_z.append((
                            q, larg or 1.5, (bb.Min.Z + t.Origin.Z) * PE,
                            (bb.Max.Z + t.Origin.Z) * PE))
                    if larg > 0:
                        self.vaos.append((q, larg))
                    else:
                        duvida.append(q)
        # Sem largura legível: se não houver outro vão no sítio (é comum a
        # janela e o estore serem duas famílias), conta com 1,50 m
        for q in duvida:
            if not [v for v, l in self.vaos if regras.distancia(v, q) < 0.5]:
                self.vaos.append((q, 1.5))

    def paredes_da_casa(self, salas, cota):
        """
        (fachadas, muros) à cota do piso: as fachadas encostam a um
        compartimento, os muros são as outras paredes exteriores.
        """
        fachadas, muros = [], []
        for a, b, esp, z0, z1 in self.exteriores:
            if z0 > cota + 0.5 or z1 < cota + 0.3:
                continue
            m = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            perto = [p for p in (m, ((a[0] + m[0]) / 2, (a[1] + m[1]) / 2),
                                 ((b[0] + m[0]) / 2, (b[1] + m[1]) / 2))
                     if [s for s in salas if proposta.dist_poligono(
                         p, s["pol"]) <= esp / 2 + 0.15]]
            if len(perto) >= 2:
                fachadas.append((a, b, esp))
            else:
                muros.append((a, b, esp))
        return fachadas, muros

    def paredes_a_cota(self, z):
        """[(a, b, espessura)] das paredes que existem a esta cota."""
        return [(a, b, esp) for a, b, esp, z0, z1 in self.paredes
                if z0 <= z <= z1]

    def _ler_solidos(self, fontes):
        self.solidos = []           # (sólido, inversa, transformação, terreno)
        self.tetos = []             # o mesmo, para os tetos falsos
        for d, t in fontes:
            for cat in [BuiltInCategory.OST_Toposolid,
                        BuiltInCategory.OST_Floors,
                        BuiltInCategory.OST_Roofs,
                        BuiltInCategory.OST_Ceilings]:
                lista = (self.tetos if cat == BuiltInCategory.OST_Ceilings
                         else self.solidos)
                for e in _lista(d, cat):
                    if not _atual(e):
                        continue
                    g = e.get_Geometry(Options())
                    for s in g or []:
                        if isinstance(s, Solid) and s.Volume > 0:
                            lista.append((
                                s, t.Inverse, t,
                                cat == BuiltInCategory.OST_Toposolid))

    def cotas(self, ponto, so_terreno=False, solidos=None):
        """Cotas das faces de cima do que há na vertical do ponto."""
        r = []
        a = XYZ(ponto[0] / PE, ponto[1] / PE, -3000)
        b = XYZ(ponto[0] / PE, ponto[1] / PE, 3000)
        opcoes = SolidCurveIntersectionOptions()
        for s, inv, t, terreno in (self.solidos if solidos is None
                                   else solidos):
            if so_terreno and not terreno:
                continue
            x = s.IntersectWithCurve(
                Line.CreateBound(inv.OfPoint(a), inv.OfPoint(b)), opcoes)
            for n in range(x.SegmentCount):
                c = x.GetCurveSegment(n)
                r.append(max([t.OfPoint(c.GetEndPoint(k)).Z
                              for k in (0, 1)]) * PE)
        return sorted(r)

    def teto(self, ponto, z0, z1):
        """Face de cima do teto falso entre duas cotas; None se não houver."""
        r = [c for c in self.cotas(ponto, solidos=self.tetos) if z0 < c < z1]
        return max(r) if r else None

    def tampa(self, ponto, cota_piso):
        """
        Cota da tampa de uma caixa: o terreno, ou o pavimento exterior que
        lá esteja por cima. None sem toposolid ou fora dele.
        """
        if not [1 for s in self.solidos if s[3]]:
            return None
        z = [c for c in self.cotas(ponto) if c <= cota_piso + 0.05]
        return max(z) if z else None

    def topo(self, ponto):
        """Face de cima da laje ou cobertura mais alta no ponto."""
        z = self.cotas(ponto)
        return max(z) if z else None


    def terraco(self, ponto, z):
        """
        O Room de terraço por onde sai um tubo a esta cota, ou None. O tubo
        pode ir na parede ao lado: conta até 0,60 m do limite do Room.
        """
        for s in self.terracos:
            if (abs(s["cota"] - z) <= 0.6
                    and proposta.dist_poligono(ponto, s["pol"]) <= 0.60):
                return s
        return None

    def regras_saida(self, ponto, acima=regras.SAIDA_COBERTURA):
        """
        [(cota mínima, regra)] da abertura de um tubo de queda para o
        exterior, pelo art. 233.º, n.º 5, do DR 23/95; [] sem cobertura.
        acima: metros acima da cobertura. As chaminés não se conseguem ler.
        """
        laje = self.topo(ponto)
        if laje is None:
            return []
        s = self.terraco(ponto, laje)
        if s:
            r = [(laje + regras.SAIDA_TERRACO, "{:.2f} m acima do pavimento "
                  "do terraço (Room {})".format(regras.SAIDA_TERRACO,
                                                s["nome"]))]
        else:
            r = [(laje + acima, "{:.2f} m acima da cobertura".format(acima))]
        # Dentro de uma platibanda, tem de sair por cima dela
        r += [(z1 + acima, "{:.2f} m acima da platibanda".format(acima))
              for a, b, esp, z0, z1 in self.paredes if z1 > laje
              and regras._dist_ponto_seg(ponto, a, b) < esp / 2 + 0.05]
        vergas = [z1 for p, larg, z0, z1 in self.vaos_z
                  if regras.distancia(ponto, p) - larg / 2
                  < regras.SAIDA_DIST_VAO]
        if vergas:
            r.append((max(vergas) + regras.SAIDA_VERGA, "{:.2f} m acima da "
                      "verga de um vão a menos de {:.0f} m, à cota "
                      "{:.2f}".format(regras.SAIDA_VERGA,
                                      regras.SAIDA_DIST_VAO, max(vergas))))
        return r

    def saida(self, ponto):
        """(cota, regra) que manda; (None, "") sem cobertura."""
        r = self.regras_saida(ponto)
        if not r:
            return None, ""
        # A primeira só cede se outra pedir mesmo mais
        melhor = r[0]
        for x in r[1:]:
            if x[0] > melhor[0] + 0.005:
                melhor = x
        return melhor


def ler_nomes(doc, aparelhos):
    """
    Preenche esg.NOMES_SALAS, para saber quais estão em balneários. Devolve
    a arquitetura que leu.
    """
    casa = Arquitetura(doc)
    salas = casa.salas
    for a in aparelhos:
        p = a.Location.Point
        s = proposta.compartimento(
            (p.X * PE, p.Y * PE),
            [x for x in salas if abs(x["cota"] - p.Z * PE) <= 0.6])
        esg.NOMES_SALAS[a.Id.ToString()] = s["nome"] if s else ""
    return casa
