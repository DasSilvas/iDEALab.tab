# -*- coding: utf-8 -*-

__title__ = "1-Traçado Esgotos"
__doc__ = "A partir dos aparelhos e da caixa de ramal, propõe tubos de queda, caixas e coletores. Mostra primeiro, cria depois de confirmar"
__author__ = "Joao Ferreira, OE nº 86233"

# ============================================================
# O projetista coloca só a última caixa, com o parâmetro
# "Caixa de Ramal" ligado. As caixas e os tubos de queda que já
# existirem ficam onde estão: o script propõe o que falta.
#
# Cria: caixas, tubos de queda e coletores, com
#   caixas ........... Mark ED.01, cotas de topo e de fundo
#   coletores ........ Troço ED.01 (da caixa de onde saem), Colector
#   tubos de queda ... Mark e Troço TQ.01, Tubo de Queda, até à caixa
#   ramais ........... Troço RNI.01 e RNI nos não individuais
# Um ramal que o Revit não consiga montar fica em linhas, com aviso.
# "Caixa Publica" é a da rua: só recebe o tubo da caixa de ramal.
# ============================================================

import os
import sys

raiz_tab = os.path.abspath(os.path.join(
    os.path.dirname(__file__), "..", "..", ".."))

if raiz_tab not in sys.path:
    sys.path.insert(0, raiz_tab)

import math

from Autodesk.Revit.DB import *
from Autodesk.Revit.DB.Plumbing import Pipe
from Autodesk.Revit.DB.Structure import StructuralType

import esgotos as esg
import esgotos_arq as arq
import esgotos_criar as criador
import rpae
import rpae_esgotos as regras
import rpae_proposta as proposta

ESTILO = "ESG_Tracado"       # linhas apagadas e refeitas a cada execução
TETO_FALSO = 0.32            # cota do ramal no tubo de queda, abaixo do piso
ENTRE_RAMAIS = 0.34          # desnível entre ramais no mesmo tubo de queda
EIXO_CAIXA = 0.07            # do fundo da caixa ao eixo dos tubos
ACIMA_COBERTURA = 0.60       # tubo de queda acima da última laje (m)
LAJE = 0.30                  # laje térrea: o tubo enterrado passa por baixo
DN_COLETOR = 125
DN_TQ = 110

# Pelo MCP: MODO "ver", "marcas" ou "criar", em vez da janela.
# CAIXA_TESTE: (x, y, tampa, altura, saída) simula a caixa de ramal, só a ver
MODO = globals().get("MODO")
TESTE = globals().get("CAIXA_TESTE")

uidoc = __revit__.ActiveUIDocument
doc = uidoc.Document
PE = esg.PE
avisos = []
lido = {}        # arquitetura e terreno, para não ler duas vezes


def ponto_xyz(p, z):
    return XYZ(p[0] / PE, p[1] / PE, z / PE)


def metros(p):
    return (p.X * PE, p.Y * PE)


# ============================================================
# LER
# ============================================================

def escolher_final(caixas):

    finais = esg.caixas_finais(caixas)

    if len(finais) == 1:
        return finais[0]

    if len(finais) > 1:
        raise Exception("Há {} caixas com {} ligado. Só pode haver "
                        "uma.".format(len(finais), esg.PARAM_FINAL))

    raise Exception("Falta a última caixa: colocar uma caixa e ligar o "
                    "parâmetro {}.".format(esg.PARAM_FINAL))


def saida_da_caixa(caixa):

    """Para onde sai a caixa: o tubo de saída ou, sem ele, o conector."""

    v = esg.direcao_saida(doc, caixa)

    if v is None:
        for c in esg.conectores(caixa):
            z = c.CoordinateSystem.BasisZ
            return (z.X, z.Y)

    return v


def ler_quedas(tubos):

    """
    Prumadas já no modelo: {id do tubo mais baixo: dict(ponto, marca,
    tubos)}. Conta o que tem Tubo de Queda ligado e qualquer tubo
    vertical com mais de 2 m; depois, tudo o que estiver na mesma vertical.
    """

    verticais = [(metros(esg.conectores(t)[0].Origin), t)
                 for t in tubos if esg.vertical(t)]
    prumadas = []

    for p, t in verticais:
        comp = t.get_Parameter(
            BuiltInParameter.CURVE_ELEM_LENGTH).AsDouble() * PE
        if ((esg.tipo_tubo(t) == "TQ" or comp > 2.0)
                and not [q for q in prumadas
                         if regras.distancia(q, p) < 0.10]):
            prumadas.append(p)

    r = {}

    for p in prumadas:
        meus = sorted([t for q, t in verticais
                       if regras.distancia(p, q) < 0.10],
                      key=lambda t: min([c.Origin.Z
                                         for c in esg.conectores(t)]))
        marcas = [m for m in [t.get_Parameter(
            BuiltInParameter.ALL_MODEL_MARK).AsString() for t in meus] if m]
        r[str(meus[0].Id)] = {"ponto": p, "tubos": meus,
                              "marca": marcas[0] if marcas else ""}

    return r


