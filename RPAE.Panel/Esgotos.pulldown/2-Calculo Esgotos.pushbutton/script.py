# -*- coding: utf-8 -*-

__title__ = "2-Cálculo Esgotos"
__doc__ = "Calcula e preenche os parâmetros de dimensionamento dos esgotos. Não altera diâmetros"
__author__ = "Joao Ferreira, OE nº 86233"

# ============================================================
# ORDEM DOS SCRIPTS: 2 -> 3 -> 2 (velocidades e h/D finais)
# ============================================================

import os
import sys

raiz_tab = os.path.abspath(os.path.join(
    os.path.dirname(__file__), "..", "..", ".."))

if raiz_tab not in sys.path:
    sys.path.insert(0, raiz_tab)

from Autodesk.Revit.DB import *

import esgotos as esg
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


def calcular(tubos):

    for t in tubos:

        tipo = esg.tipo_tubo(t)

        if not tipo:
            continue

        acumulado = esg.caudal(t)

        if acumulado <= 0:
            avisos.append("tubo {} ({}) sem caudal".format(t.Id, tipo))
            for nome in ["Qcal", "Dcal", "Velocidade",
                         "Tensao Arrastamento", "h/d"]:
                escrever(t, nome, 0)
            continue

        q = rpae.q_cal(acumulado)
        escrever(t, "Qcal", q)

        if tipo == "TQ":
            escrever(t, "Dcal", rpae.d_tq(q, taxa_ocupacao=0.17))
            continue

        i = esg.inclinacao(t)

        if tipo == "COL":
            d_cal = rpae.d_rni(q, inclinacao=i, rugosidade=100)
        else:
            # Critério do Dim Esgotos: RNI calculados a 1%
            d_cal = rpae.d_rni(q, rugosidade=100)

        escrever(t, "Dcal", d_cal)

        if i < regras.INCLINACAO_MIN - 0.0001:
            avisos.append("tubo {} com {:.2f}%: abaixo de 1%, calculado "
                          "como 1%".format(t.Id, i * 100))
        elif i > regras.INCLINACAO_MAX + 0.0001:
            avisos.append("tubo {} com {:.2f}%: acima de 4%".format(
                t.Id, i * 100))

        # Com o diâmetro interior atual do tubo, em mm
        d_int = t.get_Parameter(
            BuiltInParameter.RBS_PIPE_INNER_DIAM_PARAM).AsDouble() * 304.8

        tau, v, h_d = rpae.calc_h_over_D(q, d_int, i)

        escrever(t, "Tensao Arrastamento", tau)
        escrever(t, "Velocidade", v)
        escrever(t, "h/d", h_d)

        if h_d > regras.H_D_MAX + 0.001:
            avisos.append("tubo {} com h/D = {:.2f}: acima de meia "
                          "secção".format(t.Id, h_d))


def principal():

    tubos = esg.tubos_esgoto(doc)
    caixas = esg.obter_caixas(doc)

    esg.validar(tubos, caixas)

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

    tg = TransactionGroup(doc, "Cálculo Esgotos")
    tg.Start()

    try:
        if caixas:
            acumular_caixas(caixas)
        esg.executar(doc, "Parâmetros dos esgotos",
                     lambda: calcular(tubos))
        tg.Assimilate()
    except:
        tg.RollBack()
        print("ERRO, o modelo não foi alterado.")
        raise

    contagem = {}
    for t in tubos:
        k = esg.tipo_tubo(t) or "sem marcação"
        contagem[k] = contagem.get(k, 0) + 1

    print("Parâmetros preenchidos. Tubos: {}".format(", ".join(
        ["{} {}".format(k, contagem[k]) for k in sorted(contagem)])))

    for a in avisos:
        print("AVISO: " + a)


principal()
