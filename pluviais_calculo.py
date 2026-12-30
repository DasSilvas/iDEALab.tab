# -*- coding: utf-8 -*-
""" Cálculo da rede pluvial no Revit: marca a rede, calcula caleiras, tubos
de queda, coletores e RNP e preenche os parâmetros. Usado pelos botões 1 e 2.
"""

from Autodesk.Revit.DB import *

import esgotos as esg
import pluviais as plu
import pluviais_marcas
import rpae_pluviais as regras

# Nem o DR 23/95 nem o VP pedem velocidade, arrastamento ou h/D nos pluviais:
# o que conta é o diâmetro e a inclinação
CALCULO = ["Qcal", "Dcal"]
SO_DOMESTICOS = ["Velocidade", "Tensao Arrastamento", "h/d"]


def acumular_caixas(doc, caixas):

    """
    Passa o caudal de caixa em caixa. O Revit só atualiza o caudal do
    tubo de saída depois de gravar, por isso repete até nada mudar.
    """

    ligacoes = [(c, plu.ligacoes_caixa(doc, c)[1]) for c in caixas]

    def passagem():
        mudou = False
        for caixa, entradas in ligacoes:
            total = sum([esg.caudal(t) for t in entradas])
            p = caixa.LookupParameter("Caudal acumulado")
            if abs(p.AsDouble() - total) > 0.001:
                p.Set(total)
                mudou = True
        return mudou

    for n in range(len(caixas) + 2):
        if not esg.executar(doc, "Caudal acumulado das caixas", passagem):
            return

    raise Exception("O caudal das caixas não estabiliza: verificar se há "
                    "caixas ligadas em círculo.")


def escrever(tubo, valores):

    for nome in CALCULO:
        tubo.LookupParameter(nome).Set(float(valores.get(nome, 0)))

    # Só dos esgotos domésticos: apaga o que lá estiver
    for nome in SO_DOMESTICOS:
        p = tubo.LookupParameter(nome)
        if p is not None and not p.IsReadOnly and p.AsDouble() != 0:
            p.Set(0.0)

    # Facultativos: são os das águas
    for nome, valor in [("Qacumulado", esg.caudal(tubo)),
                        ("D_interno", interior(tubo))]:
        p = tubo.LookupParameter(nome)
        if (p is not None and not p.IsReadOnly
                and p.StorageType == StorageType.Double):
            p.Set(float(valor))


def interior(tubo):

    return tubo.get_Parameter(
        BuiltInParameter.RBS_PIPE_INNER_DIAM_PARAM).AsDouble() * 304.8


def deitado(tubo):

    """
    (metros em planta a partir da prumada, DN dela) de um troço quase
    horizontal de um tubo de queda; None se for a prumo ou a 45°.
    """

    if esg.a_prumo(tubo) or esg.e_queda(tubo):
        return None

    o = [c.Origin for c in esg.conectores(tubo)]
    # Os tubos a prumo ao lado, passando pela diagonal do pé
    prumos = []
    for t in esg.tubos_ligados(tubo):
        if not esg.a_prumo(t) and esg.e_queda(t):
            prumos += [x for x in esg.tubos_ligados(t) if esg.a_prumo(x)]
        elif esg.a_prumo(t):
            prumos.append(t)

    def planta(a, b):
        return ((a.X - b.X) ** 2 + (a.Y - b.Y) ** 2) ** 0.5 * plu.PE

    longe = max([planta(o[0], o[1])] + [
        planta(p, esg.conectores(t)[0].Origin) for t in prumos for p in o])
    # A redução para o pé fica a prumo: o DN é o de cima
    cima = [t for p in prumos for t in [p] + [
        x for x in esg.tubos_ligados(p) if esg.a_prumo(x)]]
    dn = min([round(t.Diameter * 304.8) for t in cima]
             or [round(tubo.Diameter * 304.8)])
    # O pé entra 5 cm na caixa
    return longe - 0.05, int(dn)


def pe_coletor(m, tubos):

    """
    (tubo, metros em planta) do pé de um tubo de queda que conta como
    coletor; None se não passar de 10 x DN. m: Marcas já lidas.
    """

    for t in tubos:
        x = deitado(t)
        if x is None or x[0] <= regras.DIAMETROS_PE * x[1] / 1000.0 + 0.01:
            continue
        # Um desvio a meio da altura não é o pé
        if not [j for j in m._para_jusante(t.Id)
                if j.Id in m.tq and esg.a_prumo(j)]:
            return t, x[0]
    return None


