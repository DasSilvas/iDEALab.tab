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
#   tubos de queda ... Troço TQ.01, Tubo de Queda, até à caixa
#   ramais ........... Troço RNI.01 e RNI nos não individuais
# Tubos com RNI ligado e sem aparelhos são guias: dizem por onde passa o
# RNI. O script troca-os pelo certo (Aguas Negras ligado: de sanitas).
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
import esgotos_guias as guias
import pluviais as plu
import rpae
import rpae_esgotos as regras
import rpae_guias
import rpae_pluviais_tracado as outra_rede
import rpae_proposta as proposta

ESTILO = "ESG_Tracado"       # linhas apagadas e refeitas a cada execução
TETO_FALSO = 0.32            # cota do ramal no tubo de queda, abaixo do piso
# Entre centros, a parte que não é tubo: vai de face a face
FOLGA_CAIXAS = 2 * proposta.MEIA_NOVA + 0.03
ENTRE_RAMAIS = 0.28          # desnível entre ramais no mesmo tubo de queda
# Vão pela parede do próprio piso, sempre que houver parede que os leve
PELA_PAREDE = ["lavat", "maquina", "máquina", "lava-lou", "lava lou", "bid"]
DN_PAREDE = 75               # máximo embebido na horizontal
INCLINACOES = [0.02, 0.03, 0.04]    # por esta ordem, até o DN chegar
ABAIXO_PISO = 0.02          # tampa das caixas novas, se não houver toposolid
EIXO_CAIXA = 0.07            # do fundo da caixa ao eixo dos tubos
LAJE = 0.30                  # laje térrea: o tubo enterrado passa por baixo
DN_COLETOR = 125
DN_TQ = 110
DN_TQ_FORQUILHA = 125        # maior DN com forquilha a 45° no catálogo

# Pelo MCP: MODO "ver", "marcas" ou "criar", em vez da janela.
# CAIXA_TESTE: (x, y, tampa, altura, saída) simula a caixa de ramal, só a ver
MODO = globals().get("MODO")
TESTE = globals().get("CAIXA_TESTE")

uidoc = __revit__.ActiveUIDocument
doc = uidoc.Document
PE = esg.PE
avisos = []
graves = []      # os que têm de aparecer na janela, antes de criar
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


def descer(tubo):

    """
    De uma prumada para baixo, pelas ligações: (prumada seguinte noutro
    sítio, ou None; tubos do desvio, ou os do pé). Num tê, os ramais entram por cima: o
    caminho é o da boca mais baixa.
    """

    p = metros(esg.conectores(tubo)[0].Origin)
    c = min(esg.conectores(tubo), key=lambda c: c.Origin.Z)
    desvio, vistos = [], set([tubo.Id])

    for passo in range(60):
        seguinte = [o.Owner for o in c.AllRefs if o.Owner.Id not in vistos
                    and (isinstance(o.Owner, Pipe) or esg.e_categoria(
                        o.Owner, BuiltInCategory.OST_PipeFitting))]
        if not seguinte:
            return None, desvio
        e = seguinte[0]
        vistos.add(e.Id)
        if isinstance(e, Pipe):
            if esg.a_prumo(e):
                if regras.distancia(p, metros(
                        esg.conectores(e)[0].Origin)) >= 0.10:
                    return e, desvio
            else:
                desvio.append(e)
        outras = [k for k in esg.conectores(e)
                  if k.Origin.DistanceTo(c.Origin) > 0.001]
        if not outras:
            return None, desvio
        c = min(outras, key=lambda k: k.Origin.Z)

    return None, desvio


def ler_quedas(tubos):

    """
    Tubos de queda já no modelo: {id do tubo mais baixo: dict(ponto, marca,
    tubos, prumadas, pe, pecas, real, maior, presa)}. Conta o que tem Tubo de Queda ligado e
    qualquer tubo vertical com mais de 2 m; depois, tudo o que estiver na
    mesma vertical. Com desvio, é um só: ponto é o da prumada de baixo.
    real e maior: o menor e o maior DN modelados; presa: já lá entram ramais.
    """

    verticais = [(metros(esg.conectores(t)[0].Origin), t)
                 for t in tubos if esg.a_prumo(t)]

    def cotas(t):
        return [c.Origin.Z * PE for c in esg.conectores(t)]

    def na_vertical(p):
        return sorted([t for q, t in verticais
                       if regras.distancia(p, q) < 0.10],
                      key=lambda t: min(cotas(t)))

    prumadas = []

    for p, t in verticais:
        comp = t.get_Parameter(
            BuiltInParameter.CURVE_ELEM_LENGTH).AsDouble() * PE
        if ((esg.tipo_tubo(t) == "TQ" or comp > 2.0)
                and not [q for q in prumadas
                         if regras.distancia(q, p) < 0.10]):
            prumadas.append(p)

    # Para onde segue cada prumada, se tiver desvio
    por_baixo, desvios = {}, {}
    n = 0
    while n < len(prumadas):
        e, desvio = descer(na_vertical(prumadas[n])[0])
        if e is not None:
            p = metros(esg.conectores(e)[0].Origin)
            iguais = [k for k, q in enumerate(prumadas)
                      if regras.distancia(q, p) < 0.10]
            if not iguais:
                prumadas.append(p)
                iguais = [len(prumadas) - 1]
            por_baixo[n] = iguais[0]
        desvios[n] = [x for x in desvio if esg.tipo_tubo(x) != "COL"]
        n += 1

    r = {}

    for n in range(len(prumadas)):
        if n in por_baixo:
            continue
        partes, meus = [n], []
        for k in partes:                # a lista cresce durante o ciclo
            partes += [j for j in sorted(por_baixo) if por_baixo[j] == k
                       and j not in partes]
        lances = []
        for k in partes:
            seus = na_vertical(prumadas[k])
            z = [v for t in seus for v in cotas(t)]
            lances.append({"ponto": prumadas[k], "z0": min(z),
                           "z1": max(z)})
            meus += seus + (desvios[k] if k != n else [])
        pecas = [o.Owner for t in meus + desvios[n] for c in esg.conectores(t)
                 for o in c.AllRefs if esg.e_categoria(
                     o.Owner, BuiltInCategory.OST_PipeFitting)]
        r[str(na_vertical(prumadas[n])[0].Id)] = {
            "ponto": prumadas[n], "tubos": meus, "prumadas": lances,
            "marca": esg.nome_queda(meus), "pecas": pecas,
            "pe": desvios[n],
            "real": int(round(min([t.Diameter for t in meus]) * 304.8)),
            "maior": int(round(max([t.Diameter for t in meus]) * 304.8)),
            "presa": bool([f for f in pecas
                           if len(esg.conectores(f)) > 2])}

    return r


def ponto_em(q, z):

    """Onde está o tubo de queda a esta cota; só muda se tiver desvio."""

    partes = q.get("prumadas") or []

    if len(partes) < 2:
        return q["ponto"]

    return min(partes, key=lambda x: max(
        x["z0"] - z, z - x["z1"], 0.0))["ponto"]


def quedas_em(quedas, z):

    return dict([(i, dict(quedas[i], ponto=ponto_em(quedas[i], z)))
                 for i in quedas])


def cota_suspensa(cota):

    """Por onde entram no tubo de queda os ramais por baixo da laje."""

    return cota - TETO_FALSO - 0.20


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
        boca = ponto
        if abs(v.Z) < 0.5:
            toco = ponto + (c.Origin.Z * PE,)
            # Do conector à descida: o espaço que a curva precisa
            avanco = 0.02 + 0.0006 * dn_individual(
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
            "zc": c.Origin.Z * PE,
            "boca": boca, "sentido": (v.X, v.Y), "angulo": angulo,
            "dn": esg.dn_conector(a) or regras.dn_min_ramal(nome) or 0,
            "sanita": regras.e_sanita(nome),
            "sala": s["id"] if s else None,
            "simultaneo": esg.uso_simultaneo(a) is True}

    return lidos


# ============================================================
# PROPOR
# ============================================================

def dn_individual(a):

    dn = 75 if a["dn"] == 63 else a["dn"]

    if not regras.RAMAL_MEIA_SECCAO:
        return dn

    return max(dn, regras.dn_comercial(rpae.d_rni(
        a["q"], inclinacao=regras.INCLINACAO, rugosidade=100)))


def dn_comum(lista):

    """DN de um ramal não individual, com a inclinação que vai ter."""

    return max([dn_individual(a) for a in lista] + [
        regras.dn_comercial(rpae.d_rni(
            q_calculo(lista), inclinacao=regras.INCLINACAO,
            rugosidade=100))])


def dn_queda(lista):

    q = q_calculo(lista)
    return rpae.d_pvc(regras.d_cal_tq(q), "tq") if q > 0 else DN_TQ


def q_calculo(lista):

    sim = [a["q"] for a in lista if a["simultaneo"]]

    return regras.caudal_calculo(
        sum([a["q"] for a in lista]), len(lista), len(sim), sum(sim))


