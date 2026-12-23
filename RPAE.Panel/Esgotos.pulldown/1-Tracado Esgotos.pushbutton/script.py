# -*- coding: utf-8 -*-

__title__ = "1-Traçado Esgotos"
__doc__ = "Propõe o traçado e as cotas entre as caixas já colocadas e a última caixa, e desenha os eixos em linhas de modelo"
__author__ = "Joao Ferreira, OE nº 86233"

# ============================================================
# O projetista coloca as caixas. O script liga-as à última,
# calcula as cotas e liga cada aparelho do piso mais baixo e cada
# tubo de queda à caixa mais próxima.
#
# Só desenha linhas. Não cria tubos nem altera caixas.
# ============================================================

import os
import sys

raiz_tab = os.path.abspath(os.path.join(
    os.path.dirname(__file__), "..", "..", ".."))

if raiz_tab not in sys.path:
    sys.path.insert(0, raiz_tab)

from Autodesk.Revit.DB import *

import esgotos as esg
import rpae_esgotos as regras

CONFIRMAR = globals().get("CONFIRMAR", True)

# As linhas com este estilo são apagadas e refeitas a cada execução
ESTILO = "ESG_Tracado"

uidoc = __revit__.ActiveUIDocument
doc = uidoc.Document


# ============================================================
# ÚLTIMA CAIXA
# ============================================================

def escolher_ultima():

    escolhidos = [doc.GetElement(i) for i in uidoc.Selection.GetElementIds()]
    escolhidos = [e for e in escolhidos if esg.e_caixa(e)]

    if len(escolhidos) == 1:
        return escolhidos[0]

    from Autodesk.Revit.UI.Selection import ObjectType

    try:
        ref = uidoc.Selection.PickObject(
            ObjectType.Element, "Escolher a última caixa de visita")
    except:
        return None

    return doc.GetElement(ref.ElementId)


def metros(p):

    return (p.X * esg.PE, p.Y * esg.PE)


# ============================================================
# PONTOS A LIGAR ÀS CAIXAS
# ============================================================

def pontos_a_ligar():

    """Lista de (nome, (x, y)) e número de aparelhos dos outros pisos."""

    lista = []
    aparelhos = esg.obter_aparelhos(doc)

    def cota_piso(a):
        nivel = doc.GetElement(a.LevelId)
        return nivel.Elevation if nivel is not None else None

    cotas = [c for c in [cota_piso(a) for a in aparelhos] if c is not None]
    outros = 0

    for a in aparelhos:
        cota = cota_piso(a)
        if cota is not None and cota > min(cotas) + 0.01:
            outros += 1
            continue
        lista.append((
            "{} {}".format(esg.nome_familia(a), a.Id),
            metros(esg.conector_esgoto(a).Origin)))

    # Tubos de queda: um ponto por prumada, na ponta mais baixa
    prumadas = []

    for t in esg.tubos_esgoto(doc):
        if esg.tipo_tubo(t) != "TQ":
            continue
        ponta = min([c.Origin for c in esg.conectores(t)],
                    key=lambda p: p.Z)
        prumadas.append((ponta.Z, metros(ponta), t.Id))

    usados = []

    for z, ponto, tubo_id in sorted(prumadas, key=lambda p: p[0]):
        if [u for u in usados if regras.distancia(u, ponto) < 0.10]:
            continue
        usados.append(ponto)
        lista.append(("Tubo de queda {}".format(tubo_id), ponto))

    return lista, outros


# ============================================================
# DESENHAR
# ============================================================

def desenhar(linhas):

    categorias = doc.Settings.Categories
    cat_linhas = categorias.get_Item(BuiltInCategory.OST_Lines)
    estilo = None

    for sub in cat_linhas.SubCategories:
        if sub.Name == ESTILO:
            estilo = sub

    if estilo is None:
        estilo = categorias.NewSubcategory(cat_linhas, ESTILO)
        estilo.LineColor = Color(200, 80, 0)

    antigas = [
        c.Id for c in FilteredElementCollector(doc).OfClass(CurveElement)
        if isinstance(c, ModelCurve) and c.LineStyle.Name == ESTILO]

    for i in antigas:
        doc.Delete(i)

    grafico = estilo.GetGraphicsStyle(GraphicsStyleType.Projection)

    for a, b in linhas:
        p = XYZ(*[v / esg.PE for v in a])
        q = XYZ(*[v / esg.PE for v in b])
        normal = (q - p).CrossProduct(XYZ.BasisZ).Normalize()
        plano = SketchPlane.Create(
            doc, Plane.CreateByNormalAndOrigin(normal, p))
        curva = doc.Create.NewModelCurve(Line.CreateBound(p, q), plano)
        curva.LineStyle = grafico