def confirmar(doc):

    """
    (caleiras, avisos, opções, marcas) se o cálculo do botão 2 estiver em
    dia; se não, para e pede-o.
    """

    tubos, caixas = plu.tubos(doc), plu.caixas(doc)
    if not tubos:
        raise Exception("Não há tubos {} no modelo.".format(plu.SISTEMA))
    esg.validar_parametros(tubos, caixas, CALCULO)
    caleiras, avisos, opcoes = plu.ler_caleiras(doc)
    m = pluviais_marcas.Marcas(doc, tubos, caixas)
    m.ler()
    porque = []
    marcas = dict([(i, ("COL", m.marca[m.col[i]])) for i in m.col])
    marcas.update([(i, ("TQ", m.tq[i])) for i in m.tq])
    marcas.update([(i, ("RNI", m.rni[i])) for i in m.rni])
    n = len([i for i in marcas if marcas[i] != (
        esg.tipo_tubo(m.el[i]), esg.troco(m.el[i]))])
    if n:
        porque.append("{} tubos com a marca por acertar".format(n))
    n = len([i for i in marcas if abs(m.el[i].LookupParameter(
        "Qcal").AsDouble() - esg.caudal(m.el[i])) > 0.5
        or esg.caudal(m.el[i]) > 0
        and m.el[i].LookupParameter("Dcal").AsDouble() <= 0])
    if n:
        porque.append("{} tubos com o caudal por atualizar".format(n))
    n = len([x for x in caleiras if abs(plu.numero(
        x["e"], plu.P_CAUDAL) - x["q"]) > 0.5])
    if n:
        porque.append("{} caleiras com o caudal por atualizar".format(n))
    if porque:
        raise Exception("O cálculo não está em dia: {}. Correr primeiro o "
                        "botão 2.".format(", ".join(porque)))
    return caleiras, avisos + m.avisos, opcoes, m


def calcular_tubos(tubos, marcas, caleiras, cheia, avisos):

    # A água que cada tubo de queda pode ter por cima: a menor das caleiras
    limites = {}
    for x in caleiras:
        nome = marcas.queda_da_caleira(x["e"])
        if nome:
            limites[nome] = min(limites.get(nome, 9), x["limite"])

    for t in tubos:

        tipo = esg.tipo_tubo(t)

        if not tipo:
            continue

        q = esg.caudal(t)
        nome = "{} (tubo {})".format(esg.troco(t), t.Id)

        if q <= 0:
            avisos.append("{}: sem caudal".format(nome))
            escrever(t, {})
            continue

        pe = deitado(t) if tipo == "TQ" else None
        if pe and pe[0] > regras.DIAMETROS_PE * pe[1] / 1000.0 + 0.01:
            # Com mais de 10 x DN, conta como coletor
            dn = max(pe[1], regras.DN_MIN_PE)
            if round(t.Diameter * 304.8) < dn:
                avisos.append("{}: {:.1f} m quase na horizontal, conta como "
                              "coletor e precisa de DN{}".format(
                                  nome, pe[0], dn))
        elif tipo == "TQ":
            escrever(t, {"Qcal": q, "Dcal": regras.d_cal_tq(
                q, limites.get(esg.troco(t), 0.025))})
            continue

        # As descidas a 45° contam com a inclinação máxima
        i = esg.inclinacao(t)
        if esg.e_queda(t):
            i = regras.INCLINACAO_MAX

        d_int = interior(t)
        d = regras.d_cal(q, i, cheia)

        escrever(t, {"Qcal": q, "Dcal": d})

        if i < regras.INCLINACAO_LIMITE - 0.0001:
            avisos.append("{}: {:.2f}%, abaixo do mínimo de 0,5%".format(
                nome, i * 100))
        elif i < regras.INCLINACAO_MIN - 0.0001:
            avisos.append("{}: {:.2f}%, abaixo de 1%, o aconselhado".format(
                nome, i * 100))
        elif i > regras.INCLINACAO_MAX + 0.0001:
            avisos.append("{}: {:.2f}%, acima de 4%".format(nome, i * 100))

        if regras.d_cal(q, i, True) > d_int:
            avisos.append("ATENÇÃO, {}: o caudal não cabe no tubo".format(
                nome))
        elif d > d_int:
            avisos.append("{}: passa de meia secção, precisa de {:.0f} mm de "
                          "diâmetro interior e tem {:.0f}".format(
                              nome, d, d_int))


