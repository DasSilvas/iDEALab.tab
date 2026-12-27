# -*- coding: utf-8 -*-

__title__ = "Nuvem de\nPontos"
__doc__ = ("WIP. Deteta níveis, paredes, portas, janelas, pavimentos e tetos "
           "numa nuvem de pontos (RCP/RCS) e modela o que for escolhido")
__author__ = "Joao Ferreira, OE nº 86233"

# ============================================================
# 1. Lê a nuvem colocada no modelo. Se a vista ativa for 3D com a Section
#    Box ligada, lê só o que está dentro dela.
# 2. Mostra os níveis, a planta e a lista do que encontrou. Até aqui não
#    altera nada.
# 3. Pergunta o que modelar. Cada elemento criado leva nos Comments o
#    texto de MARCA, para o encontrar ou apagar.
#
# A deteção está no nuvem_detecao.py, com os critérios no início.
# Testar sempre numa cópia do modelo.
# ============================================================

import math
import os
import sys

pasta = os.path.dirname(__file__)
raiz_tab = os.path.abspath(os.path.join(pasta, "..", ".."))

for caminho in (raiz_tab, pasta):
    if caminho not in sys.path:
        sys.path.insert(0, caminho)

from System import Array, Single
from System.Collections.Generic import List
from System.Runtime.InteropServices import Marshal

from Autodesk.Revit.DB import *
from Autodesk.Revit.DB.PointClouds import PointCloudFilterFactory
from Autodesk.Revit.DB.Structure import StructuralType

import esgotos as esg           # só o executar(), comum aos vários scripts
import nuvem_detecao as nd

PE = 0.3048
MARCA = "Nuvem de Pontos"
TOL_NIVEL = 0.05                # m, para usar um nível que já existe
ARRED_VAO = 0.05                # m, portas e janelas
ESP_LAJE = 0.25                 # m, quando não dá para medir
MAX_PONTOS = 1000000            # limite do Revit em cada leitura

CATEGORIAS = [("Níveis", "niveis"), ("Paredes", "paredes"),
              ("Pavimentos", "pavimentos"), ("Tetos", "tetos"),
              ("Portas", "portas"), ("Janelas", "janelas"),
              ("Portas e janelas a confirmar", "duvidas")]

# Pelo MCP, em vez das janelas:
# OPCOES = {"modelar": ["niveis", "paredes", ...], "esp_exterior": 0.30,
#           "apagar": True, "familia_porta": "...", "familia_janela": "..."}
OPCOES = globals().get("OPCOES")

doc = __revit__.ActiveUIDocument.Document

if OPCOES is None:
    from pyrevit import forms, script
    saida = script.get_output()


def nome(e):
    return Element.Name.GetValue(e)


def xyz(p, z):
    return XYZ(p[0] / PE, p[1] / PE, z / PE)