def ler_aparelhos(casa):

    lidos = {}

    for a in esg.obter_aparelhos(doc):

        nome = esg.nome_completo(a)
        q = regras.caudal_aparelho(nome)
        cota = a.Location.Point.Z * PE
        nivel = doc.GetElement(a.LevelId)

        if nivel is not None:
            cota = nivel.Elevation * PE

        c = esg.conector_esgoto(a)
        ponto = metros(c.Origin)
        s = proposta.compartimento(ponto, casa.no_piso(cota))
        esg.NOMES_SALAS[a.Id.ToString()] = s["nome"] if s else ""
        # Conector horizontal: o tubo entra na parede e só depois desce
        v = c.CoordinateSystem.BasisZ
        toco = None
        if abs(v.Z) < 0.5:
            toco = ponto + (c.Origin.Z * PE,)
            # Do conector à descida: o espaço que a curva precisa
            avanco = 0.04 + 0.0015 * dn_individual(
                {"dn": esg.dn_conector(a) or 50, "q": q or 0})
            ponto = (ponto[0] + v.X * avanco, ponto[1] + v.Y * avanco)

        if q is None:
            avisos.append("aparelho não reconhecido, sem caudal: {} "
                          "(id {})".format(nome, a.Id))

        try:
            mao = a.HandOrientation
            angulo = math.atan2(mao.Y, mao.X) % (math.pi / 2)
        except:
            angulo = 0.0

        lidos[a.Id.ToString()] = {
            "e": a, "ponto": ponto, "cota": round(cota, 3),
            "nome": a.Name, "q": q or 0, "conector": c, "toco": toco,
            "zc": c.Origin.Z * PE, "angulo": angulo,
            "dn": esg.dn_conector(a) or regras.dn_min_ramal(nome) or 0,
            "sanita": regras.e_sanita(nome),
            "sala": s["id"] if s else None,
            "simultaneo": esg.uso_simultaneo(a) is True}

    return lidos


# ============================================================
# PROPOR
# ============================================================

def dn_individual(a):

    if not regras.RAMAL_MEIA_SECCAO:
        return a["dn"]

    return max(a["dn"], rpae.d_pvc(rpae.d_rni(
        a["q"], inclinacao=regras.INCLINACAO, rugosidade=100)))


def q_calculo(lista):

    sim = [a["q"] for a in lista if a["simultaneo"]]

    return regras.caudal_calculo(
        sum([a["q"] for a in lista]), len(lista), len(sim), sum(sim))


def propor(altura_nova=None):

    """altura_nova: altura a dar à caixa de ramal, em vez da que tem."""

    if "casa" not in lido:
        lido["casa"] = arq.Arquitetura(doc)
    casa = lido["casa"]
    todos = ler_aparelhos(casa)

    if not todos:
        raise Exception("Não há aparelhos com conector de esgoto.")

    if not casa.salas:
        raise Exception("Não há Rooms no modelo nem nos links carregados.")

    piso0 = min([a["cota"] for a in todos.values()])
    baixo = dict([(i, todos[i]) for i in todos
                  if todos[i]["cota"] <= piso0 + 0.01])
    cima = dict([(i, todos[i]) for i in todos if i not in baixo])
    cotas_cima = sorted(set([a["cota"] for a in cima.values()]))
    salas0 = casa.no_piso(piso0)
    fachadas, muros = casa.paredes_da_casa(salas0, piso0)

    # Caixas já no modelo
    todas = esg.obter_caixas(doc)
    publicas = esg.caixas_publicas(todas)
    publica = publicas[0] if publicas else None

    if len(publicas) > 1:
        raise Exception("Há {} caixas com {} ligado (ids {}). Só pode haver "
                        "uma; a do lote leva {}.".format(
                            len(publicas), esg.PARAM_PUBLICA,
                            ", ".join([str(c.Id) for c in publicas]),
                            esg.PARAM_FINAL))

    elementos = dict([(str(c.Id), c) for c in todas
                      if not publica or c.Id != publica.Id])
    fixas = dict([(i, metros(elementos[i].Location.Point))
                  for i in elementos])
    tampas = dict([(i, elementos[i].Location.Point.Z * PE)
                   for i in elementos])

    if TESTE:
        x, y, tampa, altura, saida_final = TESTE
        final = "TESTE"
        fixas[final], tampas[final] = (x, y), tampa
    else:
        e = escolher_final(list(elementos.values()))
        final = str(e.Id)
        altura = altura_nova or esg.altura_caixa(doc, e)
        saida_final = saida_da_caixa(e)

        if publica:
            a, b = metros(e.Location.Point), metros(publica.Location.Point)
            saida_final = (b[0] - a[0], b[1] - a[1])

    # Tubos de queda
    quedas = ler_quedas(esg.tubos_esgoto(doc))
    novas, falhas = proposta.propor_quedas(
        cima, [q["ponto"] for q in quedas.values()],
        [fachadas] + [casa.paredes_da_casa(casa.no_piso(c), c)[0]
                      for c in cotas_cima], casa.vaos,
        [salas0] + [casa.no_piso(c) for c in cotas_cima],
        [a["ponto"] for a in baixo.values()])

    for n, q in enumerate(novas):
        quedas["Q{}".format(n + 1)] = {
            "ponto": q["ponto"], "tubos": [], "marca": "",
            "sala": q["sala"], "canto": q["canto"]}

    for zona in falhas:
        avisos.append("sem sítio para o tubo de queda de: {}. Colocar à "
                      "mão".format(", ".join(
                          [cima[i]["nome"] for i in zona])))

    # Caixas
    if "terreno" not in lido:
        lido["terreno"] = proposta.Terreno(salas0, muros, proposta.MEIA_NOVA)
    terreno = lido["terreno"]
    limite = regras.DIST_TQ_CAIXA * DN_TQ / 1000.0
    # Percurso possível com a altura da caixa de ramal, para os ramais
    # ainda passarem por baixo da laje
    alcance = ((piso0 - LAJE - DN_COLETOR / 1000.0 - proposta.SOB_LAJE
                - regras.PASSO_ALTURA) - (tampas[final] - altura)
               ) / (regras.INCLINACAO * 1.1)
    pontos = proposta.propor_caixas(
        fixas, final, saida_final,
        [(q["ponto"], limite) for q in quedas.values()],
        [a["ponto"] for a in baixo.values()], terreno, alcance)

    pai, ordem, saidas, custo = proposta.ligar(
        pontos, final, saida_final, terreno)

    for c in pontos:
        if c not in tampas:
            z = casa.tampa(pontos[c], piso0)
            if z is None:
                z = tampas[final]
                avisos.append("sem terreno numa caixa proposta: usada a "
                              "cota da caixa de ramal")
            tampas[c] = z

    cotas = regras.cotas_caixas(pontos, tampas, pai, ordem,
                                tampas[final] - altura)
    numeros = regras.numerar_caixas(pontos, pai, final)
    marca = dict([(c, proposta.marca("ED", n + 1))
                  for n, c in enumerate(numeros)])

    # Destino de cada tubo de queda e de cada aparelho do piso térreo
    for q in quedas.values():
        q["caixa"] = proposta.destino(
            q["ponto"], limite, pontos, saidas)[1]
        topo = casa.topo(q["ponto"])
        q["topo"] = (topo if topo else max(cotas_cima or [piso0]) + 3) \
            + ACIMA_COBERTURA
    ordem_q = sorted(quedas, key=lambda i: (
        numeros.index(quedas[i]["caixa"]), -quedas[i]["ponto"][1]))
    marca_q = proposta.numerar_quedas(
        dict([(i, quedas[i]["marca"]) for i in quedas]), ordem_q)

    for i in quedas:
        quedas[i]["marca"] = marca_q[i]

    for a in baixo.values():
        a["caixa"] = proposta.destino(
            a["ponto"], None, pontos, saidas)[1]

    # Ramais dos pisos de cima
    ramais = []

    if quedas:
        alvos = dict([(i, quedas[i]["ponto"]) for i in quedas])
        for a in cima.values():
            a["destino"] = min(alvos, key=lambda i: regras.distancia(
                a["ponto"], alvos[i]))
        for cota in cotas_cima:
            piso = dict([(i, cima[i]) for i in cima
                         if cima[i]["cota"] == cota])
            # Os ramais passam no teto do piso de baixo: contam os
            # compartimentos e as paredes desse piso
            abaixo = [c for c in [piso0] + cotas_cima if c < cota - 0.5]
            abaixo = abaixo[-1] if abaixo else piso0
            pols = [s["pol"] for s in casa.no_piso(abaixo)]
            regras.usar_piso(
                casa.paredes_da_casa(casa.no_piso(abaixo), abaixo)[0],
                lambda p: bool([1 for pol in pols
                                if proposta.dentro(p, pol)]))
            for g, r in regras.tracar_piso(piso, alvos):
                ramais.append({"grupo": g, "r": r, "cota": cota})

    n = 0
    alturas = {}
    # As sanitas entram mais acima, para não terem de cruzar as descidas
    for x in sorted(ramais, key=lambda x: (
            quedas[x["grupo"]["destino"]]["marca"],
            not x["grupo"]["sanitas"])):
        x["marca"] = ""
        # Cada ramal entra no tubo de queda a uma altura diferente
        k = (x["grupo"]["destino"], x["cota"])
        x["z"] = x["cota"] - TETO_FALSO - ENTRE_RAMAIS * alturas.get(k, 0)
        alturas[k] = alturas.get(k, 0) + 1
        if [t for t in x["r"]["trocos"] if len(t["ids"]) > 1]:
            n += 1
            x["marca"] = proposta.marca("RNI", n)

    return {"todos": todos, "baixo": baixo, "cima": cima, "piso0": piso0,
            "elementos": elementos, "final": final, "pontos": pontos,
            "tampas": tampas, "pai": pai, "saidas": saidas, "cotas": cotas,
            "numeros": numeros, "marca": marca,
            "terreno": terreno, "publica": publica,
            "quedas": quedas, "ordem_q": ordem_q, "ramais": ramais}