def ramais_pela_parede(casa, piso, cota, quedas, ids=None, antes=(),
                       servem=None):

    """
    Lavatórios, máquinas e lava-louças que chegam ao tubo de queda por
    dentro das paredes do próprio piso. Tira do piso os que conseguir.
    Devolve os ramais e os motivos dos que não conseguiu.
    ids: só estes aparelhos; antes: ramais que já vão por paredes
    servem: função que escolhe as paredes, para seguir uma guia
    """

    feitos, motivos = [], []
    redes = {}
    permitidas = casa.paredes_a_cota(cota + 1.0)
    if servem:
        permitidas = servem(permitidas)

    def paredes(z):
        k = round(z, 1)
        if k not in redes:
            redes[k] = proposta.Paredes(permitidas, casa.vaos_z, z)
        return redes[k]

    candidatos = {}

    for i in sorted(piso if ids is None else ids):

        a = piso[i]
        nome = esg.nome_completo(a["e"]).lower()

        if not a["toco"] or not [n for n in PELA_PAREDE if n in nome]:
            continue

        rede = paredes(a["zc"] - 0.1)
        n, q = rede.encostada(a["boca"], a["sentido"], dn_individual(a))

        if n is None:
            motivos.append("{} (id {}): {}".format(a["nome"], i, q))
            continue

        linha = rede.caminho(q, quedas[a["destino"]]["ponto"],
                             dn_individual(a))

        if linha is None:
            motivos.append("{} (id {}): não há percurso pelas paredes até ao "
                           "{}".format(a["nome"], i, "tubo de queda"))
            continue

        candidatos[i] = {"linha": linha, "eixo": q,
                         "s": regras.comprimento(linha), "rede": rede}

    def partilham(a, b):
        """Se a linha a corre pela mesma parede que a linha b."""
        return [p for p, r in zip(a[:-1], a[1:])
                if regras.distancia(p, r) > 0.05
                and proposta.ao_longo(b, ((p[0] + r[0]) / 2,
                                          (p[1] + r[1]) / 2)) is not None]

    while candidatos:

        chefe = max(sorted(candidatos), key=lambda i: candidatos[i]["s"])
        linha = candidatos[chefe]["linha"]
        destino = piso[chefe]["destino"]
        ids = [chefe] + [
            i for i in sorted(candidatos) if i != chefe
            and piso[i]["destino"] == destino
            and proposta.ao_longo(linha, candidatos[i]["eixo"]) is not None]
        dn_tq = quedas[destino]["dn"]
        solucao = None
        ocupada = [x for x in list(antes) + feitos if partilham(linha, x["linha"])
                   or partilham(x["linha"], linha)]

        if ocupada:
            motivos.append("{} (id {}): já vai outro ramal por essa "
                           "parede".format(piso[chefe]["nome"], chefe))
            candidatos.pop(chefe)
            continue

        # O menor DN que serve com 2%; se passar de DN75, mais inclinação
        while solucao is None and ids:
            seus = [piso[i] for i in ids]
            q = q_calculo(seus)
            minimo = max([dn_individual(a) for a in seus])
            # Só leva o DN do conjunto a partir da primeira junção
            desde = max([candidatos[i]["s"] for i in ids[1:]]
                        or [candidatos[chefe]["s"]])
            fina = 0
            for inc in INCLINACOES:
                dns = [n for n in (50, 75) if minimo <= n <= DN_PAREDE
                       and rpae.calc_h_over_D(q, regras.D_INTERIOR[n], inc)[2]
                       <= regras.H_D_MAX]
                if dns and not candidatos[chefe]["rede"].leva(
                        linha, min(dns), desde):
                    fina = min(dns)
                    dns = []
                if not dns:
                    continue
                dn = min(dns)
                s = dict([(i, proposta.ao_longo(
                    linha, candidatos[i]["eixo"])) for i in ids])
                z0, desce, outros = proposta.cotas_parede(
                    (s[chefe], piso[chefe]["zc"], dn_individual(piso[chefe])),
                    dict([(i, (s[i], piso[i]["zc"], dn_individual(piso[i])))
                          for i in ids if i != chefe]), inc, dn)
                avanco = regras.entrada_45(dn_tq, dn)
                # Acima do pavimento e por cima da saída das sanitas
                if z0 < cota + 0.08:
                    continue
                choque = False
                for a in piso.values():
                    m = proposta.ao_longo(linha, a["ponto"], 0.20) \
                        if a["sanita"] else None
                    if m is not None and m > avanco \
                            and z0 + inc * m - a["zc"] < 0.12:
                        choque = True
                if not choque:
                    solucao = {"dn": dn, "inc": inc, "z0": z0,
                               "desce": desce, "outros": outros, "s": s}
                    break
            if solucao is None and fina:
                # Lado a lado, ou vão todos pela parede ou não vai nenhum
                break
            if solucao is None:
                ids = ids[:-1]

        if solucao is None and ids:
            for i in ids:
                motivos.append("{} (id {}): {} DN{} e a parede é fina de "
                               "mais".format(
                                   piso[i]["nome"], i, "precisa de"
                                   if len(ids) == 1 else
                                   "os {} juntos precisam de".format(
                                       len(ids)), fina))
                candidatos.pop(i)
            continue

        if solucao is None:
            motivos.append("{} (id {}): não há parede que o leve com o DN e a "
                           "inclinação de que precisa".format(
                piso[chefe]["nome"], chefe))
            candidatos.pop(chefe)
            continue

        solucao.update({"grupo": {"ids": ids, "sanitas": False,
                                  "destino": destino},
                        "linha": linha, "cota": cota, "chefe": chefe,
                        "eixos": dict([(i, candidatos[i]["eixo"])
                                       for i in ids])})
        feitos.append(solucao)

        for i in ids:
            candidatos.pop(i)

    return feitos, motivos


def sanitas_pela_parede(casa, piso, cota, quedas, feitos, ids=None,
                        servem=None):

    """
    O mesmo para as sanitas de cada compartimento: vão todas pela parede ou
    nenhuma. Tira do piso as que conseguir; feitos são os outros ramais
    que já vão pela parede. Devolve os ramais e os motivos.
    Com servem, as sanitas (ids) são as de uma guia e vão num só ramal.
    """

    novos, motivos, grupos = [], [], {}

    for i in sorted(piso if ids is None else ids):
        if piso[i]["sanita"]:
            grupos.setdefault((piso[i]["destino"], None if servem else
                               piso[i]["sala"]), []).append(i)

    permitidas = casa.paredes_a_cota(cota + 1.0)
    if servem:
        permitidas = servem(permitidas)

    for destino, sala in sorted(grupos, key=str):

        ids = grupos[(destino, sala)]
        seus = dict([(i, piso[i]) for i in ids])
        q = quedas[destino]
        dn = dn_individual(seus[ids[0]]) if len(ids) == 1 else dn_comum(
            list(seus.values()))
        zc = min([a["zc"] for a in seus.values()])
        x, porque = None, "saída vertical"

        if not [a for a in seus.values() if not a["toco"]]:
            rede = proposta.Paredes(permitidas, casa.vaos_z, zc)
            x, porque = proposta.sanitas_na_parede(rede, dict([
                (i, {"boca": a["boca"], "sentido": a["sentido"],
                     "zc": a["zc"], "dn": dn_individual(a)})
                for i, a in seus.items()]), q["ponto"], dn, q["dn"])

        if x:
            inc = regras.INCLINACAO
            x.update({"dn": dn, "inc": inc, "desce": 0.0, "mais": 0.0,
                      "cota": cota, "z0": zc - inc * x["s"][x["chefe"]],
                      "grupo": {"ids": ids, "sanitas": True,
                                "destino": destino}})
            entrada = regras.entrada_45(q["dn"], dn)
            # As forquilhas dos outros ramais ficam por cima desta
            for o in feitos + novos:
                if o["grupo"]["destino"] != destino:
                    continue
                e = regras.entrada_45(q["dn"], o["dn"])
                ha = (o["z0"] - (1 - o["inc"]) * e) - (
                    x["z0"] - (1 - inc) * entrada)
                preciso = (regras.FORQUILHAS.get(
                    (q["dn"], o["dn"]), (100, 0, 0))[0]
                    + regras.FORQUILHAS.get(
                        (q["dn"], dn), (0, 160, 0))[1] + 20) / 1000.0
                x["mais"] = max(x["mais"], preciso - ha)
            if x["z0"] - dn / 2000.0 < cota + 0.01:
                x, porque = None, "com 2% o tubo chegava ao pavimento"
            elif x["mais"] > min(x["sobra"], 0.12):
                x, porque = None, ("não há altura para entrar no tubo de "
                                   "queda por baixo do outro ramal")

        if x is None:
            motivos.append((destino, cota, "{}: {}".format(", ".join(
                ["{} (id {})".format(piso[i]["nome"], i) for i in ids]),
                porque)))
            continue

        novos.append(x)
        for i in ids:
            piso.pop(i)

    return novos, motivos


def falta_ate_queda(dn_tq, dn):

    """Da última junção de um ramal comum até ao tubo de queda (m)."""

    return regras.entrada_45(dn_tq, dn) + (
        regras.CURVA_45.get(dn, 110) + 80) / 1000.0


def ler_guias(cima, piso0, cotas_cima, quedas):

    """
    Para cada guia, o tubo de queda e os aparelhos que lhe ligam. Quem é de
    uma guia fica com "guia". Devolve (guias, avisos graves).
    """

    if "guias" not in lido:
        lido["guias"] = guias.ler(doc)
    lidas, problemas = lido["guias"][0], list(lido["guias"][1])
    boas = []

    for g in lidas:
        g = dict(g)
        g["nome"] = "guia de RNI (id {})".format(g["id"])
        g["ids"] = []
        if not g["trocos"]:
            problemas.append("{}: {}".format(g["nome"], g["erro"]))
            continue
        g["cota"] = min([piso0] + cotas_cima, key=lambda c: abs(c - g["z"]))
        if g["cota"] not in cotas_cima:
            problemas.append("{}: está no piso térreo, onde cada aparelho vai "
                             "direto à caixa. Ignorada".format(g["nome"]))
            continue
        boas.append(g)

    def dist(a, g):
        return min([rpae_guias.dist_linha(a["ponto"], t)
                    for t in g["trocos"]])

    # Cada aparelho por ligar vai para a guia do seu tipo mais próxima. Com
    # uma guia errada também: fica por ligar até ela estar certa
    for i in sorted(cima):
        a = cima[i]
        a["guia"] = None
        if a["conector"].IsConnected:
            continue
        perto = [(dist(a, g), n) for n, g in enumerate(boas)
                 if g["cota"] == a["cota"]
                 and g["negras"] in (a["sanita"], None)]
        if perto and min(perto)[0] <= rpae_guias.LONGE:
            boas[min(perto)[1]]["ids"].append(i)

    prontas = []

    for g in boas:
        if not g["ids"] and g["erro"]:
            problemas.append("{}: {}".format(g["nome"], g["erro"]))
            continue
        if not g["ids"]:
            outros = [a for a in cima.values() if a["cota"] == g["cota"]
                      and not a["conector"].IsConnected
                      and a["sanita"] != g["negras"]
                      and dist(a, g) <= rpae_guias.LONGE]
            texto = "{}: não há {} por ligar a menos de {:.0f} m".format(
                g["nome"], "sanitas" if g["negras"] else "águas de sabão",
                rpae_guias.LONGE)
            if outros:
                texto += ". Há {}: confirmar o parâmetro {}".format(
                    "águas de sabão" if g["negras"] else "sanitas",
                    guias.PARAM_NEGRAS)
            problemas.append(texto)
            continue
        prontas.append(g)
        for i in g["ids"]:
            cima[i]["guia"] = g
        if g["erro"]:
            continue
        # Jusante é a ponta mais perto de um tubo de queda
        longe, i, virar = min([(regras.distancia(
            g["linha"][v], ponto_em(
                quedas[i], cota_suspensa(g["cota"]))), i, v == 0)
            for i in quedas for v in (0, -1)])
        if virar:
            g["linha"] = g["linha"][::-1]
        g["destino"] = i
        for k in g["ids"]:
            cima[k]["destino"] = i
        if longe > rpae_guias.LONGE:
            g["erro"] = ("a ponta fica a {:.2f} m do tubo de queda mais "
                         "próximo. Levá-la até {:.0f} m dele".format(
                             longe, rpae_guias.LONGE))

    return prontas, problemas


