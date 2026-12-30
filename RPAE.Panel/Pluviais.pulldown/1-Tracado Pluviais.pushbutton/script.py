# -*- coding: utf-8 -*-

__title__ = "1-Traçado Pluviais"
__doc__ = "Das caleiras até à última caixa: cria tubos de queda, caixas e coletores, já dimensionados. Para refazer, botão 4"
__author__ = "Joao Ferreira, OE nº 86233"

# ============================================================
# Precisa das áreas EP_Drenar, das caleiras e de uma caixa com Pluvial
# ligado e Caixa de Ramal (coletor público) ou Descarga Terreno.
# ============================================================

import os
import sys

raiz_tab = os.path.abspath(os.path.join(
    os.path.dirname(__file__), "..", "..", ".."))

if raiz_tab not in sys.path:
    sys.path.insert(0, raiz_tab)

from Autodesk.Revit.DB import *

import esgotos as esg
import esgotos_arq as arq
import pluviais as plu
import pluviais_calculo
import pluviais_criar
import rpae_esgotos
import rpae_pluviais as regras
import rpae_pluviais_tracado as tracado
import rpae_proposta as proposta

# Pelo MCP: MODO = "ver" só mostra; "criar" cria sem janelas
MODO = globals().get("MODO")

ABAIXO_PISO = 0.02       # tampa das caixas novas, se não houver toposolid
MEIA_FUNDA = proposta.MEIA_FUNDA

doc = __revit__.ActiveUIDocument.Document
PE = esg.PE
avisos = []
metros = pluviais_criar.metros
distancia = rpae_esgotos.distancia


# ============================================================
# LER E TRAÇAR
# ============================================================

def rede_domestica():

    """(centros das caixas, tubos enterrados e pés) dos esgotos."""

    caixas = [metros(c.Location.Point) for c in esg.obter_caixas(doc)]
    tubos = []
    for t in esg.tubos_esgoto(doc):
        o = [c.Origin for c in esg.conectores(t)]
        if len(o) == 2:
            tubos.append(tuple([(p.X * PE, p.Y * PE, p.Z * PE) for p in o])
                         + (t.Diameter * PE / 2,))
    return caixas, tubos


def verificar_descida(casa, x, z_fim, pisos):

    """Pisos onde não há parede no caminho do tubo."""

    p, z = x["ponto"], x["inicio"][-1][2]

    for piso in pisos:
        if piso + 1.0 > z or piso + 1.0 < z_fim:
            continue
        if [1 for a, b, esp in casa.paredes_a_cota(piso + 1.0)
                if rpae_esgotos._dist_ponto_seg(p, a, b) < esp / 2 + 0.02]:
            continue
        dentro = [s for s in casa.no_piso(piso)
                  if proposta.dentro(p, s["pol"])]
        avisos.append("ATENÇÃO, {}: no piso à cota {:.2f} não há parede neste "
                      "sítio, {}".format(x["marca"], piso, (
                          "o tubo fica à vista em " + dentro[0]["nome"])
                          if dentro else "o tubo fica à vista"))