# ============================================================
# MOSTRAR
# ============================================================

def escrever(d):

    marca, cotas, pontos = d["marca"], d["cotas"], d["pontos"]

    print("CAIXAS, de montante para jusante")

    for c in d["numeros"]:

        x = cotas[c]
        texto = "{} | {} | topo {:.2f} | fundo {:.2f} | altura {:.2f}".format(
            "{} ({:.2f}; {:.2f})".format(marca[c], *pontos[c]),
            "caixa de ramal" if c == d["final"] else
            "já no modelo" if c in d["elementos"] else "nova",
            d["tampas"][c], x["soleira"], x["altura"])
        j = d["pai"][c]
        problemas = regras.avisos_caixa(x)

        if j is not None:
            texto += " | para {} | L {:.2f} m | i {:.1f}%".format(
                marca[j], x["comprimento"], (x["inclinacao"] or 0) * 100)
            if not regras.entra_bem(pontos[j], pontos[c], d["saidas"][j]):
                problemas.append("entra em {} com menos de 90°".format(
                    marca[j]))
            e = d["elementos"].get(c)
            if e is not None and abs(
                    esg.altura_caixa(doc, e) - x["altura"]) > 0.01:
                problemas.append(
                    "tem {:.2f} m de altura, precisa de {:.2f}".format(
                        esg.altura_caixa(doc, e), x["altura"]))

        if (c not in d["elementos"] and x["altura"] > 1.0
                and d["terreno"].casa(pontos[c])
                < proposta.PAREDE + proposta.MEIA_FUNDA):
            problemas.append("com mais de 1 m é redonda e mais larga: "
                             "confirmar a folga à parede")

        if 0 < x["altura"] < proposta.ALTURA_MIN - 0.001:
            problemas.append("altura abaixo de {:.2f}: baixar a caixa de "
                             "ramal".format(proposta.ALTURA_MIN))

        print(texto)
        avisos.extend(["{}: {}".format(marca[c], p) for p in problemas])

    if d["publica"] is not None:
        f = d["final"]
        p = d["publica"].Location.Point
        L = regras.distancia(pontos[f], metros(p))
        fundo = p.Z * PE - esg.altura_caixa(doc, d["publica"])
        i = (cotas[f]["soleira"] - fundo) / L
        print("{} -> caixa pública | fundo {:.2f} | L {:.2f} m | "
              "i {:.1f}%".format(marca[f], fundo, L, i * 100))
        if not regras.INCLINACAO_MIN <= i <= regras.INCLINACAO_MAX + 1e-6:
            avisos.append("{} para a caixa pública com {:.1f}%: acertar a "
                          "altura".format(marca[f], i * 100))

    print("")
    print("TUBOS DE QUEDA")

    for i in d["ordem_q"]:

        q = d["quedas"][i]
        c = q["caixa"]
        seus = [a for a in d["cima"].values() if a.get("destino") == i]
        qc = q_calculo(seus)
        dn = rpae.d_pvc(regras.d_cal_tq(qc), "tq") if qc > 0 else DN_TQ
        q["dn"] = dn
        m = proposta.CAIXA_PEQUENA
        if c in d["elementos"]:
            m = min(esg.meia_largura(d["elementos"][c]))
        dist = regras.distancia_a_face(q["ponto"], pontos[c], m, m)
        maximo = regras.DIST_TQ_CAIXA * dn / 1000.0

        print("{} | {} | {} aparelhos | {:.0f} l/min de cálculo | DN{} | "
              "{:.2f} m até {} (máximo {:.2f})".format(
                  q["marca"], "já no modelo" if q["tubos"] else
                  "novo, embebido na parede exterior, em {}{}".format(
                      q["sala"], ", num canto" if q["canto"] else ""),
                  len(seus), qc, dn, dist, marca[c], maximo))

        if dist > maximo + 0.005:
            avisos.append("{} a {:.2f} m de {}, máximo {:.2f}".format(
                q["marca"], dist, marca[c], maximo))
        if not regras.entra_bem(pontos[c], q["ponto"], d["saidas"][c]):
            avisos.append("{} entra em {} com menos de 90°".format(
                q["marca"], marca[c]))
        if not seus:
            avisos.append("{} sem aparelhos".format(q["marca"]))

    print("")
    print("PISO TÉRREO, a direito até à caixa")

    for i in sorted(d["baixo"], key=lambda i: marca[d["baixo"][i]["caixa"]]):

        a = d["baixo"][i]
        c = a["caixa"]
        L = regras.distancia(a["ponto"], pontos[c])
        a["z"] = cotas[c]["soleira"] + regras.INCLINACAO * L

        print("{} | {} (id {}) | DN{} | {:.2f} m".format(
            marca[c], a["nome"], i, dn_individual(a), L))

        if a["z"] + 0.125 + proposta.SOB_LAJE > d["piso0"] - LAJE:
            avisos.append("{} (id {}): o ramal chega alto de mais à laje, "
                          "baixar a caixa {}".format(a["nome"], i, marca[c]))
        if not regras.entra_bem(pontos[c], a["ponto"], d["saidas"][c]):
            avisos.append("{} (id {}) entra em {} com menos de 90°".format(
                a["nome"], i, marca[c]))

    print("")
    print("RAMAIS SUSPENSOS")

    for x in sorted(d["ramais"], key=lambda x: (x["marca"] == "",
                                                x["marca"])):

        g = x["grupo"]
        seus = [d["cima"][i] for i in g["ids"]]
        dns = [dn_individual(a) for a in seus]
        if x["marca"]:
            dns.append(rpae.d_pvc(rpae.d_rni(q_calculo(seus),
                                             rugosidade=100)))
        print("{} | {} | {} | DN{} | {}".format(
            x["marca"] or "individual", d["quedas"][g["destino"]]["marca"],
            "sanitas" if g["sanitas"] else "águas de sabão", max(dns),
            ", ".join(["{} (id {})".format(d["cima"][i]["nome"], i)
                       for i in g["ids"]])))
        if x["r"]["conflitos"]:
            avisos.append("{}: cruza outro ramal em planta, confirmar as "
                          "alturas em 3D".format(
                              x["marca"] or d["cima"][g["ids"][0]]["nome"]))

    for nome in esg.balnearios([a["e"] for a in d["todos"].values()]):
        avisos.append("{}: aparelhos contados com uso simultâneo".format(
            nome))

    print("")
    for a in avisos:
        print("AVISO: " + a)