# ============================================================
# EXECUÇÃO
# ============================================================

def principal():

    ultima = escolher_ultima()

    if ultima is None:
        print("Cancelado: não foi escolhida a última caixa.")
        return

    if not esg.e_caixa(ultima):
        raise Exception(
            "O elemento escolhido não é uma caixa. As famílias aceites "
            "estão em NOMES_CAIXA, no esgotos.py.")

    caixas = dict([(c.Id, c) for c in esg.obter_caixas(doc)])
    pontos = dict([(i, metros(caixas[i].Location.Point)) for i in caixas])
    tampas = dict([(i, caixas[i].Location.Point.Z * esg.PE) for i in caixas])

    raiz = ultima.Id
    soleira = tampas[raiz] - esg.altura_caixa(doc, ultima)

    pai, ordem = regras.ligar_caixas(pontos, raiz)
    cotas = regras.cotas_caixas(pontos, tampas, pai, ordem, soleira)

    numero = dict([(c, "C{}".format(n)) for n, c in enumerate(ordem)])
    linhas = []
    n_avisos = 0

    print("CAIXAS (C0 é a última; cotas do modelo, em metros)")
    print("Assume que o ponto de inserção da caixa está na tampa.")

    for c in ordem:
        d = cotas[c]
        texto = "{} (id {}) | tampa {:.2f} | soleira {:.2f} | altura {:.2f}".format(
            numero[c], c, tampas[c], d["soleira"], d["altura"])

        if pai[c] is not None:
            texto += " | para {} | L {:.2f} m".format(
                numero[pai[c]], d["comprimento"])
            if d["inclinacao"] is not None:
                texto += " | i {:.1f}%".format(d["inclinacao"] * 100)
            if d["comprimento"] > 0.05:
                linhas.append((
                    pontos[c] + (d["soleira"],),
                    pontos[pai[c]] + (cotas[pai[c]]["soleira"],)))

        if 0 < d["altura"] <= 1.0:
            texto += " | planta mín. {:.2f} m".format(0.8 * d["altura"])

        for aviso in regras.avisos_caixa(d):
            texto += " | AVISO: " + aviso
            n_avisos += 1

        print(texto)

    print("")
    print("LIGAÇÕES À CAIXA MAIS PRÓXIMA")

    ligar, outros = pontos_a_ligar()

    for nome, p in ligar:
        c = min(ordem, key=lambda i: regras.distancia(p, pontos[i]))
        comp = regras.distancia(p, pontos[c])
        print("{} -> {} | {:.2f} m".format(nome, numero[c], comp))
        if comp > 0.05:
            base = cotas[c]["soleira"]
            linhas.append((
                p + (base + regras.INCLINACAO * comp,),
                pontos[c] + (base,)))

    if outros:
        print("{} aparelhos dos pisos de cima não foram ligados: vão pelos "
              "tubos de queda.".format(outros))

    mensagem = "{} caixas, {} ligações, {} avisos.".format(
        len(ordem), len(ligar), n_avisos)

    print("")
    print(mensagem)

    if not linhas:
        print("Não há eixos para desenhar.")
        return

    if CONFIRMAR:
        from pyrevit import forms
        if not forms.alert(
                mensagem + "\n\nA lista está na janela de resultados. "
                "Desenhar os eixos em linhas de modelo? As linhas do "
                "traçado anterior são substituídas.",
                title=__title__, yes=True, no=True):
            print("Cancelado: o modelo não foi alterado.")
            return

    esg.executar(doc, "Traçado Esgotos", lambda: desenhar(linhas))
    print("{} eixos desenhados, com o estilo {}.".format(
        len(linhas), ESTILO))


principal()
