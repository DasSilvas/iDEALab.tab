# -*- coding: utf-8 -*-

__title__ = "1-Traçado Esgotos"
__doc__ = "Liga as caixas à última, com cotas, e traça os ramais de cada compartimento até ao tubo de queda ou à caixa. Desenha os eixos em linhas de modelo"
__author__ = "Joao Ferreira, OE nº 86233"

# ============================================================
# O projetista coloca as caixas. O script liga-as à última,
# calcula as cotas e traça os ramais:
#
# - piso mais baixo: até à caixa mais próxima
# - outros pisos: até ao tubo de queda mais próximo
# - por compartimento, um ramal para as águas de sabão e outro só
#   para as sanitas, com ligações a 45°
#
# As caixas e os tubos de queda são colocados pelo projetista.
#
# Só desenha linhas. Não cria tubos nem altera caixas.
# ============================================================

import os
import sys

raiz_tab = os.path.abspath(os.path.join(
    os.path.dirname(__file__), "..", "..", ".."))

if raiz_tab not in sys.path:
    sys.path.insert(0, raiz_tab)

import math

from Autodesk.Revit.DB import *

import esgotos as esg
import rpae
import rpae_esgotos as regras

CONFIRMAR = globals().get("CONFIRMAR", True)

# As linhas com este estilo são apagadas e refeitas a cada execução
ESTILO = "ESG_Tracado"

# Pisos de cima: cota do ramal no tubo de queda, abaixo do piso (m)
TETO_FALSO = 0.40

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
# TUBOS DE QUEDA E APARELHOS
# ============================================================

def tubos_de_queda():

    """{id: (ponto, nome)}: um por prumada, no tubo mais baixo."""

    prumadas = []

    for t in esg.tubos_esgoto(doc):
        if esg.tipo_tubo(t) != "TQ":
            continue
        ponta = min([c.Origin for c in esg.conectores(t)],
                    key=lambda p: p.Z)
        prumadas.append((ponta.Z, metros(ponta), t))

    r = {}

    for z, ponto, tubo in sorted(prumadas, key=lambda p: p[0]):
        if not [i for i in r if regras.distancia(r[i][0], ponto) < 0.10]:
            r[tubo.Id] = (ponto, "TQ {} (id {})".format(
                esg.troco(tubo), tubo.Id))

    return r


def mais_perto(ponto, alvos):

    return min(alvos, key=lambda i: regras.distancia(ponto, alvos[i]))


def caixa_do_tubo_de_queda(ponto, caixas, saidas):

    """
    (caixa, ângulo certo?). A mais próxima onde o tubo entra pela metade de
    trás, desde que não fique mais de 3 m além da mais próxima de todas.
    """

    perto = mais_perto(ponto, caixas)
    limite = regras.distancia(ponto, caixas[perto]) + 3.0

    boas = dict([
        (c, caixas[c]) for c in caixas
        if regras.distancia(ponto, caixas[c]) <= limite
        and regras.entra_bem(caixas[c], ponto, saidas[c])])

    if boas:
        return mais_perto(ponto, boas), True

    return perto, False


def ler_aparelhos(caixas, quedas, avisos):

    """
    {piso: {id: dados}}. O piso é None no mais baixo (liga às caixas) e a
    cota, em metros, nos outros (liga aos tubos de queda).
    """

    lidos = []

    for a in esg.obter_aparelhos(doc):
        nivel = doc.GetElement(a.LevelId)
        cota = nivel.Elevation * esg.PE if nivel is not None else 0.0
        lidos.append((a, round(cota, 3)))

    baixo = min([cota for a, cota in lidos] or [0.0])
    pontos_tq = dict([(i, quedas[i][0]) for i in quedas])
    pisos = {}
    sem_queda = 0

    for a, cota in lidos:

        piso = None if cota <= baixo + 0.01 else cota

        if piso is not None and not quedas:
            sem_queda += 1
            continue

        ponto = metros(esg.conector_esgoto(a).Origin)
        nome = esg.nome_completo(a)
        q = regras.caudal_aparelho(nome)

        if q is None:
            avisos.append("aparelho não reconhecido, sem caudal nem DN: "
                          "{} (id {})".format(nome, a.Id))

        try:
            mao = a.HandOrientation
            angulo = math.atan2(mao.Y, mao.X) % (math.pi / 2)
        except:
            angulo = 0.0

        pisos.setdefault(piso, {})[a.Id] = {
            "ponto": ponto, "nome": nome, "q": q or 0, "angulo": angulo,
            "sanita": regras.e_sanita(nome), "sala": esg.sala(a),
            "simultaneo": esg.uso_simultaneo(a) is True,
            "destino": mais_perto(ponto, caixas if piso is None
                                  else pontos_tq)}

    if sem_queda:
        avisos.append("{} aparelhos dos pisos de cima não foram traçados: "
                      "não há tubos de queda no modelo".format(sem_queda))

    return pisos


# ============================================================
# RAMAIS
# ============================================================