def propor():

    if plu.tubos(doc):
        raise Exception("Já há tubos {} no modelo. Para voltar a traçar, usar "
                        "primeiro o botão 4. Uma rede feita à mão calcula-se "
                        "com o botão 2.".format(plu.SISTEMA))

    caleiras, lidos, opcoes = plu.ler_caleiras(doc)
    uteis = [x for x in caleiras if x["area"] is not None]
    if not uteis:
        raise Exception("Nenhuma caleira tem área.")

    casa = arq.Arquitetura(doc)
    if not casa.salas:
        raise Exception("Não há Rooms no modelo nem nos links carregados.")

    caixas = plu.caixas(doc)
    publicas = [c for c in caixas if esg.marcado(c, esg.PARAM_PUBLICA)]
    caixas = [c for c in caixas if not esg.marcado(c, esg.PARAM_PUBLICA)]
    finais = plu.caixas_finais(caixas)
    pisos = sorted(set([s["cota"] for s in casa.salas]))

    # Descargas por cima de janelas ou portas: mudar ao longo da caleira
    mudadas = {}
    for x in uteis:
        p, z = x["ponto"][:2], x["ponto"][2]
        novo, vao = tracado.sitio(
            p, z, casa.exteriores, casa.vaos_z, pisos[0],
            regras.beirado(p, x["contornos"], x["outras"]),
            x["contornos"][0], [mudadas.get(o["e"].Id, o["ponto"])[:2]
                                for o in uteis if o is not x])
        nome = "área {}".format(x["area"].Number)
        if novo is None:
            avisos.append("ATENÇÃO, {}: o tubo passa num vão, entre as cotas "
                          "{:.2f} e {:.2f}, e não há sítio livre ao longo da "
                          "caleira".format(nome, vao[2], vao[3]))
        elif vao is not None:
            mudadas[x["e"].Id] = novo + (z,)
            avisos.append("{}: descarga mudada {:.2f} m ao longo da caleira, "
                          "para o tubo não passar num vão".format(
                              nome, distancia(p, novo)))
    if mudadas:
        # Com outro sítio, muda a água que chega de cada lado
        caleiras, lidos, opcoes = plu.ler_caleiras(doc, mudadas)
        uteis = [x for x in caleiras if x["area"] is not None]
    avisos.extend(lidos)

    # Cada caleira: DN, onde desce e por onde vai
    for x in uteis:
        x["mudada"] = mudadas.get(x["e"].Id)
        aqui, z = x["ponto"][:2], x["ponto"][2]
        x["dn"] = tracado.dn_queda(x["q"], x["limite"],
                                   max(x["dn"], regras.DN_MIN_TQ))
        x["agua"] = regras.altura_agua(x["q"], plu.interior(x["dn"]))
        x["ponto"], x["parede"], aviso = tracado.descida(
            aqui, z, casa.exteriores)
        x["inicio"] = tracado.pontos_descida(aqui, z, x["ponto"])
        x["direto"] = esg.marcado(x["e"], plu.PARAM_TERRENO)
        if aviso:
            avisos.append("área {}: {}".format(x["area"].Number, aviso))

    com_rede = [x for x in uteis if not x["direto"]]
    if com_rede and not finais:
        raise Exception(
            "Falta a última caixa. Colocar uma, ligar {} e, conforme a "
            "descarga, {} (coletor público) ou {}. Para um tubo de queda "
            "descarregar sozinho no terreno, ligar {} na caleira.".format(
                esg.PARAM_PLUVIAL, esg.PARAM_FINAL, plu.PARAM_TERRENO,
                plu.PARAM_TERRENO))

    tampa_final = (finais[0].Location.Point.Z * PE if finais else pisos[0])
    piso0 = min(pisos, key=lambda c: abs(c - tampa_final))
    salas0 = casa.no_piso(piso0)
    muros = casa.paredes_da_casa(salas0, piso0)[1]
    ed, tubos = rede_domestica()
    tubos = [t for t in tubos if min(t[0][2], t[1][2]) < piso0]
    terreno = tracado.Terreno(salas0, muros, proposta.MEIA_NOVA, ed, tubos)
    sem_terreno = []

    def tampa_de(c, p):
        if c in elementos:
            return elementos[c].Location.Point.Z * PE
        z = casa.tampa(p, piso0)
        if z is None:
            sem_terreno.append(c)
            z = piso0 - ABAIXO_PISO
        return z

    elementos = dict([(str(c.Id), c) for c in caixas])
    pontos = dict([(i, metros(elementos[i].Location.Point))
                   for i in elementos])
    ids_finais = [str(c.Id) for c in finais]

    # Com mais de uma saída, cada caleira e cada caixa vai para a mais perto
    def perto(p):
        return min(ids_finais, key=lambda f: distancia(p, pontos[f]))

    redes = []
    for n, f in enumerate(ids_finais):
        quedas = dict([(str(x["e"].Id), {
            "ponto": x["ponto"], "q": x["q"], "dn": x["dn"], "x": x})
            for x in com_rede if perto(x["ponto"]) == f])
        fixas = dict([(i, pontos[i]) for i in pontos if i == f
                      or i not in ids_finais and perto(pontos[i]) == f])
        e = elementos[f]
        publica = None
        if publicas and esg.marcado(e, esg.PARAM_FINAL):
            publica = min(publicas, key=lambda c: distancia(
                metros(c.Location.Point), pontos[f]))
        z = esg.conectores(e)[0].CoordinateSystem.BasisZ
        saida, saida_i = (z.X, z.Y), None
        if publica is not None:
            o = metros(publica.Location.Point)
            saida = (o[0] - pontos[f][0], o[1] - pontos[f][1])
        r = tracado.tracar(
            fixas, f, saida, tampa_de, esg.altura_caixa(doc, e), quedas,
            terreno, piso0, opcoes["cheia"], "R{}-".format(n + 1))
        r["publica"] = publica
        redes.append(r)
        # A rede seguinte também se desvia desta
        terreno = tracado.Terreno(
            salas0, muros, proposta.MEIA_NOVA,
            terreno.caixas + list(r["pontos"].values()),
            terreno.tubos + [s[1:] for s in tracado.segmentos(
                r["pontos"], r["pai"], r["cotas"], r["quedas"], r["dn"])],
            terreno.coletores)

    if sem_terreno:
        avisos.append("caixas sem toposolid por baixo: tampa a {:.2f}, "
                      "{:.2f} m abaixo do piso".format(
                          piso0 - ABAIXO_PISO, ABAIXO_PISO))

    # Marcas, de montante para jusante
    n, ordem = 0, []
    for r in redes:
        r["numeros"] = rpae_esgotos.numerar_caixas(r["pontos"], r["pai"],
                                                   r["raiz"])
        r["marca"] = {}
        for c in r["numeros"]:
            n += 1
            r["marca"][c] = proposta.marca("EP", n)
        ordem += [q["x"] for q in sorted(r["quedas"].values(), key=lambda q: (
            r["numeros"].index(q["caixa"]), -q["ponto"][1]))]
    ordem += sorted([x for x in uteis if x["direto"]],
                    key=lambda x: -x["ponto"][1])
    for n, x in enumerate(ordem):
        x["marca"] = proposta.marca("TQP", n + 1)

    for r in redes:
        nome = r["marca"]
        for q in r["quedas"].values():
            x = q["x"]
            x["caixa"], x["rede"] = q["caixa"], r
            x["dn_pe"] = q["dn_pe"]
            verificar_descida(casa, x, r["cotas"][q["caixa"]]["soleira"],
                              pisos)
            d = distancia(q["ponto"], r["pontos"][q["caixa"]])
            if q["sob"] > 1.0:
                avisos.append("ATENÇÃO, {}: {:.1f} m até à {}, com {:.1f} m "
                              "por baixo da casa".format(
                                  x["marca"], d, nome[q["caixa"]], q["sob"]))
        final = elementos[r["raiz"]]
        if abs(r["mudou"]) > 0.001:
            avisos.append(
                "ATENÇÃO, a última caixa, {}, {} {:.2f} m e fica com {:.2f} "
                "m de altura{}. Confirmar a ligação para fora".format(
                    nome[r["raiz"]], "desce" if r["mudou"] > 0 else "sobe",
                    abs(r["mudou"]), r["cotas"][r["raiz"]]["altura"],
                    ", por causa dos cruzamentos com os esgotos domésticos"
                    if abs(r["para_passar"]) > 0.001 else ""))
        for i in sorted(set([k[0] for k in r["trocados"]])):
            avisos.append("{}: passa por baixo da rede doméstica. Não houve "
                          "altura para ir por cima".format(
                              nome[i] if i in nome
                              else r["quedas"][i]["x"]["marca"]))
        if r["falta"] > 0.001:
            raise Exception("A rede não cabe: faltam {:.2f} m de altura na "
                            "caixa {}.".format(r["falta"], final.Id))
        for i in sorted(set([k[0] for k in r["conflitos"]]
                            + r["contra_caixas"])):
            quem = nome[i] if i in nome else r["quedas"][i]["x"]["marca"]
            avisos.append("ATENÇÃO, {}: o tubo toca na rede doméstica. Ver em "
                          "3D".format(quem))
        for c in r["numeros"]:
            k, j = r["cotas"][c], r["pai"][c]
            if j is not None and terreno.coletores:
                m = terreno.lado_errado(r["pontos"][c], r["pontos"][j])
                if m > tracado.AVISO_LADO:
                    avisos.append("{}: {:.1f} m entre a casa e a rede "
                                  "doméstica. Não houve sítio por fora".format(
                                      nome[c], m))
            if (c not in elementos and k["altura"] > 1.001 and terreno.casa(
                    r["pontos"][c]) < proposta.PAREDE + MEIA_FUNDA):
                avisos.append("{}: com {:.2f} m é redonda e fica encostada à "
                              "casa, confirmar".format(nome[c], k["altura"]))
            if (k["inclinacao"] or 0) > regras.INCLINACAO_MAX + 0.0005:
                avisos.append("{}: coletor com {:.1f}%, acima de 4%".format(
                    nome[c], k["inclinacao"] * 100))
            if k["comprimento"] > rpae_esgotos.DIST_MAX_CAIXAS + 0.001:
                avisos.append("{}: coletor com {:.1f} m, acima de 15".format(
                    nome[c], k["comprimento"]))

    for x in uteis:
        if x["direto"]:
            preparar_direto(casa, terreno, x, piso0)
            verificar_descida(casa, x, x["fim"][-1][2], pisos)

    return {"caleiras": caleiras, "ordem": ordem, "redes": redes,
            "elementos": elementos, "opcoes": opcoes}


