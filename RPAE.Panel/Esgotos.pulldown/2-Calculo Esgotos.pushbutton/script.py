# -*- coding: utf-8 -*-

__title__ = "2-Cálculo Esgotos"
__doc__ = "Marca a rede (caixas, coletores, tubos de queda e RNI), calcula e preenche os parâmetros. Não altera a geometria"
__author__ = "Joao Ferreira, OE nº 86233"

# ============================================================
# ORDEM DOS SCRIPTS: 2 -> 3 -> 2 (velocidades e h/D finais)
#
# Antes de calcular, marca a rede pelas ligações dos tubos: serve para as
# redes modeladas à mão e acerta as marcas depois de alterações.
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
import esgotos_marcas
import rpae
import rpae_esgotos as regras

doc = __revit__.ActiveUIDocument.Document
avisos = []


def acumular_caixas(caixas):

    """
    Passa o caudal de caixa em caixa. O Revit só atualiza o caudal do
    tubo de saída depois de gravar, por isso repete até nada mudar.
    """

    ligacoes = [(c, esg.ligacoes_caixa(doc, c)[1]) for c in caixas]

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


def escrever(tubo, nome, valor):

    tubo.LookupParameter(nome).Set(float(valor))


def calcular(tubos, montante):

    ocupacao = {}
    sem_contagem = 0

    for t in tubos:

        tipo = esg.tipo_tubo(t)

        if not tipo:
            continue

        acumulado = esg.caudal(t)

        if acumulado <= 0:
            # Acima da última entrada, o tubo de queda só leva ar
            if tipo != "TQ":
                avisos.append("tubo {} ({}) sem caudal".format(t.Id, tipo))
            for nome in ["Qcal", "Dcal", "Velocidade",
                         "Tensao Arrastamento", "h/d"]:
                escrever(t, nome, 0)
            if t.LookupParameter("Taxa Ocupacao") is not None:
                escrever(t, "Taxa Ocupacao", 0)
            continue

        # Com o diâmetro interior atual do tubo, em mm
        d_int = t.get_Parameter(
            BuiltInParameter.RBS_PIPE_INNER_DIAM_PARAM).AsDouble() * 304.8

        if t.Id in montante:
            q = regras.caudal_calculo(acumulado, *montante[t.Id])
        else:
            q = regras.caudal_calculo(acumulado)
            sem_contagem += 1

        escrever(t, "Qcal", q)

        if tipo == "TQ":
            escrever(t, "Dcal", regras.d_cal_tq(q))
            taxa = regras.taxa_ocupacao(q, d_int)
            if t.LookupParameter("Taxa Ocupacao") is not None:
                escrever(t, "Taxa Ocupacao", taxa)
            if q > ocupacao.get(esg.troco(t), (0, 0, 0))[0]:
                dn = int(round(t.Diameter * 304.8))
                ocupacao[esg.troco(t)] = (q, dn, d_int)
            continue

        # Os troços a 45° contam com a inclinação máxima dos ramais
        i = esg.inclinacao(t)
        if esg.e_queda(t):
            i = regras.INCLINACAO_MAX

        d_cal = rpae.d_rni(q, inclinacao=i, rugosidade=100)

        escrever(t, "Dcal", d_cal)

        if i < regras.INCLINACAO_MIN - 0.0001:
            avisos.append("tubo {} com {:.2f}%: abaixo de 1%, calculado "
                          "como 1%".format(t.Id, i * 100))
        elif i > regras.INCLINACAO_MAX + 0.0001:
            avisos.append("tubo {} com {:.2f}%: acima de 4%".format(
                t.Id, i * 100))

        tau, v, h_d = rpae.calc_h_over_D(q, d_int, i)

        escrever(t, "Tensao Arrastamento", tau)
        escrever(t, "Velocidade", v)
        escrever(t, "h/d", h_d)

        if h_d > regras.H_D_MAX + 0.001:
            avisos.append("tubo {} com h/D = {:.2f}: acima de meia "
                          "secção".format(t.Id, h_d))

        if tipo == "COL" and (tau < regras.TENSAO_MIN
                              or v < regras.VELOCIDADE_MIN):
            avisos.append("tubo {} sem autolimpeza: {:.2f} Pa (mínimo {}) e "
                          "{:.2f} m/s (mínimo {}). Aumentar a "
                          "inclinação".format(
                              t.Id, tau, regras.TENSAO_MIN,
                              v, regras.VELOCIDADE_MIN))

    print("TUBOS DE QUEDA, só com ventilação primária")

    for nome in sorted(ocupacao):
        q, dn, d_int = ocupacao[nome]
        print("{} | DN{} | {:.0f} l/min | ocupação {:.1f}% | máximo "
              "{:.1f}%".format(nome, dn, q,
                               regras.taxa_ocupacao(q, d_int) * 100,
                               regras.taxa_maxima(dn) * 100))
        aviso = regras.aviso_ocupacao(q, dn, d_int)
        if aviso:
            avisos.append("{}: {}".format(nome, aviso))

    print("")

    if sem_contagem:
        avisos.append("{} tubos sem contagem de aparelhos: a rede não chega "
                      "a uma caixa ou está interrompida. Usada a curva "
                      "geral de simultaneidade".format(sem_contagem))