def seguir_guias(piso, cota, quedas, prontas):

    """
    Os ramais suspensos das guias deste piso, para os aparelhos que não
    foram pela parede. Tira-os do piso. Devolve (ramais, linhas em planta).
    """

    r, linhas = [], []

    for g in sorted(prontas, key=lambda g: (bool(g["negras"]),
                                            str(g["id"]))):
        ids = [i for i in g["ids"] if i in piso]
        if g["cota"] != cota or not ids:
            continue
        seus = dict([(i, piso.pop(i)) for i in ids])
        if g["erro"]:
            continue
        q = quedas[g["destino"]]
        regras.RETO_MIN[0] = 0.17 if g["negras"] else 0.12
        try:
            x = rpae_guias.ramal(
                dict([(i, seus[i]["ponto"]) for i in ids]), g["ate"],
                linhas, falta_ate_queda(q["dn"], dn_comum(seus.values()))
                + 0.01)
        except rpae_guias.GuiaInvalida as e:
            g["erro"] = str(e)
            continue
        linhas += [t["linha"] for t in x["trocos"]]
        linhas += list(x["individuais"].values())
        r.append({"grupo": {"ids": ids, "sanitas": g["negras"],
                            "destino": g["destino"]},
                  "r": x, "cota": cota, "guia": g})

    return r, linhas


def preparar_guia(casa, g, cima, quedas):

    """
    Leva a guia até ao tubo de queda e diz por que paredes corre
    (g["servem"], ou None se não for por dentro delas).
    """

    g["servem"] = None
    if g["erro"]:
        return
    q = quedas[g["destino"]]
    seus = [cima[i] for i in g["ids"]]
    dn = dn_comum(seus)
    reto = regras.entrada_45(q["dn"], dn) + 0.02
    curva = regras.CURVA_45.get(dn, 110) / 1000.0
    try:
        g["ate"] = rpae_guias.endireitar(rpae_guias.ate_queda(
            g["linha"], q["ponto"], reto + 2 * curva,
            reto + curva + regras.CURVA_90.get(dn, 160) / 1000.0))
    except rpae_guias.GuiaInvalida as e:
        g["erro"] = str(e)
        return

    todas = casa.paredes_a_cota(g["cota"] + 1.0)
    minhas = rpae_guias.nas_paredes(g["ate"], todas)
    if not minhas:
        return
    # E as que levam cada aparelho até à guia
    rede = proposta.Paredes(todas, [], 0)
    for a in seus:
        x = rede.atras(a["boca"], a["sentido"]) if a["toco"] else None
        if x:
            minhas.append(rede.paredes[x[1]])
    g["servem"] = lambda paredes: [w for w in paredes if w in minhas]


def cruzamentos_das_guias(ramais, cima, dn_de):

    """Ramais que passam à mesma altura de um que segue uma guia."""

    r = []

    def linhas(x):
        fim = x["fim"]
        return [(a[:2] + (x["z"] + regras.INCLINACAO * regras.distancia(
            a, fim),), b[:2] + (x["z"] + regras.INCLINACAO
                                * regras.distancia(b, fim),))
                for a, b in linhas_do_ramal(x)]

    for n, x in enumerate(ramais):
        for y in ramais[n + 1:]:
            if x["cota"] != y["cota"] or not (x.get("guia")
                                              or y.get("guia")):
                continue
            preciso = (dn_de(x) + dn_de(y)) / 2000.0 + 0.02
            for dz in rpae_guias.cruzamentos(linhas(x), linhas(y)):
                if dz < preciso:
                    r.append("{} e {} cruzam-se com {:.0f} cm entre eixos e "
                             "precisam de {:.0f}: mudar uma das guias".format(
                                 nome_ramal(x, cima), nome_ramal(y, cima),
                                 dz * 100, preciso * 100))
                    break
    return r


def nome_ramal(x, cima):

    i = x["grupo"]["ids"][0]
    return x["marca"] or "{} (id {})".format(cima[i]["nome"], i)


def rede_pluvial(piso0):

    """(centros das caixas, tubos enterrados) dos pluviais já no modelo."""

    tubos = []
    for t in plu.tubos(doc):
        o = [(c.Origin.X * PE, c.Origin.Y * PE, c.Origin.Z * PE)
             for c in esg.conectores(t)]
        if len(o) == 2 and min(o[0][2], o[1][2]) < piso0:
            tubos.append((o[0], o[1], t.Diameter * PE / 2))
    return [metros(c.Location.Point) for c in plu.caixas(doc)], tubos