def mostrar(caleiras, opcoes, nomes):

    print("Região {} | {} anos | {:.2f} l/min por m2 | {}".format(
        opcoes["regiao"], opcoes["retorno"], opcoes["chuva"],
        "secção cheia" if opcoes["cheia"] else "meia secção"))
    print("")
    print("CALEIRAS")

    def ordem(x):
        n = x["area"].Number if x["area"] is not None else "~"
        return (len(n), n)

    for x in sorted(caleiras, key=ordem):
        if x["area"] is None:
            print("caleira {} | sem área".format(x["e"].Id))
            continue
        print("área {}{} | {:.1f} m2 | {:.0f} l/min | {} a {}% leva {:.0f}, "
              "chegam {:.0f} ({:.0f}% de um lado) | água {:.0f} de {:.0f} mm "
              "| DN{}".format(
                  x["area"].Number,
                  " " + nomes[x["e"].Id] if nomes.get(x["e"].Id) else "",
                  x["m2"], x["q"], x["nome"], x["i"], x["capacidade"],
                  x["q"] * x["parte"], x["parte"] * 100, x["agua"] * 1000,
                  x["limite"] * 1000, x["dn"]))

    print("Total: {:.1f} m2, {:.0f} l/min".format(
        sum([x["m2"] for x in caleiras]), sum([x["q"] for x in caleiras])))
    print("")


def calcular(doc):

    """Calcula tudo, preenche os parâmetros e mostra o resultado."""

    avisos = []
    caleiras, lidos, opcoes = plu.ler_caleiras(doc)
    avisos.extend(lidos)

    tubos = plu.tubos(doc)
    caixas = plu.caixas(doc)
    marcas = None
    nomes = {}

    if tubos:
        esg.validar_parametros(tubos, caixas, CALCULO)
        for c in caixas:
            n = len(plu.ligacoes_caixa(doc, c)[0])
            if n > 1:
                raise Exception(
                    "A caixa {} tem {} tubos ligados ao conector. Só o de "
                    "saída deve estar ligado; as entradas só tocam na "
                    "caixa.".format(c.Id, n))

    def caudais():
        for x in caleiras:
            plu.escrever_caleira(x)

    tg = TransactionGroup(doc, "Cálculo Pluviais")
    tg.Start()

    try:
        esg.executar(doc, "Caudal das caleiras", caudais)

        if tubos:
            marcas = pluviais_marcas.Marcas(doc, tubos, caixas)
            marcas.ler()

            def marcar():
                marcas.escrever()
                for x in caleiras:
                    nomes[x["e"].Id] = marcas.queda_da_caleira(x["e"])
                    if x["area"] is not None and nomes[x["e"].Id]:
                        plu.dar_nome(x["area"], nomes[x["e"].Id])

            esg.executar(doc, "Marcas dos pluviais", marcar)
            if caixas:
                acumular_caixas(doc, caixas)
            esg.executar(doc, "Parâmetros dos pluviais", lambda: calcular_tubos(
                tubos, marcas, caleiras, opcoes["cheia"], avisos))
        tg.Assimilate()
    except:
        tg.RollBack()
        print("ERRO, o modelo não foi alterado.")
        raise

    mostrar(caleiras, opcoes, nomes)

    if marcas is not None:
        marcas.resumo()
        avisos.extend(marcas.avisos)
        for x in caleiras:
            if x["area"] is not None and not nomes.get(x["e"].Id):
                avisos.append("área {}: a caleira não está ligada a nenhum "
                              "tubo de queda".format(x["area"].Number))
    else:
        print("Ainda não há tubos {}: calculadas só as caleiras.".format(
            plu.SISTEMA))

    avisos.sort(key=lambda a: not a.startswith("ATENÇÃO"))

    for a in avisos:
        print("AVISO: " + a)

    if not avisos:
        print("Sem avisos.")