def preparar_direto(casa, terreno, x, piso0):

    """A saída da parede, pouco acima do solo."""

    p = x["ponto"]
    fora = None

    if x["parede"] is not None:
        a, b, esp = x["parede"][:3]
        c = distancia(a, b)
        u = (-(b[1] - a[1]) / c, (b[0] - a[0]) / c)
        k = esp / 2 + 0.10
        fora = max([(p[0] + u[0] * k * s, p[1] + u[1] * k * s)
                    for s in (1, -1)], key=terreno.casa)

    z = casa.tampa(fora or p, piso0)
    if z is None:
        z = piso0 - ABAIXO_PISO
    z += tracado.SAIDA_TERRENO + x["dn"] / 2000.0
    x["fim"] = [p + (z,)] + ([fora + (z,)] if fora else [])


# ============================================================
# MOSTRAR E CRIAR
# ============================================================

def escrever(d):

    print("Região {regiao} | {retorno} anos | {chuva:.2f} l/min por "
          "m2".format(**d["opcoes"]) + " | " + (
              "secção cheia" if d["opcoes"]["cheia"] else "meia secção"))
    print("")
    print("TUBOS DE QUEDA")

    for x in d["ordem"]:
        print("{} | área {} | {:.1f} m2 | {:.0f} l/min | DN{} | água {:.0f} de "
              "{:.0f} mm | {}".format(
                  x["marca"], x["area"].Number, x["m2"], x["q"], x["dn"],
                  x["agua"] * 1000, x["limite"] * 1000,
                  "direto ao terreno" if x["direto"] else "para {}, a {:.2f} "
                  "m{}".format(x["rede"]["marca"][x["caixa"]], distancia(
                      x["ponto"], x["rede"]["pontos"][x["caixa"]]),
                      ", com o pé em DN{}".format(x["dn_pe"])
                      if x["dn_pe"] != x["dn"] else "")))

    print("")
    print("CAIXAS E COLETORES, de montante para jusante")

    for r in d["redes"]:
        for c in r["numeros"]:
            k, j = r["cotas"][c], r["pai"][c]
            print("{}{} | topo {:.2f} | altura {:.2f} | {:.0f} l/min | "
                  "{}".format(
                      r["marca"][c],
                      " (no modelo)" if c in d["elementos"] else "",
                      r["tampas"][c], k["altura"], r["q"][c],
                      "última caixa" if j is None else
                      "para {} | L {:.2f} m | i {:.1f}% | DN{}".format(
                          r["marca"][j], k["comprimento"],
                          k["inclinacao"] * 100, r["dn"][c])))

    print("")