def por_baixo_dos_pluviais(d):

    """
    Os domésticos passam por baixo dos pluviais, sempre que possível: acerta
    as cotas e, se for preciso descer a caixa de ramal, diz quanto. Avisa do
    que ainda bater ou passar por cima.
    """

    d["abaixar"] = 0.0
    tubos = getattr(d["terreno"], "tubos", [])
    if not tubos:
        return

    # Tudo o que vai enterrado até uma caixa: tubos de queda e aparelhos
    nome = dict(d["marca"])
    pes = {}
    for i, q in d["quedas"].items():
        pes[i] = {"ponto": q["ponto"], "dn": q["dn"], "caixa": q["caixa"]}
        nome[i] = q["marca"]
    for i, a in d["baixo"].items():
        k = "ap {}".format(i)
        pes[k] = {"ponto": a["ponto"], "dn": dn_individual(a),
                  "caixa": a["caixa"]}
        nome[k] = "{} (id {})".format(a["nome"], i)
    raiz = d["cotas"][d["final"]]["soleira"]
    dns = dict([(c, 160) for c in d["pai"]])

    def maus(cotas):
        s = outra_rede.segmentos(d["pontos"], d["pai"], cotas, pes, dns)
        return (sorted(set([n for n, m in outra_rede.conflitos(s, tubos)])),
                sorted(set([n for n, m in outra_rede.trocados(
                    s, tubos, outra_rede.ABAIXO)])))

    def conta(m):
        return len(m[0]), len(m[1])

    atual = maus(d["cotas"])
    # As alturas de uma rede já ligada não se mudam. A caixa de ramal pode
    # ter o tubo até à rua
    if conta(atual) != (0, 0) and not [
            1 for c, e in d["elementos"].items()
            if c != d["final"] and esg.ligacoes_caixa(doc, e)[0]]:
        # Cabendo com esta altura, é só acertar as inclinações
        k, falta = outra_rede.acertar_cotas(
            d["pontos"], d["tampas"], d["pai"], d["ordem"], raiz, pes, {},
            tubos, outra_rede.ABAIXO, dns)
        if falta < 0.001 and conta(maus(k)) < conta(atual):
            d["cotas"], atual = k, maus(k)
        if conta(atual) != (0, 0):
            x = outra_rede.escolher_cotas(
                d["pontos"], d["tampas"], d["pai"], d["ordem"], raiz, pes, {},
                tubos, outra_rede.ABAIXO, 0.0, outra_rede.ABAIXAR_MAX, dns)
            if x["falta"] < 0.001 and conta(maus(x["cotas"])) < conta(atual):
                d["abaixar"] = x["mudou"]

    for c, j in d["pai"].items():
        if j is not None:
            m = d["terreno"].lado_errado(d["pontos"][c], d["pontos"][j])
            if m > outra_rede.AVISO_LADO:
                avisos.append("{}: {:.1f} m por fora da rede pluvial. Não "
                              "houve sítio junto à casa".format(nome[c], m))
    for i in atual[0]:
        d["problemas"].append("{}: bate num tubo pluvial. Ver em 3D".format(
            nome[i]))
    for i in atual[1]:
        if i not in atual[0]:
            avisos.append("{}: passa por cima de um tubo pluvial".format(
                nome[i]))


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
        cima, [x["ponto"] for q in quedas.values()
               for x in q["prumadas"]],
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
        ep, tubos_ep = rede_pluvial(piso0)
        lido["terreno"] = (outra_rede.ComOutraRede(
            salas0, muros, proposta.MEIA_NOVA, ep, tubos_ep)
            if ep or tubos_ep
            else proposta.Terreno(salas0, muros, proposta.MEIA_NOVA))
    terreno = lido["terreno"]
    if quedas:
        for a in cima.values():
            a["destino"] = min(quedas, key=lambda i: regras.distancia(
                a["ponto"], ponto_em(quedas[i], cota_suspensa(a["cota"]))))
    prontas, problemas = ler_guias(cima, piso0, cotas_cima, quedas) \
        if quedas else ([], [])
    for i in quedas:
        q = quedas[i]
        q["calculo"] = q["dn"] = dn_queda(
            [a for a in cima.values() if a["destino"] == i])
        if q["tubos"]:
            # Fica com o DN do cálculo. Um maior mantém-se até DN125, que
            # pode ser para cumprir os 10 x DN; acima não há forquilhas.
            # Com ramais já ligados não se mexe: conta o que lá está
            if q["presa"]:
                q["dn"] = q["real"]
            elif q["maior"] <= DN_TQ_FORQUILHA:
                q["dn"] = max(q["dn"], q["maior"])
        q["limite"] = regras.DIST_TQ_CAIXA * q["dn"] / 1000.0
    for g in prontas:
        preparar_guia(casa, g, cima, quedas_em(
            quedas, cota_suspensa(g["cota"])))
    # Percurso possível com a altura da caixa de ramal, para os ramais
    # ainda passarem por baixo da laje
    alcance = ((piso0 - LAJE - DN_COLETOR / 1000.0 - proposta.SOB_LAJE
                - regras.PASSO_ALTURA) - (tampas[final] - altura)
               ) / (regras.INCLINACAO * 1.1)
    ids_q = list(quedas)
    dentro, sem_sitio = proposta.caixas_interiores(
        [(quedas[i]["ponto"], quedas[i]["limite"]) for i in ids_q], fixas,
        terreno, salas0, casa.paredes_a_cota(piso0 + 1.0),
        [a["ponto"] for a in baixo.values()], fixas[final])
    for n in sem_sitio:
        problemas.append("o tubo de queda em ({:.2f}; {:.2f}) está no "
                         "interior e não há sítio para uma caixa a menos de "
                         "{:.2f} m: pôr a caixa à mão ou mudar o tubo".format(
                             *(quedas[ids_q[n]]["ponto"]
                               + (quedas[ids_q[n]]["limite"],))))
    com_dentro = dict(fixas)
    com_dentro.update(dentro)
    pontos = proposta.propor_caixas(
        com_dentro, final, saida_final,
        [(q["ponto"], q["limite"]) for q in quedas.values()],
        [a["ponto"] for a in baixo.values()], terreno, alcance, len(dentro))
    for c in dentro:
        tampas[c] = piso0

    pai, ordem, saidas, custo = proposta.ligar(
        pontos, final, saida_final, terreno)

    sem_terreno = 0

    for c in pontos:
        if c not in tampas:
            z = casa.tampa(pontos[c], piso0)
            if z is None:
                z = piso0 - ABAIXO_PISO
                sem_terreno += 1
            tampas[c] = z

    if sem_terreno:
        avisos.append("sem toposolid em {} caixas: tampa {:.2f} m abaixo do "
                      "piso 0, à cota {:.2f}".format(
                          sem_terreno, ABAIXO_PISO, piso0 - ABAIXO_PISO))

    cotas = regras.cotas_caixas(pontos, tampas, pai, ordem,
                                tampas[final] - altura, folga=FOLGA_CAIXAS)
    numeros = regras.numerar_caixas(pontos, pai, final)
    marca = dict([(c, proposta.marca("ED", n + 1))
                  for n, c in enumerate(numeros)])

    # Destino de cada tubo de queda e de cada aparelho do piso térreo
    for q in quedas.values():
        q["caixa"] = proposta.destino(
            q["ponto"], q["limite"], pontos, saidas)[1]
        q["topo"], q["saida"] = casa.saida(ponto_em(q, 9999.0))
        if q["topo"] is None:
            q["topo"] = max(cotas_cima or [piso0]) + 3 \
                + regras.SAIDA_COBERTURA
            q["saida"] = "sem cobertura no modelo: confirmar à mão"
        if q["tubos"]:
            q["alto"] = max([x["z1"] for x in q["prumadas"]])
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
    parede = []
    motivos = []
    sanitas = []

    if quedas:
        for cota in cotas_cima:
            # Com desvio, a posição depende da altura a que se entra
            na_parede = quedas_em(quedas, cota + 0.20)
            alvos = dict([(i, ponto_em(quedas[i], cota_suspensa(cota)))
                          for i in quedas])
            piso = dict([(i, cima[i]) for i in cima
                         if cima[i]["cota"] == cota])
            # Primeiro as guias. As sanitas ficam no fim, por contarem para
            # os outros lhes passarem por cima
            minhas = [g for g in prontas if g["cota"] == cota]
            livres = [i for i in piso if not piso[i]["guia"]]
            deste = []
            for sanitas_ in (False, True):
                for g in minhas + [None]:
                    if g and (g["negras"] != sanitas_ or not g["servem"]):
                        continue
                    ids = g["ids"] if g else livres
                    servem = g["servem"] if g else None
                    if sanitas_:
                        novos, porque = sanitas_pela_parede(
                            casa, piso, cota, na_parede, deste, ids, servem)
                        sanitas += porque
                    else:
                        novos, porque = ramais_pela_parede(
                            casa, piso, cota, na_parede, ids, deste, servem)
                        motivos += porque
                    for x in novos:
                        x["guia"] = g
                        for i in x["grupo"]["ids"]:
                            piso.pop(i, None)
                    deste += novos
                    livres = [i for i in livres if i in piso]
            parede += deste
            # Os ramais passam no teto do piso de baixo: contam os
            # compartimentos e as paredes desse piso
            abaixo = [c for c in [piso0] + cotas_cima if c < cota - 0.5]
            abaixo = abaixo[-1] if abaixo else piso0
            pols = [s["pol"] for s in casa.no_piso(abaixo)]
            regras.usar_piso(
                casa.paredes_da_casa(casa.no_piso(abaixo), abaixo)[0],
                lambda p: bool([1 for pol in pols
                                if proposta.dentro(p, pol)]))
            novos, linhas = seguir_guias(piso, cota, quedas, minhas)
            ramais += novos
            for g, r in regras.tracar_piso(piso, alvos, linhas) \
                    if piso else []:
                ramais.append({"grupo": g, "r": r, "cota": cota})

    n = 0
    alturas = {}

    for x in sorted(parede, key=lambda x: quedas[
            x["grupo"]["destino"]]["marca"]):
        x["marca"] = ""
        if len(x["grupo"]["ids"]) > 1:
            n += 1
            x["marca"] = proposta.marca("RNI", n)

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

    for g in prontas:
        if g["erro"]:
            problemas.append("{}: {}. Fica como está, com {} por ligar".format(
                g["nome"], g["erro"], ", ".join(
                    ["{} (id {})".format(cima[i]["nome"], i)
                     for i in g["ids"]])))
    for x in ramais:
        x["fim"] = ponto_em(quedas[x["grupo"]["destino"]],
                            cota_suspensa(x["cota"]))
    problemas += cruzamentos_das_guias(ramais, cima, lambda x: dn_comum(
        [cima[i] for i in x["grupo"]["ids"]]))

    for c in dentro:
        s = proposta.compartimento(dentro[c], salas0)
        avisos.append("{}: caixa no interior da casa, em {}, porque o tubo de "
                      "queda está longe do exterior. Tampa estanque; confirmar "
                      "o sítio".format(marca[c], s["nome"] if s else "?"))

    d = {"dentro": dentro, "guias": prontas, "problemas": problemas,
            "todos": todos, "baixo": baixo, "cima": cima, "piso0": piso0,
            "elementos": elementos, "final": final, "pontos": pontos,
            "tampas": tampas, "pai": pai, "saidas": saidas, "cotas": cotas,
            "numeros": numeros, "marca": marca,
            "terreno": terreno, "publica": publica,
            "quedas": quedas, "ordem_q": ordem_q, "ramais": ramais,
            "parede": parede, "motivos": motivos, "sanitas": sanitas,
            "casa": casa, "cotas_cima": cotas_cima, "ordem": ordem}
    por_baixo_dos_pluviais(d)
    return d


# ============================================================
# MOSTRAR
# ============================================================

def ate_publica(d):

    """(comprimento do tubo, inclinação) até à caixa pública, ou None."""

    if d["publica"] is None:
        return None

    p, f = d["publica"], d["final"]
    face = proposta.MEIA_NOVA
    if f in d["elementos"]:
        face = face_da_caixa(d["elementos"][f])
    L = regras.distancia(d["pontos"][f], metros(p.Location.Point)) \
        - face - face_da_caixa(p) + 0.05
    fundo = p.Location.Point.Z * PE - esg.altura_caixa(doc, p)
    return L, (d["cotas"][f]["soleira"] - fundo) / L


def dn_coletores(d):

    """DN do tubo que sai de cada caixa; nunca diminui para jusante."""

    r, chega = {}, dict([(c, []) for c in d["numeros"]])

    for a in d["baixo"].values():
        chega[a["caixa"]].append(a)
    for a in d["cima"].values():
        if a.get("destino") in d["quedas"]:
            chega[d["quedas"][a["destino"]]["caixa"]].append(a)

    for c in d["numeros"]:
        i = d["cotas"][c]["inclinacao"]
        if c == d["final"]:
            i = (ate_publica(d) or (0, None))[1]
        i = min(max(i or regras.INCLINACAO, regras.INCLINACAO_MIN),
                regras.INCLINACAO_MAX)
        q = q_calculo(chega[c]) if chega[c] else 0.0
        dn = DN_COLETOR
        if q > 0:
            dn = max(dn, regras.dn_comercial(rpae.d_rni(
                q, inclinacao=i, rugosidade=100), "colector"))
        r[c] = max([dn] + [r[k] for k in r if d["pai"][k] == c]
                   + [k["dn"] for k in d["quedas"].values()
                      if k["caixa"] == c])
        j = d["pai"][c]
        if j is not None:
            chega[j] = chega[j] + chega[c]

    return r