def linhas_do_ramal(x):

    r = []
    for linha in ([t["linha"] for t in x["r"]["trocos"]]
                  + list(x["r"]["individuais"].values())):
        for a, b in regras._segmentos(linha):
            r.append((a + (x["z"],), b + (x["z"],)))
    return r


def linhas_da_proposta(d):

    r = []
    pontos, cotas = d["pontos"], d["cotas"]
    k = 0.10

    for c in pontos:
        p, z, m = pontos[c], d["tampas"][c], proposta.MEIA_NOVA
        q = [(p[0] - m, p[1] - m, z), (p[0] + m, p[1] - m, z),
             (p[0] + m, p[1] + m, z), (p[0] - m, p[1] + m, z)]
        r += [(q[n - 1], q[n]) for n in range(4)]
        j = d["pai"][c]
        if j is not None:
            r.append((p + (cotas[c]["soleira"],),
                      pontos[j] + (cotas[j]["soleira"],)))

    for q in d["quedas"].values():
        p, c = q["ponto"], q["caixa"]
        for z in [d["piso0"]] + sorted(set(
                [a["cota"] for a in d["cima"].values()])):
            r.append(((p[0] - k, p[1] - k, z), (p[0] + k, p[1] + k, z)))
            r.append(((p[0] - k, p[1] + k, z), (p[0] + k, p[1] - k, z)))
        r.append((p + (z_do_pe(d, q),), pontos[c] + (cotas[c]["soleira"],)))

    for a in d["baixo"].values():
        c = a["caixa"]
        r.append((a["ponto"] + (a["z"],),
                  pontos[c] + (cotas[c]["soleira"],)))

    for x in d["ramais"]:
        r += linhas_do_ramal(x)

    return [(a, b) for a, b in r if regras.distancia(a, b) > 0.02]


