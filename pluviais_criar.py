# -*- coding: utf-8 -*-
""" Cria no Revit a rede pluvial traçada: caixas, coletores e tubos de queda.
Só dentro de uma transação.
"""

import math

from Autodesk.Revit.DB import *
from Autodesk.Revit.DB.Plumbing import Pipe
from Autodesk.Revit.DB.Structure import StructuralType

import esgotos as esg
import esgotos_criar as criador
import esgotos_marcas
import pluviais as plu
import rpae_esgotos
import rpae_pluviais as regras

PE = esg.PE
MUDA_DN = 0.35           # da primeira curva do pé à redução, a prumo
por = criador.por
distancia = rpae_esgotos.distancia


def metros(p):
    return (p.X * PE, p.Y * PE)


def face(caixa):
    """Do centro à face, pela posição do conector (m)."""
    return distancia(metros(esg.conectores(caixa)[0].Origin),
                     metros(caixa.Location.Point))


def eixo(caixa):
    return esg.conectores(caixa)[0].Origin.Z * PE


def tudo(doc):
    """Ids de tubos, acessórios e caixas, para ver depois o que é novo."""
    return set([e.Id for c in (BuiltInCategory.OST_PipeCurves,
                               BuiltInCategory.OST_PipeFitting)
                for e in esg.obter(doc, c)] + [c.Id for c in plu.caixas(doc)])


class Criador(object):

    def __init__(self, doc):
        self.doc = doc
        self.rede = criador.Rede(doc, plu.SISTEMA)
        self.falhas = []
        self.notas = []

    # ------------------------------------------------------ caixas

    def type_com_altura(self, modelo, altura):
        """O type da mesma família com esta altura; cria se faltar."""
        familia, nomes = modelo.Family, []
        redonda = modelo.LookupParameter("Redonda")
        t = None
        for i in familia.GetFamilySymbolIds():
            x = self.doc.GetElement(i)
            nomes.append(Element.Name.GetValue(x))
            p = x.LookupParameter("Altura Caixa")
            if t is not None or abs(p.AsDouble() * PE - altura) > 0.002:
                continue
            # Se a forma se escolhe no type, tem de ser igual
            if (redonda is None or redonda.IsReadOnly or x.LookupParameter(
                    "Redonda").AsInteger() == redonda.AsInteger()):
                t = x
        if t is None:
            nome = "{:.2f} m".format(altura)
            while nome in nomes:
                nome += " EP"
            t = modelo.Duplicate(nome)
            t.LookupParameter("Altura Caixa").Set(altura / PE)
            self.notas.append("type de caixa novo: {}".format(nome))
        if not t.IsActive:
            t.Activate()
            self.doc.Regenerate()
        return t

    def rodar(self, e, direcao):
        z = esg.conectores(e)[0].CoordinateSystem.BasisZ
        angulo = math.atan2(direcao[1], direcao[0]) - math.atan2(z.Y, z.X)
        if abs(angulo) > 0.001:
            p = e.Location.Point
            ElementTransformUtils.RotateElement(
                self.doc, e.Id, Line.CreateBound(p, p + XYZ.BasisZ), angulo)

    def caixa(self, e, modelo, p, tampa, altura, dn, direcao, marca):
        """Cria a caixa, ou acerta uma que já exista (e)."""
        doc = self.doc
        t = self.type_com_altura(modelo, altura)
        if e is None:
            onde = criador.xyz(p + (tampa,))
            e = doc.Create.NewFamilyInstance(
                onde, t, criador.nivel(doc, tampa),
                StructuralType.NonStructural)
            doc.Regenerate()
            desvio = onde - e.Location.Point
            if desvio.GetLength() > 0.001:
                ElementTransformUtils.MoveElement(doc, e.Id, desvio)
            por(e, esg.PARAM_PLUVIAL, 1)
            por(e, "Caudal acumulado", 0.0)
        elif e.GetTypeId() != t.Id:
            e.ChangeTypeId(t.Id)
        por(e, "Diâmetro", dn / 304.8)
        doc.Regenerate()
        if direcao:
            self.rodar(e, direcao)
            doc.Regenerate()
        topo = e.Location.Point.Z * PE
        criador.por_marca(e, marca)
        por(e, esgotos_marcas.COTA_TOPO, "{:.2f}".format(topo))
        por(e, esgotos_marcas.COTA_FUNDO, "{:.2f}".format(
            topo - esg.altura_caixa(doc, e)))
        return e

    # ------------------------------------------------------ tubos

    def coletor(self, caixa, jus, dn, marca):
        """Ligado à caixa de onde sai, só a tocar na seguinte."""
        a = esg.conectores(caixa)[0]
        o, centro = metros(a.Origin), metros(jus.Location.Point)
        n = distancia(o, centro)
        k = (n - face(jus) + 0.05) / n
        # Com DN diferentes, o que se alinha são as soleiras
        z = eixo(jus) + (dn / 1000.0 - jus.LookupParameter(
            "Diâmetro").AsDouble() * PE) / 2
        fim = (o[0] + (centro[0] - o[0]) * k, o[1] + (centro[1] - o[1]) * k, z)
        t = Pipe.Create(self.doc, self.rede.tipo.Id,
                        criador.nivel(self.doc, z).Id, a, criador.xyz(fim))
        t.SetSystemType(self.rede.sistema.Id)
        t.LookupParameter("Diameter").Set(dn / 304.8)
        por(t, "Troço", marca)
        por(t, "Colector", 1)
        return t

    def queda(self, caleira, inicio, dn, marca, caixa=None, fim=(),
              dn_pe=None):
        """
        inicio: pontos da caleira até à prumada; depois, o pé até à caixa ou
        os pontos do fim, na descarga direta. dn_pe: o do pé, se for maior;
        muda a prumo, por cima das curvas.
        """
        c = esg.conector_esgoto(caleira)
        if c.IsConnected:
            raise Exception("a caleira já está ligada")
        if caixa is not None:
            fim = criador.pe_de_tubo(
                inicio[-1], metros(caixa.Location.Point), face(caixa),
                eixo(caixa), regras.INCLINACAO, 0.17)[1:]
        pontos, dns = list(inicio) + list(fim), None
        if dn_pe and dn_pe != dn:
            muda = fim[0][:2] + (fim[0][2] + MUDA_DN,)
            pontos = list(inicio) + [muda] + list(fim)
            dns = [dn] * len(inicio) + [dn_pe] * len(fim)
        tubos = self.rede.cadeia(pontos, dn, dns)
        self.rede.ligar_aparelho(esg.conector_esgoto(caleira), tubos[0])
        for t in tubos:
            por(t, "Troço", marca)
            por(t, "Tubo de Queda", 1)

    def tentar(self, nome, funcao):
        """O que falhar desfaz-se sozinho e fica na lista."""
        antes = list(self.rede.feitos)
        st = SubTransaction(self.doc)
        st.Start()
        try:
            funcao()
            self.doc.Regenerate()
            self.rede.conferir()
            st.Commit()
            return True
        except Exception as erro:
            st.RollBack()
            self.rede.feitos[:] = antes
            self.falhas.append("{}: {}".format(nome,
                                               str(erro).split("\n")[0]))
            return False