def altura_dos_tetos(d):

    """
    Por compartimento, o ponto mais baixo dos ramais que lá passam e se
    fica por cima do teto falso.
    """

    casa, r = d["casa"], {}

    for x in d["ramais"]:
        abaixo = [c for c in [d["piso0"]] + d["cotas_cima"]
                  if c < x["cota"] - 0.5]
        piso = abaixo[-1] if abaixo else d["piso0"]
        seus = [d["cima"][i] for i in x["grupo"]["ids"]]
        dn = dn_comum(seus) if x["marca"] else max(
            [dn_individual(a) for a in seus])
        fim = x["fim"]
        for a, b in linhas_do_ramal(x):
            n = max(int(regras.distancia(a, b) / 0.25), 1)
            for k in range(n + 1):
                p = (a[0] + (b[0] - a[0]) * k / n,
                     a[1] + (b[1] - a[1]) * k / n)
                z = x["z"] + regras.INCLINACAO * regras.distancia(p, fim) \
                    - dn / 2000.0
                for s in casa.no_piso(piso):
                    if proposta.dentro(p, s["pol"]):
                        if s["id"] not in r or z < r[s["id"]][0]:
                            r[s["id"]] = (z, p, s["nome"], piso, x["cota"],
                                          x["marca"] or seus[0]["nome"])
                        break

    print("")
    print("ALTURA PARA O TETO FALSO")

    if not r:
        print("nenhum ramal por baixo da laje")

    for k in sorted(r, key=lambda k: r[k][0] - r[k][3]):
        z, p, nome, piso, cota, qual = r[k]
        texto = "{} | {} | tubo a {:.2f} m do pavimento".format(
            nome, qual, z - piso)
        teto = casa.teto(p, piso + 1.5, cota)
        if teto is None:
            texto += " | sem teto falso no modelo"
        else:
            texto += " | teto falso a {:.2f}".format(teto - piso)
            if z < teto + 0.02:
                texto += " | NÃO CABE"
                avisos.append("{}: {} não cabe no teto falso, faltam "
                              "{:.2f} m".format(nome, qual, teto + 0.02 - z))
        print(texto)


def coletores_soltos(d):

    """Coletores já no modelo que deixaram de chegar à caixa seguinte."""

    for c in d["numeros"]:
        e = d["elementos"].get(c)
        j = d["pai"][c]
        jus = d["elementos"].get(j) if j is not None else d["publica"]
        saidas = esg.ligacoes_caixa(doc, e)[0] if e is not None else []
        if not saidas or (j is None and jus is None):
            continue
        chegam = [] if jus is None else [
            x.Id for x in esg.ligacoes_caixa(doc, jus)[1]]
        if not [x for x in saidas if x.Id in chegam]:
            graves.append("o tubo que sai da {} já não chega à caixa seguinte. "
                          "Usar o botão 4 a manter as caixas e correr este "
                          "outra vez".format(d["marca"][c]))