def z_do_pe(d, q):

    c = q["caixa"]
    return d["cotas"][c]["soleira"] + regras.INCLINACAO * regras.distancia(
        q["ponto"], d["pontos"][c])


def apagar_marcas():

    for c in list(FilteredElementCollector(doc).OfClass(CurveElement)):
        if isinstance(c, ModelCurve) and c.LineStyle.Name == ESTILO:
            doc.Delete(c.Id)


def desenhar(linhas):

    categorias = doc.Settings.Categories
    cat = categorias.get_Item(BuiltInCategory.OST_Lines)
    estilo = None

    for sub in cat.SubCategories:
        if sub.Name == ESTILO:
            estilo = sub

    if estilo is None:
        estilo = categorias.NewSubcategory(cat, ESTILO)
        estilo.LineColor = Color(200, 80, 0)

    apagar_marcas()
    grafico = estilo.GetGraphicsStyle(GraphicsStyleType.Projection)

    for a, b in linhas:
        p, q = ponto_xyz(a, a[2]), ponto_xyz(b, b[2])
        normal = (q - p).CrossProduct(XYZ.BasisZ).Normalize()
        plano = SketchPlane.Create(
            doc, Plane.CreateByNormalAndOrigin(normal, p))
        doc.Create.NewModelCurve(
            Line.CreateBound(p, q), plano).LineStyle = grafico


# ============================================================
# CRIAR
# ============================================================

por, por_marca = criador.por, criador.por_marca


def type_com_altura(modelo, altura):

    """O type da família da caixa de ramal com esta altura; cria se faltar."""

    familia = modelo.Family
    redonda = modelo.LookupParameter("Redonda")
    iguais = []

    for i in familia.GetFamilySymbolIds():
        t = doc.GetElement(i)
        p = t.LookupParameter("Altura Caixa")
        if abs(p.AsDouble() * PE - altura) > 0.002:
            continue
        r = t.LookupParameter("Redonda")
        # Se a forma se escolhe no type, tem de ser igual à da caixa de ramal
        if (redonda is not None and not redonda.IsReadOnly
                and r.AsInteger() != redonda.AsInteger()):
            continue
        iguais.append(t)

    if iguais:
        t = iguais[0]
    else:
        nomes = [Element.Name.GetValue(doc.GetElement(i))
                 for i in familia.GetFamilySymbolIds()]
        nome = "{:.2f} m".format(altura)
        while nome in nomes:
            nome += " ESG"
        t = modelo.Duplicate(nome)
        t.LookupParameter("Altura Caixa").Set(altura / PE)
        print("Type novo: {}".format(nome))

    if not t.IsActive:
        t.Activate()
        doc.Regenerate()

    return t


def rodar_para(e, direcao):

    """Roda a caixa até o conector apontar para a caixa a jusante."""

    z = esg.conectores(e)[0].CoordinateSystem.BasisZ
    angulo = (math.atan2(direcao[1], direcao[0]) - math.atan2(z.Y, z.X))

    if abs(angulo) > 0.001:
        p = e.Location.Point
        ElementTransformUtils.RotateElement(
            doc, e.Id, Line.CreateBound(p, p + XYZ.BasisZ), angulo)


def face_da_caixa(caixa):

    """Do centro à face, pela posição do conector (m)."""

    o, c = esg.conectores(caixa)[0].Origin, caixa.Location.Point
    return regras.distancia(metros(o), metros(c))


def eixo_da_caixa(caixa):

    return esg.conectores(caixa)[0].Origin.Z * PE


def criar_caixas(d, caixas, com_saida):

    final = d["final"]
    modelo = doc.GetElement(caixas[final].GetTypeId())

    for c in d["numeros"]:

        p = ponto_xyz(d["pontos"][c], d["tampas"][c])
        altura = d["cotas"][c]["altura"]

        if c != final and altura < proposta.ALTURA_MIN - 0.001:
            raise Exception(
                "{} ficava com {:.2f} m de altura e o mínimo é {:.2f}. "
                "Baixar o fundo da caixa de ramal pelo menos {:.2f} m.".format(
                    d["marca"][c], altura, proposta.ALTURA_MIN,
                    proposta.ALTURA_MIN - min([
                        d["cotas"][k]["altura"] for k in d["cotas"]])))

        if c not in caixas:
            t = type_com_altura(modelo, altura)
            e = doc.Create.NewFamilyInstance(
                p, t, criador.nivel(doc, d["tampas"][c]),
                StructuralType.NonStructural)
            doc.Regenerate()
            # A cota pode ficar contada a partir do nível: acertar
            desvio = p - e.Location.Point
            if desvio.GetLength() > 0.001:
                ElementTransformUtils.MoveElement(doc, e.Id, desvio)
            caixas[c] = e
        elif c != final and c not in com_saida:
            t = type_com_altura(doc.GetElement(caixas[c].GetTypeId()), altura)
            if t.Id != caixas[c].GetTypeId():
                caixas[c].ChangeTypeId(t.Id)

        elif c == final and abs(
                esg.altura_caixa(doc, caixas[c]) - altura) > 0.002:
            # Troca o type: a caixa mantém o sítio, o topo e os parâmetros
            t = type_com_altura(modelo, altura)
            caixas[c].ChangeTypeId(t.Id)
            doc.Regenerate()

        e = caixas[c]

        if c not in com_saida and (c != final or d["publica"] is not None):
            por(e, "Diâmetro", DN_COLETOR / 304.8)
            doc.Regenerate()
            rodar_para(e, d["saidas"][c] or (0, -1))

        doc.Regenerate()
        topo = e.Location.Point.Z * PE
        por_marca(e, d["marca"][c])
        por(e, "Cota de Topo da Caixa", "{:.2f}".format(topo))
        por(e, "Cota de Fundo da Caixa", "{:.2f}".format(
            topo - esg.altura_caixa(doc, e)))