# ---------------------------------------------------------- Leitura da nuvem
class Nuvem(object):

    """Lê pontos em metros, nas coordenadas do modelo."""

    def __init__(self, instancia):
        self.inst = instancia
        bb = instancia.get_BoundingBox(None)
        if bb is None:
            raise Exception("A nuvem não tem limites: ver se está carregada.")
        lo, hi = [bb.Min.X, bb.Min.Y, bb.Min.Z], [bb.Max.X, bb.Max.Y, bb.Max.Z]
        self.recorte = False
        v = doc.ActiveView
        if isinstance(v, View3D) and v.IsSectionBoxActive:
            s = v.GetSectionBox()
            c = [s.Transform.OfPoint(XYZ(x, y, z))
                 for x in (s.Min.X, s.Max.X) for y in (s.Min.Y, s.Max.Y)
                 for z in (s.Min.Z, s.Max.Z)]
            for k, eixo in enumerate(("X", "Y", "Z")):
                w = [getattr(p, eixo) for p in c]
                lo[k], hi[k] = max(lo[k], min(w)), min(hi[k], max(w))
            self.recorte = True
            if [1 for k in range(3) if hi[k] - lo[k] < 1.0]:
                raise Exception("A Section Box da vista ativa não apanha a "
                                "nuvem.")
        self.lo = [x * PE for x in lo]
        self.hi = [x * PE for x in hi]
        self.m = None
        self._calibrar()

    def _brutos(self, planos, dist):
        filtro = PointCloudFilterFactory.CreateMultiPlaneFilter(planos)
        c = self.inst.GetPoints(filtro, dist / PE, MAX_PONTOS)
        n = c.Count
        if not n:
            return []
        try:
            # CloudPoint: X, Y, Z (float) e cor (int), 16 bytes
            v = Array.CreateInstance(Single, n * 4)
            Marshal.Copy(c.GetPointBufferPointer(), v, 0, n * 4)
            for p in c:
                if abs(p.X - v[0]) + abs(p.Y - v[1]) + abs(p.Z - v[2]) > 1e-3:
                    raise Exception("memória com outra ordem")
                break
            return [(v[k], v[k + 1], v[k + 2]) for k in range(0, n * 4, 4)]
        except:
            return [(p.X, p.Y, p.Z) for p in c]

    def _planos(self, o, ang, comp, larg, z0, z1):
        c, s = math.cos(ang), math.sin(ang)
        u, v = XYZ(c, s, 0), XYZ(-s, c, 0)
        a = xyz(o, z0)
        b = a + u * (comp / PE) + v * (larg / PE) + XYZ(0, 0, (z1 - z0) / PE)
        # Ficam os pontos do lado para onde aponta a normal
        r = List[Plane]()
        for n, p in ((u, a), (v, a), (XYZ.BasisZ, a), (u.Negate(), b),
                     (v.Negate(), b), (XYZ.BasisZ.Negate(), b)):
            r.Add(Plane.CreateByNormalAndOrigin(n, p))
        return r

    def _calibrar(self):
        """
        O filtro está nas coordenadas do modelo, mas os pontos vêm nas da
        nuvem. Escolhe a transformação que os põe dentro do filtro.
        """
        hipoteses = []
        for t in (self.inst.GetTransform(), self.inst.GetTotalTransform(),
                  Transform.Identity):
            for e in (1.0, 1 / PE):
                hipoteses.append([t.BasisX, t.BasisY, t.BasisZ, t.Origin, e])
        meio = [(a + b) / 2 for a, b in zip(self.lo, self.hi)]
        for f in (0.02, 0.05, 0.12, 0.3, 0.6, 1.0):
            d = [(b - a) * f for a, b in zip(self.lo, self.hi)]
            o = [m - x / 2 for m, x in zip(meio, d)]
            pts = self._brutos(self._planos(o, 0.0, d[0], d[1], o[2],
                                            o[2] + d[2]), 0.05)
            if len(pts) >= 200:
                break
        if len(pts) < 200:
            raise Exception("A nuvem não devolve pontos: ver se o ficheiro "
                            "RCP e a pasta dos RCS estão acessíveis.")
        pts = pts[::max(1, len(pts) // 2000)]
        melhor = None
        for h in hipoteses:
            self._usar(h)
            q = [self._modelo(p) for p in pts]
            n = len([1 for p in q if not [1 for k in range(3) if not (
                o[k] - 0.01 <= p[k] <= o[k] + d[k] + 0.01)]])
            if melhor is None or n > melhor[0]:
                melhor = (n, h)
        if melhor[0] < 0.9 * len(pts):
            raise Exception("Não foi possível acertar as coordenadas da "
                            "nuvem com as do modelo ({:.0f}% dos pontos no "
                            "sítio).".format(100.0 * melhor[0] / len(pts)))
        self._usar(melhor[1])

    def _usar(self, h):
        x, y, z, o, e = h
        e *= PE
        self.m = (x.X * e, y.X * e, z.X * e, o.X * PE,
                  x.Y * e, y.Y * e, z.Y * e, o.Y * PE,
                  x.Z * e, y.Z * e, z.Z * e, o.Z * PE)

    def _modelo(self, p):
        m, (x, y, z) = self.m, p
        return (m[0] * x + m[1] * y + m[2] * z + m[3],
                m[4] * x + m[5] * y + m[6] * z + m[7],
                m[8] * x + m[9] * y + m[10] * z + m[11])

    def ler(self, o, ang, comp, larg, z0, z1, dist, nivel=0):
        z0, z1 = max(z0, self.lo[2] - 0.01), min(z1, self.hi[2] + 0.01)
        if z1 <= z0:
            return []
        pts = self._brutos(self._planos(o, ang, comp, larg, z0, z1), dist)
        # Perto do limite do Revit faltam pontos: partir ao meio
        if len(pts) > 0.9 * MAX_PONTOS and nivel < 8 and max(comp, larg) > 1:
            if comp >= larg:
                m = (o[0] + math.cos(ang) * comp / 2,
                     o[1] + math.sin(ang) * comp / 2)
                a = (comp / 2, larg)
            else:
                m = (o[0] - math.sin(ang) * larg / 2,
                     o[1] + math.cos(ang) * larg / 2)
                a = (comp, larg / 2)
            return (self.ler(o, ang, a[0], a[1], z0, z1, dist, nivel + 1)
                    + self.ler(m, ang, a[0], a[1], z0, z1, dist, nivel + 1))
        return [self._modelo(p) for p in pts]


def escolher_nuvem():
    nuvens = list(FilteredElementCollector(doc).OfClass(PointCloudInstance))
    if not nuvens:
        raise Exception("Não há nenhuma nuvem de pontos neste modelo.")
    ids = set([i.ToString() for i in
               __revit__.ActiveUIDocument.Selection.GetElementIds()])
    marcadas = [n for n in nuvens if n.Id.ToString() in ids]
    if marcadas:
        return marcadas[0]
    if len(nuvens) == 1 or OPCOES is not None:
        return nuvens[0]
    d = dict([("{} (id {})".format(nome(n), n.Id), n) for n in nuvens])
    x = forms.SelectFromList.show(sorted(d), title="Que nuvem?")
    return d[x] if x else None


# ------------------------------------------------------------------- Níveis
def nivel_existente(z):
    n = [x for x in FilteredElementCollector(doc).OfClass(Level)
         if abs(x.ProjectElevation * PE - z) <= TOL_NIVEL]
    return min(n, key=lambda x: abs(x.ProjectElevation * PE - z)) if n \
        else None


def dar_nomes(pisos):
    """Piso 0 é o mais próximo da cota 0; sem teto por cima é cobertura."""
    com = [p for p in pisos if p["teto"] is not None]
    zero = min(com, key=lambda p: abs(p["z"])) if com else None
    k0 = com.index(zero) if com else 0
    for p in pisos:
        p["nivel"] = nivel_existente(p["z"])
        if p["nivel"] is not None:
            p["nome"] = nome(p["nivel"])
        elif p["teto"] is None:
            p["nome"] = "Cobertura" if com and p["z"] > com[-1]["z"] \
                else "Terreno"
        else:
            p["nome"] = "Piso {}".format(com.index(p) - k0)


def criar_niveis(pisos):
    usados = set([nome(n) for n in
                  FilteredElementCollector(doc).OfClass(Level)])
    plantas = [t for t in FilteredElementCollector(doc).OfClass(
        ViewFamilyType) if t.ViewFamily == ViewFamily.FloorPlan]
    n = 0
    for p in pisos:
        if p["nivel"] is not None:
            continue
        x = Level.Create(doc, p["z"] / PE)
        base, k = p["nome"], 1
        while p["nome"] in usados:
            k += 1
            p["nome"] = "{} ({})".format(base, k)
        usados.add(p["nome"])
        x.Name = p["nome"]
        p["nivel"] = x
        n += 1
        if plantas:
            ViewPlan.Create(doc, plantas[0].Id, x.Id)
    return n


# ------------------------------------------------------------------- Tipos
def camada_unica(tipo, esp, material):
    c = CompoundStructure.CreateSingleLayerCompoundStructure(
        MaterialFunctionAssignment.Structure, esp / PE, material)
    tipo.SetCompoundStructure(c)


def material_de(tipo):
    c = tipo.GetCompoundStructure()
    if c is not None and c.LayerCount:
        return c.GetMaterialId(c.GetFirstCoreLayerIndex())
    return ElementId.InvalidElementId


def tipo_parede(esp, exterior):
    """Tipo básico com a mesma espessura (1 cm) e função; senão, cria-o."""
    esp = round(esp, 2)
    funcao = WallFunction.Exterior if exterior else WallFunction.Interior
    basicos = [t for t in FilteredElementCollector(doc).OfClass(WallType)
               if t.Kind == WallKind.Basic]
    if not basicos:
        raise Exception("O projeto não tem tipos de parede básicos.")
    iguais = [t for t in basicos if t.Function == funcao
              and abs(t.Width * PE - esp) <= 0.0051]
    if iguais:
        return min(iguais, key=lambda t: abs(t.Width * PE - esp))
    novo = "NP_Parede_{}_{:.2f}".format("Ext" if exterior else "Int", esp)
    for t in basicos:
        if nome(t) == novo:
            return t
    base = min(basicos, key=lambda t: abs(t.Width * PE - esp))
    t = base.Duplicate(novo)
    camada_unica(t, esp, material_de(base))
    t.Function = funcao
    return t


def tipo_laje(esp):
    esp = round(esp, 2)
    tipos = [t for t in FilteredElementCollector(doc).OfClass(FloorType)
             if not t.IsFoundationSlab and t.GetCompoundStructure()
             is not None]
    if not tipos:
        raise Exception("O projeto não tem tipos de pavimento.")
    larg = lambda t: t.GetCompoundStructure().GetWidth() * PE
    base = min(tipos, key=lambda t: abs(larg(t) - esp))
    if abs(larg(base) - esp) <= 0.0051:
        return base
    t = base.Duplicate("NP_Laje_{:.2f}".format(esp))
    camada_unica(t, esp, material_de(base))
    return t


DIM = {"porta": (BuiltInCategory.OST_Doors, "Doors", "familia_porta",
                 [BuiltInParameter.DOOR_WIDTH,
                  BuiltInParameter.FAMILY_WIDTH_PARAM],
                 [BuiltInParameter.DOOR_HEIGHT,
                  BuiltInParameter.FAMILY_HEIGHT_PARAM]),
       "janela": (BuiltInCategory.OST_Windows, "Windows", "familia_janela",
                  [BuiltInParameter.WINDOW_WIDTH,
                   BuiltInParameter.FAMILY_WIDTH_PARAM],
                  [BuiltInParameter.WINDOW_HEIGHT,
                   BuiltInParameter.FAMILY_HEIGHT_PARAM])}


def escolher_familia(tipo):
    """Tipos da família a usar nas portas ou janelas; None se não houver."""
    cat, _, chave = DIM[tipo][:3]
    d = {}
    for s in FilteredElementCollector(doc).OfCategory(cat).OfClass(
            FamilySymbol):
        d.setdefault(s.FamilyName, []).append(s)
    if not d:
        return None
    if OPCOES is not None:
        return d.get(OPCOES.get(chave)) or d[sorted(d)[0]]
    if len(d) == 1:
        return list(d.values())[0]
    x = forms.SelectFromList.show(
        sorted(d), title="Família para as {}s".format(tipo),
        button_name="Usar esta")
    return d[x] if x else None


def dimensao(s, bips):
    for b in bips:
        p = s.get_Parameter(b)
        if p is not None and p.StorageType == StorageType.Double:
            return p
    return None


def tipo_vao(simbolos, tipo, larg, alt):
    """(tipo, acertou): com estas medidas, ou uma cópia com elas."""
    bl, ba = DIM[tipo][3:]

    def medidas(s):
        r = []
        for b in (bl, ba):
            p = dimensao(s, b)
            r.append(p.AsDouble() * PE if p is not None else 0.0)
        return r

    erro = lambda s: sum([abs(a - b) for a, b in zip(medidas(s),
                                                     (larg, alt))])
    base = min(simbolos, key=erro)
    if erro(base) > 0.011:
        pl, pa = dimensao(base, bl), dimensao(base, ba)
        if (pl is None or pa is None or pl.IsReadOnly or pa.IsReadOnly):
            return base, False
        novo = base.Duplicate("NP_{:.2f}x{:.2f}".format(larg, alt))
        dimensao(novo, bl).Set(larg / PE)
        dimensao(novo, ba).Set(alt / PE)
        simbolos.append(novo)
        base = novo
    if not base.IsActive:
        base.Activate()
        doc.Regenerate()
    return base, True


# --------------------------------------------------------------- Modelação
def por(e, bip, valor):
    p = e.get_Parameter(bip)
    if p is not None and not p.IsReadOnly:
        p.Set(valor)


def marcar(e):
    por(e, BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS, MARCA)


def anteriores():
    r = []
    for e in FilteredElementCollector(doc).WhereElementIsNotElementType():
        p = e.get_Parameter(BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS)
        if p is not None and p.AsString() == MARCA:
            r.append(e.Id)
    return r


def apagar(ids):
    for i in ids:
        # As portas já podem ter ido com a parede
        if doc.GetElement(i) is not None:
            doc.Delete(i)


def um_a_um(lista, funcao, falhas, texto):
    """Um elemento que falhe não estraga os outros."""
    n = 0
    for x in lista:
        s = SubTransaction(doc)
        s.Start()
        try:
            funcao(x)
            s.Commit()
            n += 1
        except Exception as erro:
            s.RollBack()
            falhas.append("{}: {}".format(texto(x), erro))
    return n


def anel(pol, z):
    c = CurveLoop()
    p = [xyz(q, z) for q in pol]
    for a, b in zip(p, p[1:] + p[:1]):
        c.Append(Line.CreateBound(a, b))
    r = List[CurveLoop]()
    r.Add(c)
    return r


def cota(p):
    """Cota do nível, que pode diferir uns cm da lida na nuvem."""
    return p["nivel"].ProjectElevation * PE


def criar_paredes(pisos, falhas):

    def uma(x):
        p, seguinte, w = x
        a, b = w["a"], w["b"]
        # O exterior da parede fica à esquerda do sentido do desenho
        if w["exterior"] and w["fora"] < 0:
            a, b = b, a
        z = cota(p)
        e = Wall.Create(
            doc, Line.CreateBound(xyz(a, z), xyz(b, z)),
            tipo_parede(w["esp"], w["exterior"]).Id, p["nivel"].Id,
            (p["teto"] - p["z"]) / PE, (p["z"] - z) / PE, False, False)
        if seguinte is not None:
            # Até à face de baixo da laje
            por(e, BuiltInParameter.WALL_HEIGHT_TYPE, seguinte["nivel"].Id)
            por(e, BuiltInParameter.WALL_TOP_OFFSET,
                (p["teto"] - cota(seguinte)) / PE)
        marcar(e)
        w["id"] = e.Id

    lista = []
    for p in pisos:
        if p.get("r"):
            cima = [q for q in pisos if q["z"] > p["z"]
                    and q["nivel"] is not None]
            lista += [(p, cima[0] if cima else None, w)
                      for w in p["r"]["paredes"]]
    return um_a_um(lista, uma, falhas, lambda x: "parede do {}".format(
        x[0]["nome"]))


def criar_pavimentos(pisos, falhas):

    def um(x):
        p, pol = x
        e = Floor.Create(doc, anel(pol, cota(p)), tipo_laje(p["laje"]).Id,
                         p["nivel"].Id)
        por(e, BuiltInParameter.FLOOR_HEIGHTABOVELEVEL_PARAM,
            (p["z"] - cota(p)) / PE)
        marcar(e)

    return um_a_um([(p, q) for p in pisos if p.get("r")
                    for q in p["r"]["pavimentos"]], um, falhas,
                   lambda x: "pavimento do {}".format(x[0]["nome"]))


def criar_tetos(pisos, falhas):

    def um(x):
        p, s = x
        e = Ceiling.Create(doc, anel(s["pol"], cota(p)),
                           ElementId.InvalidElementId, p["nivel"].Id)
        por(e, BuiltInParameter.CEILING_HEIGHTABOVELEVEL_PARAM,
            (s["teto"] - cota(p)) / PE)
        marcar(e)

    return um_a_um([(p, s) for p in pisos if p.get("r")
                    for s in p["r"]["salas"]], um, falhas,
                   lambda x: "teto do {}".format(x[0]["nome"]))


def criar_vaos(pisos, tipo, simbolos, duvidas, falhas):

    def um(x):
        p, w, v = x
        arred = lambda m: max(1, int(round(m / ARRED_VAO))) * ARRED_VAO
        s, certo = tipo_vao(simbolos, tipo, arred(v["larg"]),
                            arred(v["z1"] - v["z0"]))
        e = doc.Create.NewFamilyInstance(
            xyz(v["p"], p["z"] + v["z0"]), s, doc.GetElement(w["id"]),
            p["nivel"], StructuralType.NonStructural)
        por(e, BuiltInParameter.INSTANCE_SILL_HEIGHT_PARAM,
            (p["z"] + v["z0"] - cota(p)) / PE)
        marcar(e)
        if not certo:
            falhas.append("{} do {} ({:.2f}x{:.2f}): colocada, mas a família "
                          "não deixa mudar as medidas do tipo".format(
                              tipo, p["nome"], v["larg"], v["z1"] - v["z0"]))

    return um_a_um([(p, w, v) for p in pisos if p.get("r")
                    for w in p["r"]["paredes"] if w.get("id") is not None
                    for v in w["vaos"] if v["tipo"] == tipo
                    and (v["certo"] or duvidas)], um, falhas,
                   lambda x: "{} do {}".format(tipo, x[0]["nome"]))


# ---------------------------------------------------------------- Relatório
def relatorio(p):
    r = p["r"]
    print("\n{} | cota {:.2f} | pé-direito {:.2f} m | paredes a {:.1f}º do "
          "eixo X".format(p["nome"], p["z"], p["teto"] - p["z"],
                          math.degrees(r["angulo"])))
    if OPCOES is None:
        saida.print_html(nd.svg(r))
        print("Cinzento: parede com as duas faces lidas. Laranja: só uma "
              "face, espessura assumida. Verde: porta. Azul: janela. A "
              "tracejado: a confirmar. Vermelho: face solta, não modelada.")
    um = len([w for w in r["paredes"] if w["lados"] == 1])
    v = [x for w in r["paredes"] for x in w["vaos"]]
    conta = lambda t, c: len([x for x in v if x["tipo"] == t
                              and x["certo"] == c])
    print("{} paredes ({} com a espessura assumida), {} portas, {} janelas, "
          "{} vãos a confirmar, {} pavimentos, {} salas.".format(
              len(r["paredes"]), um, conta("porta", True),
              conta("janela", True), conta("porta", False)
              + conta("janela", False), len(r["pavimentos"]),
              len(r["salas"])))
    total = [x for x in v if x["tipo"] == "total"]
    if total:
        print("Vãos até ao teto, que não são modelados: {}.".format(", ".join(
            ["{:.2f} m".format(x["larg"]) for x in total])))
    tortos = [s for s in r["salas"] if s["plano"] < 0.7]
    if tortos:
        print("{} salas com teto inclinado ou a várias alturas: fica à "
              "altura mais frequente.".format(len(tortos)))


# ----------------------------------------------------------------- Principal
def perguntar_espessura():
    if OPCOES is not None:
        return OPCOES.get("esp_exterior", 0.30)
    x = forms.ask_for_string(
        default="0.30", title=__title__.replace("\n", " "),
        prompt="Espessura (m) das paredes lidas só por um lado, como as "
               "fachadas sem levantamento exterior:")
    if x is None:
        return None
    try:
        e = float(x.replace(",", "."))
    except ValueError:
        e = 0.0
    if not nd.PAREDE_MIN <= e <= 1.0:
        raise Exception("Espessura inválida: {}. Indicar em metros, por "
                        "exemplo 0.30.".format(x))
    return e


def detetar(barra=None):
    """Lista de pisos com o que foi detetado, ou None se for cancelado."""

    def avanca(texto, a, b):
        if barra is not None:
            barra.title = "Nuvem de pontos: " + texto
            barra.update_progress(a, b)

    inst = escolher_nuvem()
    if inst is None:
        return None
    esp = perguntar_espessura()
    if esp is None:
        return None
    avanca("a ler a nuvem", 0, 10)
    n = Nuvem(inst)
    dx, dy = n.hi[0] - n.lo[0], n.hi[1] - n.lo[1]
    if dx * dy > 2500:
        print("AVISO: zona de {:.0f} x {:.0f} m. Para ser mais rápido, ligar "
              "a Section Box numa vista 3D à volta do edifício e correr o "
              "botão com essa vista ativa.".format(dx, dy))
    avanca("níveis", 1, 10)
    pisos, fora = nd.niveis(n.ler(
        n.lo, 0.0, dx, dy, n.lo[2], n.hi[2], 0.05 if dx * dy < 2500 else 0.08))
    if not [p for p in pisos if p["teto"] is not None]:
        raise Exception("Não foi encontrado nenhum piso com teto.")
    dar_nomes(pisos)
    ant = None
    for p in pisos:
        e = p["z"] - ant if ant is not None else 0.0
        # Mais do que isto já inclui um teto falso
        p["laje"] = e if 0.12 <= e <= 0.45 else ESP_LAJE
        p["medida"] = p["laje"] == e
        ant = p["teto"]
    linhas = [("{} | {:+.2f} | {}{}".format(
        p["nome"], p["z"], "pé-direito {:.2f} m".format(p["teto"] - p["z"])
        if p["teto"] is not None else "sem teto por cima",
        " | já existe" if p["nivel"] is not None else ""), p) for p in pisos]
    print("NÍVEIS")
    for texto, p in linhas:
        print(texto + (" | laje {:.2f} m".format(p["laje"])
                       if p["medida"] else ""))
    if fora:
        print("Planos ignorados, por estarem a menos de 1,50 m de outro piso: "
              + ", ".join(["{:+.2f} ({:.0f} m2)".format(z, a)
                           for z, a in fora]))
    if OPCOES is None:
        class Linha(forms.TemplateListItem):
            @property
            def name(self):
                return self.item[0]
        x = forms.SelectFromList.show(
            [Linha(l, checked=True) for l in linhas], multiselect=True,
            title="Níveis encontrados", button_name="Analisar estes")
        if not x:
            return None
        escolhidos = [l[0] for l in x]
        pisos = [p for texto, p in linhas if texto in escolhidos]

    com = [p for p in pisos if p["teto"] is not None]
    for k, p in enumerate(com):
        p["r"] = nd.analisar_piso(
            n.ler, (n.lo[0], n.lo[1], n.hi[0], n.hi[1]), p["z"], p["teto"],
            esp, lambda texto: avanca("{}, {}".format(p["nome"], texto),
                                      2 + 8 * k // len(com), 10))
        relatorio(p)
    return pisos


def modelar(pisos, quais):
    falhas = []
    familias = {}
    for t in ("porta", "janela"):
        if t + "s" in quais:
            familias[t] = escolher_familia(t)
            if familias[t] is None:
                falhas.append("{}s: não há família carregada ou escolhida; "
                              "carregar uma e voltar a correr".format(t))
    velhos = anteriores()
    apaga = False
    if velhos:
        if OPCOES is not None:
            apaga = OPCOES.get("apagar", False)
        else:
            x = forms.alert(
                "Já há {} elementos criados por este botão. O que ajustaste "
                "neles perde-se se os apagares.".format(len(velhos)),
                title="Nuvem de Pontos",
                options=["Apagar e modelar de novo", "Manter e juntar",
                         "Cancelar"])
            if x not in ("Apagar e modelar de novo", "Manter e juntar"):
                return None
            apaga = x == "Apagar e modelar de novo"

    contas = []
    grupo = TransactionGroup(doc, "Modelar Nuvem de Pontos")
    grupo.Start()
    try:
        if apaga:
            esg.executar(doc, "Apagar anteriores", lambda: apagar(velhos))
        # Os outros elementos precisam sempre dos níveis
        contas.append(("níveis novos", esg.executar(
            doc, "Níveis", lambda: criar_niveis(pisos))))
        passos = [
            ("paredes", "paredes", lambda: criar_paredes(pisos, falhas)),
            ("pavimentos", "pavimentos",
             lambda: criar_pavimentos(pisos, falhas)),
            ("tetos", "tetos", lambda: criar_tetos(pisos, falhas))]
        for t in ("porta", "janela"):
            if familias.get(t):
                passos.append((t + "s", t + "s", lambda t=t: criar_vaos(
                    pisos, t, familias[t], "duvidas" in quais, falhas)))
        for chave, texto, f in passos:
            if chave not in quais:
                continue
            try:
                contas.append((texto, esg.executar(
                    doc, texto.capitalize(), f)))
            except Exception as erro:
                falhas.append("{}: nada criado. {}".format(texto, erro))
                if chave == "paredes":
                    for p in pisos:
                        for w in (p.get("r") or {}).get("paredes", []):
                            w["id"] = None
        # Um só Ctrl+Z desfaz tudo
        grupo.Assimilate()
    except:
        grupo.RollBack()
        raise
    return contas, falhas


def principal():

    if OPCOES is None:
        with forms.ProgressBar(title="Nuvem de pontos") as barra:
            pisos = detetar(barra)
    else:
        pisos = detetar()
    if not pisos:
        print("Cancelado: o modelo não foi alterado.")
        return

    if OPCOES is None:
        x = forms.SelectFromList.show(
            [c[0] for c in CATEGORIAS], multiselect=True,
            title="O que queres modelar?", button_name="Modelar")
        quais = [dict(CATEGORIAS)[c] for c in x or []]
    else:
        quais = OPCOES.get("modelar", [])
    if ("portas" in quais or "janelas" in quais) and "paredes" not in quais:
        print("As portas e janelas precisam das paredes: foram juntas.")
        quais.append("paredes")
    if not quais or quais == ["duvidas"]:
        print("\nSó deteção: o modelo não foi alterado.")
        return

    r = modelar(pisos, quais)
    if r is None:
        print("Cancelado: o modelo não foi alterado.")
        return
    contas, falhas = r
    print("\nCRIADO: " + ", ".join(["{} {}".format(n, t)
                                    for t, n in contas]) + ".")
    if falhas:
        print("\nPOR RESOLVER:")
        for f in falhas:
            print("- " + f)
    print("\nPara desfazer tudo: Ctrl+Z.")


try:
    principal()
except Exception as erro:
    if OPCOES is not None:
        raise
    print("ERRO: {}".format(erro))
    forms.alert("{}".format(erro), title="Nuvem de Pontos")