def verificar_saidas(casa, marcas):

    """
    Avisa se a abertura de um tubo de queda para o exterior não cumprir o
    art. 233.º, n.º 5, do DR 23/95. Não altera nada.
    """

    seus = {}
    for i in marcas.tq:
        seus.setdefault(marcas.tq[i], []).append(marcas.el[i])

    print("SAÍDAS DOS TUBOS DE QUEDA (art. 233.º do DR 23/95)")

    for nome in sorted(seus):
        c = max([k.Origin for t in seus[nome] for k in esg.conectores(t)],
                key=lambda o: o.Z)
        z = c.Z * esg.PE
        lista = casa.regras_saida((c.X * esg.PE, c.Y * esg.PE),
                                  regras.SAIDA_COBERTURA_MIN)
        falta = [x for x in lista if x[0] > z + 0.01]
        print("{} | saída à cota {:.2f} | {}".format(
            nome, z, "sem cobertura no modelo, não verificada" if not lista
            else "NÃO CUMPRE" if falta else "cumpre: " + max(lista)[1]))
        for minimo, regra in falta:
            avisos.append("{}: a saída não cumpre, faltam {:.2f} m. Tem de "
                          "ficar {}".format(nome, minimo - z, regra))

    if seus:
        print("Chaminés a menos de 0,50 m: confirmar à mão. Um terraço "
              "precisa de um Room com Terraço no nome")
    print("")


def principal():

    tubos = esg.tubos_esgoto(doc)
    caixas = esg.obter_caixas(doc)

    esg.validar_parametros(tubos, caixas)

    sem_saida = 0

    for c in caixas:
        saidas = esg.ligacoes_caixa(doc, c)[0]
        if len(saidas) > 1:
            raise Exception(
                "A caixa {} tem {} tubos ligados ao conector. Só o de saída "
                "deve estar ligado; as entradas só tocam na caixa.".format(
                    c.Id, len(saidas)))
        if not saidas:
            sem_saida += 1

    if sem_saida > 1:
        avisos.append("{} caixas sem tubo de saída (só a última pode "
                      "não ter)".format(sem_saida))

    casa = arq.ler_nomes(doc, esg.obter_aparelhos(doc))

    tg = TransactionGroup(doc, "Cálculo Esgotos")
    tg.Start()

    try:
        marcas = esgotos_marcas.Marcas(doc, tubos, caixas)
        marcas.ler()
        esg.executar(doc, "Marcas dos esgotos", marcas.escrever)
        marcas.resumo()
        esg.validar(tubos, caixas)
        if caixas:
            acumular_caixas(caixas)
        montante = esg.aparelhos_a_montante(
            doc, tubos, caixas, regras.caudal_aparelho)
        esg.executar(doc, "Parâmetros dos esgotos",
                     lambda: calcular(tubos, montante))
        tg.Assimilate()
    except:
        tg.RollBack()
        print("ERRO, o modelo não foi alterado.")
        raise

    verificar_saidas(casa, marcas)

    for nome in esg.balnearios(esg.obter_aparelhos(doc)):
        avisos.append("{}: aparelhos contados com uso simultâneo".format(
            nome))

    contagem = {}
    for t in tubos:
        k = esg.tipo_tubo(t) or "ramal individual"
        contagem[k] = contagem.get(k, 0) + 1

    avisos[:0] = marcas.avisos

    print("Parâmetros preenchidos. Tubos: {}".format(", ".join(
        ["{} {}".format(k, contagem[k]) for k in sorted(contagem)])))

    for a in avisos:
        print("AVISO: " + a)


principal()