def criar_coletores(d, rede, caixas, com_saida):

    """Ligados à caixa de onde saem, só a tocar na seguinte."""

    for c in d["numeros"]:

        if c in com_saida:
            for t in esg.ligacoes_caixa(doc, caixas[c])[0]:
                por(t, "Troço", d["marca"][c])
                por(t, "Colector", 1)
            continue

        j = d["pai"][c]
        jus = caixas[j] if j is not None else d["publica"]

        if jus is None:
            continue

        a = esg.conectores(caixas[c])[0]
        centro = metros(jus.Location.Point)
        o = metros(a.Origin)
        n = regras.distancia(o, centro)
        k = (n - face_da_caixa(jus) + 0.05) / n
        fim = ponto_xyz((o[0] + (centro[0] - o[0]) * k,
                         o[1] + (centro[1] - o[1]) * k), eixo_da_caixa(jus))
        t = Pipe.Create(doc, rede.tipo.Id,
                        criador.nivel(doc, fim.Z * PE).Id, a, fim)
        t.SetSystemType(rede.sistema.Id)
        t.LookupParameter("Diameter").Set(DN_COLETOR / 304.8)
        por(t, "Troço", d["marca"][c])
        por(t, "Colector", 1)


def marcar_tq(tubos, marca):

    for t in tubos:
        por_marca(t, marca)
        por(t, "Troço", marca)
        por(t, "Tubo de Queda", 1)


def criar_quedas(d, rede, caixas):

    """Prumada e pé até à caixa: é tudo tubo de queda."""

    for i in d["ordem_q"]:

        q = d["quedas"][i]

        if not q["tubos"]:
            c = caixas[q["caixa"]]
            q["tubos"] = rede.cadeia(criador.pe_de_tubo(
                q["ponto"] + (q["topo"],), metros(c.Location.Point),
                face_da_caixa(c), eixo_da_caixa(c), regras.INCLINACAO, 0.22),
                q["dn"])

            # Com as duas pontas abertas o Revit não passa o caudal
            rede.tampar(q["tubos"][0])

        marcar_tq(q["tubos"], q["marca"])


def tentar(rede, nome, funcao, linhas):

    """
    Um ramal que falhe não estraga o resto: desfaz-se esse, fica em
    linhas e avisa.
    """

    antes = list(rede.feitos)
    st = SubTransaction(doc)
    st.Start()

    try:
        r = funcao()
        doc.Regenerate()
        rede.conferir()
        st.Commit()
        return r
    except Exception as erro:
        st.RollBack()
        rede.feitos[:] = antes
        d_falhas.append((nome, str(erro).split("\n")[0], linhas))
        return None


d_falhas = []


def descida(a):

    """Do conector do aparelho até à vertical da descida."""

    if a["toco"]:
        return [a["toco"], a["ponto"] + (a["toco"][2],)]
    return [a["ponto"] + (a["zc"],)]


def criar_terreo(d, rede, caixas):

    for i in sorted(d["baixo"]):

        a = d["baixo"][i]

        if a["conector"].IsConnected:
            continue

        c = caixas[a["caixa"]]

        def um():
            inicio = descida(a)
            pontos = inicio[:-1] + criador.pe_de_tubo(
                inicio[-1], metros(c.Location.Point), face_da_caixa(c),
                eixo_da_caixa(c), regras.INCLINACAO,
                0.15 if dn_individual(a) < 75 else 0.22)
            tubos = rede.cadeia(pontos, dn_individual(a))
            rede.ligar_aparelho(a["conector"], tubos[0])

        tentar(rede, "{} (id {})".format(a["nome"], i), um,
               [(a["ponto"] + (a["z"],), d["pontos"][a["caixa"]] + (
                   d["cotas"][a["caixa"]]["soleira"],))])


def linhas_principais(r):

    """
    Separa um ramal em linhas principais: [(pontos, ids)]. Há uma por
    cada lado do tubo de queda.
    """

    principais = []

    for t in r["trocos"]:
        if principais and set(principais[-1][1]) <= set(t["ids"]):
            principais[-1][0].extend(t["linha"][1:])
            principais[-1][1][:] = t["ids"]
        else:
            principais.append((list(t["linha"]), list(t["ids"])))

    return principais