def criar(d):

    antes = pluviais_criar.tudo(doc)
    obra = pluviais_criar.Criador(doc)

    for x in d["caleiras"]:
        if x["area"] is not None:
            p = plu.parametro(x["e"], "Diâmetro")
            if abs(p.AsDouble() * 304.8 - x["dn"]) > 0.5:
                p.Set(x["dn"] / 304.8)
        plu.escrever_caleira(x)

        if x.get("mudada"):
            e = x["e"].Location.Point
            ElementTransformUtils.MoveElement(doc, x["e"].Id, XYZ(
                x["mudada"][0] / PE - e.X, x["mudada"][1] / PE - e.Y, 0))

    doc.Regenerate()
    caixas = dict(d["elementos"])

    for r in d["redes"]:
        raiz = caixas[r["raiz"]]
        modelo = doc.GetElement(raiz.GetTypeId())
        publica = r["publica"]
        for c in r["numeros"]:
            dn, direcao = r["dn"][c], r["saidas"][c]
            if c == r["raiz"] and publica is None:
                # Sem tubo de saída no modelo, fica com o que já tinha
                dn = max(dn, int(round(raiz.LookupParameter(
                    "Diâmetro").AsDouble() * 304.8)))
                direcao = None
            e = caixas.get(c)
            caixas[c] = obra.caixa(
                e, doc.GetElement(e.GetTypeId()) if e is not None else modelo,
                r["pontos"][c], r["tampas"][c], r["cotas"][c]["altura"], dn,
                direcao, r["marca"][c])
        for c in r["numeros"]:
            j = r["pai"][c]
            jus = caixas[j] if j is not None else publica
            if jus is not None:
                obra.coletor(caixas[c], jus, r["dn"][c], r["marca"][c])

    doc.Regenerate()

    for x in d["ordem"]:
        def um():
            obra.queda(x["e"], x["inicio"], x["dn"], x["marca"],
                       None if x["direto"] else caixas[x["caixa"]],
                       x.get("fim", ()), x.get("dn_pe"))
        if obra.tentar("{} (área {})".format(x["marca"], x["area"].Number),
                       um):
            plu.dar_nome(x["area"], x["marca"])

    doc.Regenerate()

    for i in pluviais_criar.tudo(doc) - antes:
        esg.marcar_criado(doc.GetElement(i), "", esg.GUID_PLUVIAL)

    return obra