def dn_individual(a):

    minimo = regras.dn_min_ramal(a["nome"])

    if minimo is None or not regras.RAMAL_MEIA_SECCAO:
        return minimo

    return max(minimo, rpae.d_pvc(rpae.d_rni(
        a["q"], inclinacao=regras.INCLINACAO, rugosidade=100)))


def q_calculo(aparelhos):

    """Caudal de cálculo de uma lista de aparelhos."""

    sim = [a["q"] for a in aparelhos if a["simultaneo"]]

    return regras.caudal_calculo(
        sum([a["q"] for a in aparelhos]), len(aparelhos), len(sim), sum(sim))


def subir(linha, base, cota):

    """
    Segmentos 3D da linha, a subir para montante com a inclinação.
    base: distância do fim da linha ao destino; cota: a do destino.
    """

    r = []
    resto = base + regras.comprimento(linha)

    for n in range(len(linha) - 1):
        a, b = linha[n], linha[n + 1]
        d = regras.distancia(a, b)
        if d > 0.02:
            r.append((a + (cota + regras.INCLINACAO * resto,),
                      b + (cota + regras.INCLINACAO * (resto - d),)))
        resto -= d

    return r


def linhas_do_ramal(r, cota):

    # Distância ao destino de cada ponto já traçado, de jusante para montante
    feitos = []

    def ate_destino(ponto):
        for p, d in feitos:
            if regras.distancia(p, ponto) < 0.001:
                return d
        return 0.0

    linhas = []

    for t in reversed(r["trocos"]):
        base = ate_destino(t["linha"][-1])
        feitos.append((t["linha"][0], base + regras.comprimento(t["linha"])))
        linhas += subir(t["linha"], base, cota)

    for linha in r["individuais"].values():
        linhas += subir(linha, ate_destino(linha[-1]), cota)

    return linhas


def escrever_ramal(grupo, r, aparelhos, titulo):

    print("")
    print(titulo)

    dn = dict([(i, dn_individual(aparelhos[i])) for i in grupo["ids"]])

    for i in grupo["ids"]:
        print("  {} (id {}) | {} l/min | {}".format(
            aparelhos[i]["nome"], i, aparelhos[i]["q"],
            "DN{}".format(dn[i]) if dn[i] else "DN por definir"))

    anterior, ids_anteriores = 0, []

    for t in r["trocos"]:

        q = sum([aparelhos[i]["q"] for i in t["ids"]])

        if len(t["ids"]) < 2 or q <= 0:
            continue

        # Mesmo critério do botão 2: RNI calculados a 1%
        opcoes = [rpae.d_pvc(rpae.d_rni(
            q_calculo([aparelhos[i] for i in t["ids"]]), rugosidade=100))]
        opcoes += [dn[i] or 0 for i in t["ids"]]

        if set(ids_anteriores) & set(t["ids"]):
            opcoes.append(anterior)

        anterior, ids_anteriores = max(opcoes), t["ids"]

        print("  RNI com {} aparelhos | {} l/min | {:.2f} m | DN{}".format(
            len(t["ids"]), q, regras.comprimento(t["linha"]), anterior))


def tracar_ramais(pisos, caixas, saidas, quedas, coletores, avisos):

    """
    caixas: {id: (ponto, nome, soleira)}; saidas: {id: vetor da saída}
    coletores: linhas em planta
    """

    linhas = []

    for piso in sorted(pisos, key=lambda p: -1e9 if p is None else p):

        aparelhos = pisos[piso]
        alvos = caixas if piso is None else quedas

        ramais = regras.tracar_piso(
            aparelhos,
            dict([(i, alvos[i][0]) for i in alvos]),
            coletores if piso is None else [],
            saidas if piso is None else None)

        for g, r in ramais:

            nome = alvos[g["destino"]][1]

            # O grupo pode ter ido para outro destino que não o mais próximo
            for i in g["ids"]:
                aparelhos[i]["destino"] = g["destino"]

            if piso is None:
                cota = caixas[g["destino"]][2]
            else:
                cota = piso - TETO_FALSO

            titulo = "{} -> {}{}".format(
                "SANITAS" if g["sanitas"] else "ÁGUAS DE SABÃO", nome,
                "" if piso is None else " | piso {:.2f}".format(piso))

            escrever_ramal(g, r, aparelhos, titulo)
            linhas += linhas_do_ramal(r, cota)

            if r["conflitos"]:
                avisos.append("{}: há ramais que se cruzam ou encostam, "
                              "rever à mão".format(titulo))

            if r["angulos"]:
                avisos.append("{}: chega à caixa com menos de 90° para a "
                              "saída, mudar a caixa ou o ramal".format(titulo))

    return linhas