def criar_ramal(d, rede, x):

    r, seus = x["r"], d["cima"]
    q = d["quedas"][x["grupo"]["destino"]]
    ids = x["grupo"]["ids"]

    if [i for i in ids if seus[i]["conector"].IsConnected]:
        return

    dn_rni = max([dn_individual(seus[i]) for i in ids])
    if x["marca"]:
        dn_rni = max(dn_rni, rpae.d_pvc(rpae.d_rni(
            q_calculo([seus[i] for i in ids]), rugosidade=100)))

    def com_cotas(linha, base):
        """Pontos 3D, a subir para montante a partir da cota base."""
        r3, z = [], base
        for n in reversed(range(len(linha))):
            if n + 1 < len(linha):
                z += regras.INCLINACAO * regras.distancia(
                    linha[n], linha[n + 1])
            r3.insert(0, linha[n] + (z,))
        return r3

    def do_aparelho(i, linha3, dn, dns=None):
        inicio = descida(seus[i])
        if dns:
            dns = [dn] * len(inicio) + dns
        tubos = rede.cadeia(inicio + linha3, dn, dns)
        rede.ligar_aparelho(seus[i]["conector"], tubos[0])
        return tubos

    def percurso(linha3, ponto):
        """Metros do ponto até ao fim da linha; None se não estiver nela."""
        resto = 0.0
        for a, b in reversed(list(zip(linha3[:-1], linha3[1:]))):
            if regras._dist_ponto_seg(ponto, a[:2], b[:2]) < 0.03:
                return resto + regras.distancia(ponto, b)
            resto += regras.distancia(a, b)
        return None

    def no_percurso(linha3, m):
        """Ponto da linha a m metros do fim."""
        for a, b in reversed(list(zip(linha3[:-1], linha3[1:]))):
            comp = regras.distancia(a, b)
            if m <= comp + 1e-9:
                return tuple([b[k] + (a[k] - b[k]) * m / comp
                              for k in range(3)])
            m -= comp
        return linha3[0]

    feitos = set()

    for linha, meus in linhas_principais(r):

        # A linha principal começa no aparelho mais a montante
        base = com_cotas(linha, x["z"])
        chefe = max([i for i in meus if regras.distancia(
            r["individuais"][i][-1], linha[0]) < 0.03],
            key=lambda i: regras.comprimento(r["individuais"][i]))
        toda = com_cotas(r["individuais"][chefe], base[0][2])[:-1] + base
        outros = [i for i in meus if i != chefe]
        entradas = dict([(i, percurso(toda, r["individuais"][i][-1]))
                         for i in outros])
        dn = dn_individual(seus[chefe])
        dns = None
        primeira = 0.0

        if None in entradas.values():
            raise Exception("há um aparelho que não encontra o ramal")

        if outros:
            ultima = min(entradas.values())
            if ultima < 0.45:
                raise Exception(
                    "a última junção fica a {:.2f} m do tubo de queda e o tê "
                    "precisa de 0.45: afastar o tubo de queda ou os "
                    "aparelhos".format(ultima))
            # Só é ramal comum a partir da primeira junção
            primeira = max(entradas.values())
            # e a mudança de DN precisa de folga até às curvas
            vertices = [percurso(toda, v[:2]) for v in toda]
            m, corte = primeira + 0.40, None
            while corte is None and m < max(vertices) - 0.17:
                if min([abs(m - v) for v in vertices]) >= 0.17:
                    corte = m
                m += 0.03
            if corte is None:
                # Sem espaço na horizontal: muda na descida do aparelho
                alto = descida(seus[chefe])[-1][2]
                toda = [toda[0][:2] + ((alto + toda[0][2]) / 2,)] + toda
                dns = [dn_rni] * (len(toda) - 1)
            else:
                k = len([v for v in vertices if v > corte])
                toda = toda[:k] + [no_percurso(toda, corte)] + toda[k:]
                dns = [dn] * k + [dn_rni] * (len(toda) - 1 - k)

        tubos = do_aparelho(chefe, toda, dn, dns)
        feitos.add(chefe)
        q["tubos"] = rede.entroncar(q["tubos"], toda[-1], tubos[-1])
        comum = [t for t in tubos if not esg.vertical(t)]

        for i in sorted(outros, key=lambda i: -entradas[i]):
            p = no_percurso(toda, entradas[i])
            linha_i = com_cotas(r["individuais"][i], p[2])
            t = do_aparelho(i, linha_i[:-1] + [p], dn_individual(seus[i]))
            comum = rede.entroncar(comum, p, t[-1])
            feitos.add(i)

        for t in comum if outros else []:
            c = [metros(k.Origin) for k in esg.conectores(t)]
            meio = percurso(toda, ((c[0][0] + c[1][0]) / 2,
                                   (c[0][1] + c[1][1]) / 2))
            if meio is not None and meio < primeira:
                por(t, "Troço", x["marca"])
                por(t, "RNI", 1)

    # Quem entra direto no tubo de queda
    for i in ids:
        if i not in feitos:
            t = do_aparelho(i, com_cotas(r["individuais"][i], x["z"]),
                            dn_individual(seus[i]))
            q["tubos"] = rede.entroncar(
                q["tubos"], r["individuais"][i][-1] + (x["z"],), t[-1])

    marcar_tq(q["tubos"], q["marca"])


def criar(d):

    if TESTE:
        raise Exception("Com CAIXA_TESTE só se pode ver.")

    rede = criador.Rede(doc)
    caixas = dict(d["elementos"])
    com_saida = set([c for c in caixas
                     if esg.ligacoes_caixa(doc, caixas[c])[0]])

    criar_caixas(d, caixas, com_saida)
    criar_coletores(d, rede, caixas, com_saida)
    criar_quedas(d, rede, caixas)
    rede.conferir()
    criar_terreo(d, rede, caixas)

    for x in d["ramais"]:
        nomes = "{} {}".format(x["marca"] or "individual", ", ".join(
            ["{} (id {})".format(d["cima"][i]["nome"], i)
             for i in x["grupo"]["ids"]]))
        antes = list(d["quedas"][x["grupo"]["destino"]]["tubos"])

        def um():
            criar_ramal(d, rede, x)
            return True

        if not tentar(rede, nomes, um, linhas_do_ramal(x)):
            d["quedas"][x["grupo"]["destino"]]["tubos"] = antes

    doc.Regenerate()

    # Conferir antes de gravar
    for c in d["numeros"]:
        n = len(esg.ligacoes_caixa(doc, caixas[c])[0])
        if n != 1 and (c != d["final"] or d["publica"] is not None):
            raise Exception("{} ficou com {} tubos de saída.".format(
                d["marca"][c], n))

    apagar_marcas()
    if d_falhas:
        desenhar([s for f in d_falhas for s in f[2]
                  if regras.distancia(s[0], s[1]) > 0.02])