def escrever(d):

    marca, cotas, pontos = d["marca"], d["cotas"], d["pontos"]
    d["dns"] = dn_coletores(d)
    graves[:] = d["problemas"]
    coletores_soltos(d)

    print("CAIXAS, de montante para jusante")

    for c in d["numeros"]:

        x = cotas[c]
        texto = "{} | {} | topo {:.2f} | fundo {:.2f} | altura {:.2f}".format(
            "{} ({:.2f}; {:.2f})".format(marca[c], *pontos[c]),
            "caixa de ramal" if c == d["final"] else
            "já no modelo" if c in d["elementos"] else
            "nova, no interior" if c in d["dentro"] else "nova",
            d["tampas"][c], x["soleira"], x["altura"])
        j = d["pai"][c]
        problemas = regras.avisos_caixa(x)

        if j is not None:
            texto += " | para {} | L {:.2f} m | i {:.1f}% | DN{}".format(
                marca[j], x["comprimento"], (x["inclinacao"] or 0) * 100,
                d["dns"][c])
            if not regras.entra_bem(pontos[j], pontos[c], d["saidas"][j]):
                problemas.append("entra em {} com menos de 90°".format(
                    marca[j]))
            e = d["elementos"].get(c)
            # Sem tubo de saída, o script acerta a altura sozinho
            if e is not None and esg.ligacoes_caixa(doc, e)[0] and abs(
                    esg.altura_caixa(doc, e) - x["altura"]) > 0.01:
                problemas.append(
                    "tem {:.2f} m de altura, precisa de {:.2f}".format(
                        esg.altura_caixa(doc, e), x["altura"]))

        if (c not in d["elementos"] and c not in d["dentro"]
                and x["altura"] > 1.0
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
        fundo = p.Z * PE - esg.altura_caixa(doc, d["publica"])
        L, i = ate_publica(d)
        print("{} -> caixa pública | fundo {:.2f} | L {:.2f} m | "
              "i {:.1f}% | DN{}".format(marca[f], fundo, L, i * 100,
                                        d["dns"][f]))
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
        dn = q["dn"]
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

        if q["tubos"] and q["alto"] > q["topo"] - 0.01:
            print("    saída à cota {:.2f}, a que já tem; o mínimo é {:.2f}, "
                  "{}".format(q["alto"], q["topo"], q["saida"]))
        else:
            print("    saída à cota {:.2f}, {}{}".format(
                q["topo"], q["saida"], ". Sobe {:.2f} m".format(
                    q["topo"] - q["alto"]) if q["tubos"] else ""))
        if len(q.get("prumadas") or []) > 1:
            print("    com desvio: {} prumadas".format(len(q["prumadas"])))
        if q["tubos"] and dn != q["real"]:
            print("    está em DN{}, passa a DN{}".format(q["real"], dn))
        elif q["tubos"] and dn > q["calculo"]:
            print("    o cálculo pede DN{}, fica o que lá está".format(
                q["calculo"]))
        elif q["tubos"] and dn < q["calculo"]:
            graves.append("{} está em DN{} e precisa de DN{}, mas já tem "
                          "ramais ligados: usar os botões 2 e 3".format(
                              q["marca"], dn, q["calculo"]))
        if dist > maximo + 0.005:
            graves.append("{} está a {:.2f} m da {} e o máximo é {:.2f} m "
                          "(10 x DN)".format(q["marca"], dist, marca[c],
                                             maximo))
        elif c not in d["elementos"]:
            # A caixa que o servia foi mudada para longe?
            perto = sorted([(regras.distancia_a_face(
                q["ponto"], pontos[k], *esg.meia_largura(e)), k)
                for k, e in d["elementos"].items() if k != d["final"]])
            if perto and maximo < perto[0][0] < 6.0:
                graves.append(
                    "{} está a {:.2f} m da caixa que já lá está ({}), e o "
                    "máximo é {:.2f} m (10 x DN). Para cumprir, o script põe "
                    "mais uma caixa, {}".format(
                        q["marca"], perto[0][0], esg.marca_de(
                            d["elementos"][perto[0][1]]) or "sem marca",
                        maximo, marca[c]))
        if not regras.entra_bem(pontos[c], q["ponto"], d["saidas"][c]):
            graves.append("{} entra em {} com menos de 90°".format(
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
    print("RAMAIS PELA PAREDE")

    for x in d["parede"]:
        g = x["grupo"]
        print("{} | {} | {} | DN{} | {:.0f}% | {:.2f} m | {}{}".format(
            x["marca"] or "individual", d["quedas"][g["destino"]]["marca"],
            "sanitas" if g["sanitas"] else "águas de sabão", x["dn"], x["inc"] * 100, regras.comprimento(x["linha"]),
            ", ".join(["{} (id {})".format(d["cima"][i]["nome"], i)
                       for i in g["ids"]]),
            " | segue a guia" if x.get("guia") else ""))

    if not d["parede"]:
        print("nenhum")

    for m in d["motivos"]:
        print("Por baixo da laje, e não pela parede: " + m)

    for destino, cota, m in d["sanitas"]:
        # Sem as sanitas no teto, as águas de sabão ocupam o lugar delas
        sobem = [x for x in d["ramais"] if x["grupo"]["destino"] == destino
                 and x["cota"] == cota and not x["grupo"]["sanitas"]]
        print("Por baixo da laje, e não pela parede: {}{}".format(
            m, ". Pela parede, {} podia subir {:.2f} m".format(
                sobem[0]["marca"] or "o ramal de águas de sabão",
                ENTRE_RAMAIS) if sobem else ""))

    print("")
    print("RAMAIS SUSPENSOS")

    for x in sorted(d["ramais"], key=lambda x: (x["marca"] == "",
                                                x["marca"])):

        g = x["grupo"]
        seus = [d["cima"][i] for i in g["ids"]]
        dns = [dn_comum(seus)] if x["marca"] else [
            dn_individual(a) for a in seus]
        print("{} | {} | {} | DN{} | {}{}".format(
            x["marca"] or "individual", d["quedas"][g["destino"]]["marca"],
            "sanitas" if g["sanitas"] else "águas de sabão", max(dns),
            ", ".join(["{} (id {})".format(d["cima"][i]["nome"], i)
                       for i in g["ids"]]),
            " | segue a guia" if x.get("guia") else ""))
        if x["r"]["conflitos"]:
            avisos.append("{}: cruza outro ramal em planta, confirmar as "
                          "alturas em 3D".format(
                              x["marca"] or d["cima"][g["ids"][0]]["nome"]))

    usadas = set([a["caixa"] for a in d["baixo"].values()]
                 + [q["caixa"] for q in d["quedas"].values()]
                 + list(d["pai"].values()))
    for c in d["numeros"]:
        if c not in usadas and c != d["final"]:
            graves.append("a {} não recebe nada: apagar ou mudar de "
                          "sítio".format(marca[c]))

    altura_dos_tetos(d)

    if d["quedas"]:
        avisos.append("saídas na cobertura: confirmar chaminés a menos de "
                      "0,50 m (a saída tem de as passar em 0,20 m). Um terraço "
                      "precisa de um Room com Terraço no nome")

    for nome in esg.balnearios([a["e"] for a in d["todos"].values()]):
        avisos.append("{}: aparelhos contados com uso simultâneo".format(
            nome))

    print("")
    for a in graves:
        print("ATENÇÃO: " + a)
    for a in avisos:
        print("AVISO: " + a)


def linhas_do_ramal(x):

    r = []
    for linha in ([t["linha"] for t in x["r"]["trocos"]]
                  + list(x["r"]["individuais"].values())):
        for a, b in regras._segmentos(linha):
            r.append((a + (x["z"],), b + (x["z"],)))
    return r


def joelho(a, p, seguinte):

    """
    Ponto em que a saída do aparelho vira para dentro da parede. A curva
    não aceita mais de 90°: se a parede estiver um pouco torta, vira uns
    milímetros antes do eixo.
    """

    u, b = a["sentido"], a["boca"]
    fundo = (p[0] - b[0]) * u[0] + (p[1] - b[1]) * u[1]
    ate = (seguinte[0] - b[0]) * u[0] + (seguinte[1] - b[1]) * u[1]
    comp = regras.distancia(p, seguinte) or 1.0
    recuo = min(max(0.0, fundo - ate + 0.01 * comp), 0.03)
    fundo -= recuo
    return (b[0] + u[0] * fundo, b[1] + u[1] * fundo, p[2])


def linhas_da_parede(d, x):

    principal, outros = pontos_da_parede(d, x)
    return [s for linha in [principal] + list(outros.values())
            for s in zip(linha[:-1], linha[1:])]


def pontos_da_parede(d, x):

    """
    (linha principal em 3D, {id: ramal em 3D}) de um ramal pela parede.
    """

    seus, chefe, s = d["cima"], x["chefe"], x["s"]
    total = s[chefe]

    def no_eixo(m):
        """Ponto do ramal a m metros do tubo de queda."""
        resto = m
        for a, b in reversed(list(zip(x["linha"][:-1], x["linha"][1:]))):
            comp = regras.distancia(a, b)
            if resto <= comp + 1e-9:
                return (b[0] + (a[0] - b[0]) * resto / comp,
                        b[1] + (a[1] - b[1]) * resto / comp,
                        x["z0"] + x["inc"] * m)
            resto -= comp
        return x["linha"][0] + (x["z0"] + x["inc"] * m,)

    a = seus[chefe]
    principal = [a["boca"] + (a["zc"],), x["linha"][0] + (a["zc"],)]
    if x["desce"] > 0:
        principal.append(no_eixo(total - x["desce"]))
    resto = 0.0
    cantos = []
    for n in range(len(x["linha"]) - 1, 0, -1):
        cantos.insert(0, no_eixo(resto))
        resto += regras.distancia(x["linha"][n - 1], x["linha"][n])
    principal += cantos
    principal[1] = joelho(a, principal[1], principal[2])
    ramais = {}
    for i in x["outros"]:
        b = seus[i]
        if x["grupo"]["sanitas"]:
            # Reto para dentro da parede e 45° na horizontal até ao ramal
            eixo = x["eixos"][i]
            u, m = b["sentido"], regras.distancia(b["boca"], eixo) \
                - x["avanco"]
            ramais[i] = [b["boca"] + (b["zc"],),
                         (b["boca"][0] + u[0] * m, b["boca"][1] + u[1] * m,
                          b["zc"]), no_eixo(s[i] - x["avanco"])]
            continue
        fim = no_eixo(s[i] - x["outros"][i])
        ramais[i] = [b["boca"] + (b["zc"],),
                     joelho(b, x["eixos"][i] + (b["zc"],), fim), fim]
    return principal, ramais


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

    for x in d["parede"]:
        r += linhas_da_parede(d, x)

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


def mudar_com_saida(caixa, tipo, dn):

    """
    Muda o type da caixa. Se já tiver tubo de saída, solta-o, acerta o DN e
    a ponta do lado da caixa, e volta a ligá-lo; a outra ponta fica.
    """

    pares = [(k, o) for k in esg.conectores(caixa) for o in list(k.AllRefs)
             if isinstance(o.Owner, Pipe)]
    tubos = [o.Owner for k, o in pares]
    ondes = [o.Origin for k, o in pares]

    for k, o in pares:
        k.DisconnectFrom(o)

    caixa.ChangeTypeId(tipo.Id)
    if tubos:
        por(caixa, "Diâmetro", dn / 304.8)
    doc.Regenerate()

    for tubo, onde in zip(tubos, ondes):
        sobe = (dn / 304.8 - tubo.Diameter) / 2
        tubo.LookupParameter("Diameter").Set(dn / 304.8)
        doc.Regenerate()
        boca = esg.conectores(caixa)[0]
        ponta = min(esg.conectores(tubo),
                    key=lambda k: k.Origin.DistanceTo(onde))
        ponta.Origin = boca.Origin
        doc.Regenerate()
        for k in esg.conectores(tubo):
            # A soleira do outro lado mantém-se com o DN novo
            if (not k.IsConnected and abs(sobe) > 1e-6
                    and k.Origin.DistanceTo(boca.Origin) > 0.1):
                k.Origin = k.Origin + XYZ(0, 0, sobe)
        doc.Regenerate()
        min(esg.conectores(tubo), key=lambda k: k.Origin.DistanceTo(
            boca.Origin)).ConnectTo(boca)

    doc.Regenerate()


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
            mudar_com_saida(caixas[c], t, d["dns"][c])

        e = caixas[c]

        if c not in com_saida and (c != final or d["publica"] is not None):
            por(e, "Diâmetro", d["dns"][c] / 304.8)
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
        # Com DN diferentes, o que se alinha são as soleiras
        p = jus.LookupParameter("Diâmetro")
        z = eixo_da_caixa(jus)
        if p is not None and p.AsDouble() > 0:
            z += (d["dns"][c] / 1000.0 - p.AsDouble() * PE) / 2
        fim = ponto_xyz((o[0] + (centro[0] - o[0]) * k,
                         o[1] + (centro[1] - o[1]) * k), z)
        t = Pipe.Create(doc, rede.tipo.Id,
                        criador.nivel(doc, fim.Z * PE).Id, a, fim)
        t.SetSystemType(rede.sistema.Id)
        t.LookupParameter("Diameter").Set(d["dns"][c] / 304.8)
        por(t, "Troço", d["marca"][c])
        por(t, "Colector", 1)


def marcar_tq(tubos, marca):

    for t in tubos:
        por(t, "Troço", marca)
        por(t, "Tubo de Queda", 1)
        esg.limpar_mark(t)


def criar_quedas(d, rede, caixas):

    """Prumada e pé até à caixa: é tudo tubo de queda."""

    for i in d["ordem_q"]:

        q = d["quedas"][i]
        c = caixas[q["caixa"]]
        pe = criador.pe_de_tubo(
            q["ponto"] + (q["topo"],), metros(c.Location.Point),
            face_da_caixa(c), eixo_da_caixa(c), regras.INCLINACAO, 0.17)

        if q["tubos"]:
            if q["dn"] != q["real"]:
                rede.mudar_dn(q["tubos"] + q["pe"], q["pecas"], q["dn"])
            # Prumada já no modelo: se estiver solta em baixo, leva o pé
            q["tubos"] = rede.acrescentar_pe(q["tubos"], pe)
            if not rede.subir_topo(q["tubos"], q["topo"]):
                d_bocas.append("{}: o topo já está ligado a outra peça, não o "
                               "subi até {:.2f}".format(q["marca"],
                                                        q["topo"]))
        else:
            q["tubos"] = rede.cadeia(pe, q["dn"])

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
d_bocas = []


def conector(a):

    """Lido de novo: o que foi ligado e desfeito deixa de servir."""

    return esg.conector_esgoto(a["e"])


def descida(a):

    """Do conector do aparelho até à vertical da descida."""

    if a["toco"]:
        return [a["toco"], a["ponto"] + (a["toco"][2],)]
    return [a["ponto"] + (a["zc"],)]


def criar_terreo(d, rede, caixas):

    for i in sorted(d["baixo"]):

        a = d["baixo"][i]

        if conector(a).IsConnected:
            continue

        c = caixas[a["caixa"]]

        def um():
            inicio = descida(a)
            pontos = inicio[:-1] + criador.pe_de_tubo(
                inicio[-1], metros(c.Location.Point), face_da_caixa(c),
                eixo_da_caixa(c), regras.INCLINACAO,
                0.11 if dn_individual(a) < 75 else 0.15)
            tubos = rede.cadeia(pontos, dn_individual(a))
            rede.ligar_aparelho(conector(a), tubos[0])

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


def percurso(linha3, ponto):

    """Metros do ponto até ao fim da linha; None se não estiver nela."""

    resto = 0.0
    for a, b in reversed(list(zip(linha3[:-1], linha3[1:]))):
        if regras.distancia(a, b) > 1e-6 and regras._dist_ponto_seg(
                ponto, a[:2], b[:2]) < 0.03:
            return resto + regras.distancia(ponto, b)
        resto += regras.distancia(a, b)
    return None


def no_percurso(linha3, m):

    """Ponto da linha a m metros do fim."""

    for a, b in reversed(list(zip(linha3[:-1], linha3[1:]))):
        comp = regras.distancia(a, b)
        if comp > 1e-6 and m <= comp + 1e-9:
            return tuple([b[k] + (a[k] - b[k]) * m / comp
                          for k in range(3)])
        m -= comp
    return linha3[0]


def com_entrada_45(linha3, dn_tq, dn, mais=0.0):

    """
    Troca o fim da linha: entra no tubo de queda a descer a 45°.
    mais: metros que desce além do mínimo.
    """

    r = regras.entrada_45(dn_tq, dn) + mais
    a, b = linha3[-2], linha3[-1]
    comp = regras.distancia(a, b)

    if comp < r + regras.CURVA_45.get(dn, 110) / 1000.0:
        raise Exception("o ramal chega ao tubo de queda com {:.2f} m a "
                        "direito e precisa de {:.2f}".format(
                            comp, r + regras.CURVA_45.get(dn, 110) / 1000.0))

    meio = no_percurso([a, b], r)
    return linha3[:-1] + [meio, (b[0], b[1], meio[2] - r)]


def mudar_dn(toda, primeira, dn, dn_comum_, alto):

    """
    Só é ramal comum a partir da primeira junção: o que está antes fica
    com o DN do aparelho. A redução precisa de folga até às curvas.
    alto: cota de onde desce o aparelho, ou None se não houver descida.
    Devolve (pontos, DN de cada troço).
    """

    if dn == dn_comum_:
        return toda, [dn] * (len(toda) - 1)

    vertices = [percurso(toda, v[:2]) for v in toda]
    m, corte = primeira + 0.22, None

    while corte is None and m < max(vertices) - 0.15:
        if min([abs(m - v) for v in vertices]) >= 0.15:
            corte = m
        m += 0.02

    if corte is None:
        if alto is None:
            return toda, [dn_comum_] * (len(toda) - 1)
        # Sem espaço na horizontal: muda na descida do aparelho
        toda = [toda[0][:2] + ((alto + toda[0][2]) / 2,)] + toda
        return toda, [dn_comum_] * (len(toda) - 1)

    k = len([v for v in vertices if v > corte])
    toda = toda[:k] + [no_percurso(toda, corte)] + toda[k:]
    return toda, [dn] * k + [dn_comum_] * (len(toda) - 1 - k)


def arco(linha3, p):

    """(metros até ao fim da linha, distância à linha) do ponto, em 3D."""

    melhor, resto = None, 0.0
    v = criador.xyz(p)

    for a, b in reversed(list(zip(linha3[:-1], linha3[1:]))):
        a, b = criador.xyz(a), criador.xyz(b)
        comp = a.DistanceTo(b)
        if comp > 1e-6:
            s = max(0.0, min(1.0, (v - b).DotProduct(a - b) / comp ** 2))
            dist = v.DistanceTo(b + (a - b).Multiply(s))
            if melhor is None or dist < melhor[1]:
                melhor = (resto + s * comp, dist)
        resto += comp

    return melhor[0] * PE, melhor[1] * PE


def montar(rede, saida, toda, dn, dn_chefe, sitios, alto, inicio, bocas):

    """
    A linha principal de um ramal, do aparelho mais a montante até ao tubo
    de queda, com as bocas de limpeza.

    toda: pontos a partir do ramal; inicio: os que vêm antes, do conector
    sitios: pontos onde entram os outros aparelhos (vazio se for individual)
    bocas: 2, a montante e nas mudanças de direção; 1, só a montante; 0, sem

    Numa boca, a curva dá lugar a uma forquilha a 45°: o troço a jusante
    prolonga-se para trás, com tampão, e o de montante entra de lado.
    Devolve (tubos, linha, metros da primeira junção, tampões).
    """

    if not sitios:
        tubos = rede.cadeia(inicio + toda, dn)
        rede.ligar_aparelho(saida, tubos[0])
        return tubos, toda, 0.0, []

    linha = inicio + toda
    primeira = max([arco(linha, p)[0] for p in sitios])
    dn_antes = regras.dn_forquilha(dn, dn_chefe)

    def lado(ramal):
        """Da curva a 90° que a boca substitui até ao centro da forquilha."""
        return (regras.CURVA_45.get(ramal, 110) + 18 + regras.FORQUILHAS.get(
            (dn, ramal), (0, 0, 160))[2]) / 1000.0 * 0.7071

    def viragem(k):
        a, b, c = [criador.xyz(linha[n]) for n in (k - 1, k, k + 1)]
        u, v = (b - a).Normalize(), (c - b).Normalize()
        return u, v, math.degrees(u.AngleTo(v))

    escolhidas = {}
    if bocas:
        vertices = [(arco(linha, linha[k])[0], k)
                    for k in range(1, len(linha) - 2) if viragem(k)[2] > 20]
        for m, k in sorted(vertices):
            if m <= primeira:
                if bocas > 1:
                    escolhidas[k] = dn
                continue
            preciso = (regras.FORQUILHAS.get((dn, dn_antes), (100, 0, 0))[0]
                       + max([v[1] for x, v in regras.FORQUILHAS.items()
                              if x[0] == dn] or [160]) + 20) / 1000.0
            if viragem(k)[2] > 60:
                preciso += lado(dn_antes)
            if m - primeira >= preciso:
                escolhidas[k] = dn_antes
                break
        if bocas == 1 and not escolhidas:
            raise Exception("não há espaço para a boca de limpeza")

    acima = [k for k in escolhidas if arco(linha, linha[k])[0] > primeira]

    if acima:
        dns = [dn_antes] * acima[0] + [dn] * (len(linha) - 1 - acima[0])
    else:
        dns = mudar_dn(toda, max([percurso(toda, p[:2]) for p in sitios]),
                       dn_chefe, dn, alto)
        linha = inicio + dns[0]
        antes = len(linha) - len(inicio) - len(toda)
        escolhidas = dict([(k + antes, escolhidas[k]) for k in escolhidas])
        dns = [dn_chefe] * len(inicio) + dns[1]

    partes, tampoes, juncoes = [], [], []
    pontos, medidas = [linha[0]], []

    def mais(p, medida):
        pontos.append(p)
        medidas.append(medida)

    for k in range(1, len(linha)):
        if k not in escolhidas:
            mais(linha[k], dns[k - 1])
            continue
        u, v, angulo = viragem(k)
        ramal = escolhidas[k]
        onde = criador.xyz(linha[k])
        if angulo > 60:
            a = lado(ramal) / PE
            q = onde - u.Multiply(a)
            mais((q.X * PE, q.Y * PE, q.Z * PE), dns[k - 1])
            onde = onde + v.Multiply(a)
        juncao = (onde.X * PE, onde.Y * PE, onde.Z * PE)
        mais(juncao, dns[k - 1])
        partes.append((pontos, medidas))
        juncoes.append(juncao)
        q = onde - v.Multiply((regras.FORQUILHAS.get(
            (dn, ramal), (0, 160, 0))[1] / 1000.0 + 0.06) / PE)
        tampoes.append((q.X * PE, q.Y * PE, q.Z * PE))
        pontos, medidas = [tampoes[-1]], []

    partes.append((pontos, medidas))
    feitas = [rede.cadeia(p, m[0], m) for p, m in partes]
    rede.ligar_aparelho(saida, feitas[0][0])

    # Cada parte entra de lado na seguinte
    for n in range(len(juncoes)):
        feitas[n + 1] = rede.entroncar(
            feitas[n + 1], juncoes[n], rede.no_fim(feitas[n], juncoes[n]))
        rede.tampar_em(feitas[n + 1], tampoes[n])

    return ([t for p in feitas for t in p], linha,
            max([arco(linha, p)[0] for p in sitios]), tampoes)


def marcar_rni(tubos, linha, primeira, tampoes, marca, negras):

    for t in tubos:
        c = [criador.ponto(k.Origin) for k in esg.conectores(t)]
        # O bocado com o tampão não leva caudal
        if [1 for p in tampoes for q in c
                if criador.xyz(p).DistanceTo(criador.xyz(q)) * PE < 0.02]:
            continue
        m, dist = arco(linha, tuple([(c[0][n] + c[1][n]) / 2
                                     for n in range(3)]))
        if m < primeira and dist < 0.15:
            por(t, "Troço", marca)
            por(t, "RNI", 1)
            if negras and t.LookupParameter(guias.PARAM_NEGRAS):
                por(t, guias.PARAM_NEGRAS, 1)


def remarcar_rni(aparelhos, marca):

    """Um ramal que já está no modelo só precisa do número certo."""

    vistos, fila = set(), [a["e"] for a in aparelhos]

    while fila:
        e = fila.pop()
        if e.Id in vistos:
            continue
        vistos.add(e.Id)
        if isinstance(e, Pipe):
            tipo = esg.tipo_tubo(e)
            if tipo in ("TQ", "COL"):
                continue
            if tipo == "RNI" and marca:
                por(e, "Troço", marca)
        elif not esg.e_categoria(e, BuiltInCategory.OST_PipeFitting) \
                and len(vistos) > len(aparelhos):
            continue
        for c in esg.conectores(e):
            if c.MEPSystem is None or c.MEPSystem.GetTypeId() \
                    != sistema_esgoto().Id:
                continue
            fila += [o.Owner for o in c.AllRefs
                     if isinstance(o.Owner, Pipe) or esg.e_categoria(
                         o.Owner, BuiltInCategory.OST_PipeFitting)]


def criar_parede(d, rede, x, bocas):

    """Ramal por dentro da parede."""

    seus = d["cima"]

    if [i for i in x["grupo"]["ids"] if conector(seus[i]).IsConnected]:
        remarcar_rni([seus[i] for i in x["grupo"]["ids"]], x["marca"])
        return None

    q = d["quedas"][x["grupo"]["destino"]]
    chefe, dn = x["chefe"], x["dn"]
    principal, outros = pontos_da_parede(d, x)
    toda = com_entrada_45(principal, q["dn"], dn, x.get("mais", 0.0))
    tubos, linha, primeira, tampoes = montar(
        rede, conector(seus[chefe]), toda, dn, dn_individual(seus[chefe]),
        [outros[i][-1] for i in outros], None, [], bocas)
    q["tubos"] = rede.entroncar(q["tubos"], toda[-1],
                                rede.no_fim(tubos, toda[-1]))

    for i in sorted(outros, key=lambda i: -arco(linha, outros[i][-1])[0]):
        t = rede.cadeia(outros[i], regras.dn_forquilha(
            dn, dn_individual(seus[i])))
        rede.ligar_aparelho(conector(seus[i]), t[0])
        tubos = rede.entroncar(tubos, outros[i][-1], t[-1])

    if outros:
        marcar_rni(tubos, linha, primeira, tampoes, x["marca"],
                   x["grupo"]["sanitas"])

    marcar_tq(q["tubos"], q["marca"])
    return len(tampoes)


def criar_ramal(d, rede, x, bocas):

    r, seus = x["r"], d["cima"]
    q = d["quedas"][x["grupo"]["destino"]]
    ids = x["grupo"]["ids"]
    n_bocas = 0

    if [i for i in ids if conector(seus[i]).IsConnected]:
        remarcar_rni([seus[i] for i in ids], x["marca"])
        return None

    dn_rni = dn_comum([seus[i] for i in ids])

    def com_cotas(linha, base):
        """Pontos 3D, a subir para montante a partir da cota base."""
        r3, z = [], base
        for n in reversed(range(len(linha))):
            if n + 1 < len(linha):
                z += regras.INCLINACAO * regras.distancia(
                    linha[n], linha[n + 1])
            r3.insert(0, linha[n] + (z,))
        return r3

    def do_aparelho(i, linha3, dn):
        tubos = rede.cadeia(descida(seus[i]) + linha3, dn)
        rede.ligar_aparelho(conector(seus[i]), tubos[0])
        return tubos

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

        if None in entradas.values():
            raise Exception("há um aparelho que não encontra o ramal")

        # Onde cada um entra, antes de mexer no fim da linha
        sitios = dict([(i, no_percurso(toda, entradas[i])) for i in outros])
        toda = com_entrada_45(toda, q["dn"], dn_rni if outros else dn)

        if outros:
            ultima = min(entradas.values())
            falta = falta_ate_queda(q["dn"], dn_rni)
            if ultima < falta:
                raise Exception(
                    "a última junção fica a {:.2f} m do tubo de queda e "
                    "precisa de {:.2f}: afastar o tubo de queda ou os "
                    "aparelhos".format(ultima, falta))

        inicio = descida(seus[chefe])
        comum, linha3, primeira, tampoes = montar(
            rede, conector(seus[chefe]), toda, dn_rni if outros else dn,
            dn, list(sitios.values()), inicio[-1][2], inicio, bocas)
        n_bocas += len(tampoes)
        feitos.add(chefe)
        q["tubos"] = rede.entroncar(q["tubos"], toda[-1],
                                    rede.no_fim(comum, toda[-1]))

        for i in sorted(outros, key=lambda i: -entradas[i]):
            p = sitios[i]
            linha_i = com_cotas(r["individuais"][i], p[2])
            t = do_aparelho(i, linha_i[:-1] + [p], regras.dn_forquilha(
                dn_rni, dn_individual(seus[i])))
            comum = rede.entroncar(comum, p, t[-1])
            feitos.add(i)

        if outros:
            marcar_rni(comum, linha3, primeira, tampoes, x["marca"],
                       x["grupo"]["sanitas"])

    # Quem entra direto no tubo de queda
    for i in ids:
        if i not in feitos:
            dn = dn_individual(seus[i])
            linha = com_entrada_45(
                com_cotas(r["individuais"][i], x["z"]), q["dn"], dn)
            t = do_aparelho(i, linha, dn)
            q["tubos"] = rede.entroncar(q["tubos"], linha[-1], t[-1])

    marcar_tq(q["tubos"], q["marca"])
    return n_bocas


def sistema_esgoto():

    if "sistema" not in lido:
        lido["sistema"] = criador.por_nome(
            doc, criador.PipingSystemType, esg.SISTEMA)
    return lido["sistema"]


def tubos_e_caixas():

    """Ids de todos os tubos, acessórios e caixas, para ver o que é novo."""

    return set([e.Id for c in (BuiltInCategory.OST_PipeCurves,
                               BuiltInCategory.OST_PipeFitting)
                for e in esg.obter(doc, c)]
               + [c.Id for c in esg.obter_caixas(doc)])


def criar(d):

    if TESTE:
        raise Exception("Com CAIXA_TESTE só se pode ver.")

    rede = criador.Rede(doc)
    rede.saidas = [a["toco"] for g in (d["baixo"], d["cima"])
                   for a in g.values() if a["toco"]]
    antes_disto = tubos_e_caixas()
    caixas = dict(d["elementos"])
    com_saida = set([c for c in caixas
                     if esg.ligacoes_caixa(doc, caixas[c])[0]])

    de_guia = {}
    for g in d["guias"]:
        if not g["erro"]:
            guias.soltar(doc, g)
    criar_caixas(d, caixas, com_saida)
    criar_coletores(d, rede, caixas, com_saida)
    criar_quedas(d, rede, caixas)
    rede.conferir()
    criar_terreo(d, rede, caixas)

    for x in d["parede"] + d["ramais"]:
        nomes = "{} {}".format(x["marca"] or "individual", ", ".join(
            ["{} (id {})".format(d["cima"][i]["nome"], i)
             for i in x["grupo"]["ids"]]))
        q = d["quedas"][x["grupo"]["destino"]]
        antes = list(q["tubos"])
        guia = x.get("guia")
        ja_ha = tubos_e_caixas() if guia else None
        pela_parede = "linha" in x
        linhas = linhas_da_parede(d, x) if pela_parede \
            else linhas_do_ramal(x)

        # As bocas de limpeza ocupam espaço: se não couberem todas, fica só
        # a de montante; e antes o ramal sem boca do que por ligar
        for bocas in ((2, 1, 0) if x["marca"] else (0,)):

            def um():
                f = criar_parede if pela_parede else criar_ramal
                return f(d, rede, x, bocas), True

            feito = tentar(rede, nomes, um, linhas)
            if feito:
                break
            q["tubos"] = list(antes)
            if bocas:
                porque = d_falhas.pop()[1]

        if guia and feito:
            for i in tubos_e_caixas() - ja_ha:
                de_guia[i] = guias.em_texto(guia)
        elif guia:
            guia["erro"] = "não foi montada"

        # None: o ramal já estava no modelo
        if x["marca"] and feito and feito[0] is not None:
            texto = "{}: {} boca(s) de limpeza".format(x["marca"], feito[0])
            if bocas < 2:
                texto += ". Não couberam todas ({}): ver à mão".format(porque)
            d_bocas.append(texto)

    # A guia só sai se tudo o que dependia dela ficou montado
    for g in d["guias"]:
        if not g["erro"]:
            guias.apagar(doc, g)
            d_bocas.append("{}: trocada pelo RNI certo".format(g["nome"]))
        elif g["erro"] == "não foi montada":
            d_bocas.append("{}: ficou no modelo, porque nem tudo se "
                           "montou".format(g["nome"]))

    doc.Regenerate()

    # Conferir antes de gravar
    for c in d["numeros"]:
        n = len(esg.ligacoes_caixa(doc, caixas[c])[0])
        if n != 1 and (c != d["final"] or d["publica"] is not None):
            raise Exception("{} ficou com {} tubos de saída.".format(
                d["marca"][c], n))

    for i in tubos_e_caixas() - antes_disto:
        esg.marcar_criado(doc.GetElement(i), de_guia.get(i, ""))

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

    # Sem isto a rede cabe; falta ver a inclinação até à caixa pública
    cabe = falta < 0.001
    ligacao = ate_publica(d)
    demais = (ligacao is not None and ligacao[1]
              > regras.INCLINACAO_MAX + 0.0002)

    # Só se der para descer é que vale a pena passar por baixo dos pluviais
    passar = d.get("abaixar", 0.0) if cabe else 0.0
    if passar and d["publica"] is not None:
        fundo = (d["publica"].Location.Point.Z * PE
                 - esg.altura_caixa(doc, d["publica"]))
        if (d["cotas"][final]["soleira"] - passar - fundo
                < regras.INCLINACAO_MIN * ligacao[0]):
            passar = 0.0

    if cabe and not demais and not passar:
        return None, None, True

    # Também os ramais têm de passar por baixo da laje
    for a in d["baixo"].values() if not cabe else ():
        falta = max(falta, a["z"] + 0.125 + proposta.SOB_LAJE
                    - (d["piso0"] - LAJE))

    minima, maxima = altura + max(falta, passar), None

    if d["publica"] is not None:
        p, L = d["publica"].Location.Point, ligacao[0]
        fundo = p.Z * PE - esg.altura_caixa(doc, d["publica"])
        topo = d["tampas"][final]
        minima = max(minima, topo - fundo - regras.INCLINACAO_MAX * L)
        maxima = topo - fundo - regras.INCLINACAO_MIN * L

    passo = regras.PASSO_ALTURA
    minima = math.ceil(minima / passo - 1e-6) * passo
    if cabe and not demais:
        texto = ("Para passar por baixo da rede pluvial, mudar a altura da "
                 "caixa de ramal de {:.2f} para {:.2f} m".format(
                     altura, minima))
    elif cabe:
        texto = ("O tubo da caixa de ramal até à caixa pública fica com "
                 "{:.1f}%, acima de 4%. Mudar a altura da caixa de {:.2f} "
                 "para {:.2f} m{}".format(
                     ligacao[1] * 100, altura, minima, ", também para passar "
                     "por baixo da rede pluvial" if passar else ""))
    else:
        texto = ("A caixa de ramal tem {:.2f} m de altura e a rede não cabe. "
                 "Mudar o type para {:.2f} m".format(altura, minima))

    if maxima is not None:
        maxima = math.floor(maxima / passo + 1e-6) * passo
        if maxima < minima - 0.001:
            return texto + (". Mas assim fica baixa de mais para a caixa "
                            "pública: rever as cotas."), None, cabe
        if maxima > minima:
            texto += " a {:.2f} m".format(maxima)

    return texto + ".", minima, cabe


def texto_graves():

    """Os avisos que obrigam a decidir, para a janela."""

    r = ["ATENÇÃO: " + a for a in graves[:4]]
    if len(graves) > 4:
        r.append("e mais {}, na lista".format(len(graves) - 4))
    return r


def principal():

    d = propor()
    escrever(d)

    novas = len(d["pontos"]) - len(d["elementos"]) - (1 if TESTE else 0)
    tq = len([q for q in d["quedas"].values() if not q["tubos"]])
    resumo = ("{} caixas novas, {} tubos de queda novos, {} avisos.".format(
        novas, tq, len(avisos) + len(graves)))

    print("")
    print(resumo)

    modo = MODO
    falta, altura, cabe = altura_em_falta(d)

    if falta:
        print("")
        print(("CAIXA DE RAMAL: " if cabe else "A REDE NÃO CABE: ") + falta)

        corrigir = None
        if altura:
            corrigir = ("Mudar a caixa de ramal para {:.2f} m e criar "
                        "tudo".format(altura))

        if modo is None:
            from pyrevit import forms
            escolha = forms.alert(
                "A caixa de ramal deve mudar de altura." if cabe else
                "A rede não cabe com esta caixa de ramal.", sub_msg="\n\n".join([falta] + texto_graves()),
                title=__title__, options=[o for o in [
                    corrigir, "Fechar"] if o])
            if corrigir and escolha == corrigir:
                modo = "corrigir"
            else:
                modo = "ver"

        if modo == "criar" and not cabe:
            return

        if modo == "corrigir":
            if not altura:
                return
            # Com outra altura o traçado pode mudar: calcular de novo
            for volta in range(4):
                del avisos[:]
                d = propor(altura)
                falta, outra, cabe = altura_em_falta(d)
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
            sub_msg="\n\n".join(texto_graves()) or None,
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
        for b in d_bocas:
            print(b)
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