def principal():

    d = propor()
    escrever(d)
    obra = None

    if MODO != "ver":
        tg = TransactionGroup(doc, "Traçado Pluviais")
        tg.Start()
        try:
            obra = esg.executar(doc, "Traçado Pluviais", lambda: criar(d))
        except:
            tg.RollBack()
            raise
        for texto in obra.notas:
            print(texto)
        for texto in obra.falhas:
            avisos.append("ATENÇÃO, POR CRIAR, {}".format(texto))

    avisos.sort(key=lambda a: not a.startswith("ATENÇÃO"))

    for a in avisos:
        print("AVISO: " + a)

    print("")

    if obra is None:
        print("O modelo não foi alterado.")
    else:
        novas = sum([len([c for c in r["numeros"] if c not in d["elementos"]])
                     for r in d["redes"]])
        print("Criado: {} caixas e {} tubos de queda; {} por criar.".format(
            novas, len(d["ordem"]) - len(obra.falhas), len(obra.falhas)))
        # O cálculo do botão 2, para os parâmetros ficarem já preenchidos
        print("")
        print("=== CÁLCULO ===")
        try:
            pluviais_calculo.calcular(doc)
        finally:
            tg.Assimilate()


try:
    principal()
except Exception as erro:
    if MODO is None:
        from pyrevit import forms
        forms.alert("O script parou e o modelo não foi alterado.",
                    sub_msg=str(erro), title=__title__)
    raise