# ============================================================
# EXECUÇÃO
# ============================================================

def altura_em_falta(d):

    """
    (texto, altura): a explicação e a altura que a caixa de ramal precisa,
    ou None se não houver nenhuma que sirva. (None, None) se a rede couber.
    """

    final = d["final"]
    altura = d["cotas"][final]["altura"]
    falta = max([0.0] + [proposta.ALTURA_MIN - d["cotas"][c]["altura"]
                         for c in d["cotas"] if c != final])

    if falta < 0.001:
        return None, None

    # Também os ramais têm de passar por baixo da laje
    for a in d["baixo"].values():
        falta = max(falta, a["z"] + 0.125 + proposta.SOB_LAJE
                    - (d["piso0"] - LAJE))

    minima, maxima = altura + falta, None

    if d["publica"] is not None:
        p = d["publica"].Location.Point
        L = regras.distancia(d["pontos"][final], metros(p))
        fundo = p.Z * PE - esg.altura_caixa(doc, d["publica"])
        topo = d["tampas"][final]
        minima = max(minima, topo - fundo - regras.INCLINACAO_MAX * L)
        maxima = topo - fundo - regras.INCLINACAO_MIN * L

    passo = regras.PASSO_ALTURA
    minima = math.ceil(minima / passo - 1e-6) * passo
    texto = ("A caixa de ramal tem {:.2f} m de altura e a rede não cabe. "
             "Mudar o type para {:.2f} m".format(altura, minima))

    if maxima is not None:
        maxima = math.floor(maxima / passo + 1e-6) * passo
        if maxima < minima - 0.001:
            return texto + (". Mas assim fica baixa de mais para a caixa "
                            "pública: rever as cotas."), None
        if maxima > minima:
            texto += " a {:.2f} m".format(maxima)

    return texto + ".", minima


def principal():

    d = propor()
    escrever(d)

    novas = len(d["pontos"]) - len(d["elementos"]) - (1 if TESTE else 0)
    tq = len([q for q in d["quedas"].values() if not q["tubos"]])
    resumo = ("{} caixas novas, {} tubos de queda novos, {} avisos.".format(
        novas, tq, len(avisos)))

    print("")
    print(resumo)

    modo = MODO
    falta, altura = altura_em_falta(d)

    if falta:
        print("")
        print("A REDE NÃO CABE: " + falta)

        final = d["elementos"].get(d["final"])
        if final is not None and esg.ligacoes_caixa(doc, final)[0]:
            altura = None       # já tem tubo de saída: não mexer
        corrigir = None
        if altura:
            corrigir = ("Mudar a caixa de ramal para {:.2f} m e criar "
                        "tudo".format(altura))

        if modo is None:
            from pyrevit import forms
            escolha = forms.alert(
                "A rede não cabe com esta caixa de ramal.", sub_msg=falta,
                title=__title__, options=[o for o in [
                    corrigir, "Só marcar com linhas", "Fechar"] if o])
            if corrigir and escolha == corrigir:
                modo = "corrigir"
            elif escolha == "Só marcar com linhas":
                modo = "marcas"
            else:
                modo = "ver"

        if modo == "criar":
            return

        if modo == "corrigir":
            if not altura:
                return
            # Com outra altura o traçado pode mudar: calcular de novo
            for volta in range(4):
                del avisos[:]
                d = propor(altura)
                falta, outra = altura_em_falta(d)
                if not falta:
                    break
                if not outra or outra <= altura:
                    raise Exception("Não encontrei uma altura que sirva. "
                                    + falta)
                altura = outra
            else:
                raise Exception("Não encontrei uma altura que sirva. "
                                + falta)
            print("")
            print("=== COM A CAIXA DE RAMAL A {:.2f} m ===".format(altura))
            escrever(d)

    if modo == "corrigir":
        modo = "criar"

    if modo is None:
        from pyrevit import forms
        opcoes = {"Só marcar com linhas": "marcas",
                  "Criar caixas e tubos": "criar"}
        escolha = forms.alert(
            resumo + "\n\nA lista está na janela de resultados.",
            title=__title__,
            options=["Só marcar com linhas",
                     "Criar caixas e tubos"])
        modo = opcoes.get(escolha, "ver")

    if modo not in ("marcas", "criar"):
        print("O modelo não foi alterado.")
        return

    linhas = linhas_da_proposta(d)

    if modo == "criar":
        esg.executar(doc, "Traçado Esgotos", lambda: criar(d))
        for nome, erro, l in d_falhas:
            print("POR CRIAR, ficou em linhas: {} | {}".format(nome, erro))
        print("Criado, com {} ramais por acabar à mão.".format(
            len(d_falhas)))
        if MODO is None:
            from pyrevit import forms
            forms.alert("Rede criada, com {} ramais por acabar à mão.".format(
                len(d_falhas)), title=__title__, warn_icon=False)
    else:
        esg.executar(doc, "Marcas Esgotos", lambda: desenhar(linhas))
        print("Marcas desenhadas, com o estilo {}.".format(ESTILO))


try:
    principal()
except Exception as erro:
    # O erro também numa janela: na lista de resultados passa despercebido
    if MODO is None:
        from pyrevit import forms
        forms.alert("O script parou e o modelo não foi alterado.",
                    sub_msg=str(erro), title=__title__)
    raise