def escrever_tubos_de_queda(quedas, caixa_tq, caixas, pontos, numero, pisos,
                            avisos):

    """Diâmetro, taxa de ocupação e distância à caixa."""

    if not quedas:
        return

    print("")
    print("TUBOS DE QUEDA: diâmetro, ocupação e distância à face da caixa")

    for i in quedas:

        ponto, nome = quedas[i]
        c = caixa_tq[i]
        seus = [a for p in pisos if p is not None
                for a in pisos[p].values() if a["destino"] == i]
        q = q_calculo(seus)

        if q <= 0:
            avisos.append("{} sem aparelhos ligados".format(nome))
            continue

        dn = rpae.d_pvc(regras.d_cal_tq(q), "tq")
        taxa = regras.taxa_ocupacao(q, regras.D_INTERIOR[dn])
        dist = regras.distancia_a_face(ponto, pontos[c],
                                       *esg.meia_largura(caixas[c]))
        limite = regras.DIST_TQ_CAIXA * dn / 1000.0

        print("{} | {} l/min, {:.0f} de cálculo | DN{} | ocupação {:.1f}% "
              "(máximo {:.1f}%) | {:.2f} m até {} (máximo {:.2f})".format(
                  nome, sum([a["q"] for a in seus]), q, dn, taxa * 100,
                  regras.taxa_maxima(dn) * 100, dist, numero[c], limite))

        if dist > limite + 0.005:
            texto = "{} a {:.2f} m de {}, máximo {:.2f} (10 x DN). ".format(
                nome, dist, numero[c], limite)
            if dn < 125 and dist <= 1.25 + 0.005:
                texto += "Em DN125 já cumpre"
            else:
                texto += ("Aproximar a caixa ou o tubo de queda, ou pôr "
                          "ventilação secundária")
            avisos.append(texto)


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

    # Só se sabe para onde sai a última caixa se o tubo já existir
    saida_raiz = esg.direcao_saida(doc, ultima)

    pai, ordem = regras.ligar_caixas(pontos, raiz, saida_raiz)
    saidas = regras.saidas_caixas(pontos, pai, saida_raiz)
    cotas = regras.cotas_caixas(pontos, tampas, pai, ordem, soleira)

    # Numeração de montante para jusante; a última caixa tem o maior número
    ordem = regras.numerar_caixas(pontos, pai, raiz)
    numero = dict([(c, "C{}".format(n + 1)) for n, c in enumerate(ordem)])
    linhas = []
    n_avisos = 0

    print("CAIXAS, de montante para jusante ({} é a última; cotas do modelo, "
          "em metros)".format(numero[raiz]))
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

        problemas = regras.avisos_caixa(d)

        if pai[c] is not None and not regras.entra_bem(
                pontos[pai[c]], pontos[c], saidas[pai[c]]):
            problemas.append("entra em {} com menos de 90° para a "
                             "saída".format(numero[pai[c]]))

        for aviso in problemas:
            texto += " | AVISO: " + aviso
            n_avisos += 1

        print(texto)

    avisos = []
    quedas = tubos_de_queda()
    caixa_tq = {}

    if quedas:
        print("")
        print("TUBOS DE QUEDA")

    for i in quedas:
        ponto, nome = quedas[i]
        c, angulo_certo = caixa_do_tubo_de_queda(ponto, pontos, saidas)
        caixa_tq[i] = c
        print("{} -> {}".format(nome, numero[c]))
        linhas += subir([ponto, pontos[c]], 0.0, cotas[c]["soleira"])

        if not angulo_certo:
            avisos.append("{} chega a {} com menos de 90° para a saída, mudar "
                          "a caixa".format(nome, numero[c]))

    # Até aqui só há coletores: os ramais enterrados desviam-se deles
    coletores = [[a[:2], b[:2]] for a, b in linhas]

    pisos = ler_aparelhos(pontos, quedas, avisos)
    linhas += tracar_ramais(
        pisos,
        dict([(c, (pontos[c], numero[c], cotas[c]["soleira"]))
              for c in ordem]),
        saidas, quedas, coletores, avisos)

    escrever_tubos_de_queda(quedas, caixa_tq, caixas, pontos, numero, pisos,
                            avisos)

    if saida_raiz is None:
        print("")
        print("Em {} não foi verificado o ângulo de 90°: a última caixa ainda "
              "não tem tubo de saída.".format(numero[raiz]))

    for nome in esg.balnearios_por_decidir(esg.obter_aparelhos(doc)):
        avisos.append("{}: calculado como habitação. Se os aparelhos forem "
                      "usados ao mesmo tempo, ligar o parâmetro {}".format(
                          nome, esg.PARAM_SIMULTANEO))

    lidos = [a for p in pisos.values() for a in p.values()]

    if [a for a in lidos if a["sala"] is None]:
        avisos.append("há aparelhos sem Room nem Space: foram agrupados pela "
                      "distância, confirmar os compartimentos")

    print("")

    if [a for p in pisos if p is not None for a in pisos[p].values()]:
        print("Nos tubos de queda, ligar sanitas e águas de sabão a alturas "
              "diferentes, ou com forquilha até 45° (art. 218.º).")

    for a in avisos:
        print("AVISO: " + a)

    mensagem = "{} caixas, {} tubos de queda, {} aparelhos, {} avisos.".format(
        len(ordem), len(quedas), len(lidos), n_avisos + len(avisos))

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
