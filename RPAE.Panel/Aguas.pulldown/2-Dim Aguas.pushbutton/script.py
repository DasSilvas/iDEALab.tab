# -*- coding: utf-8 -*-

__title__ = "2-Cálculo Águas"
__doc__ = "Calculo e preenchimento dos parametros de cálculo de Águas"
__author__ = "Joao Ferreira, OE nº 86233"


# ============================================================
# IMPORTS
# ============================================================

import clr

clr.AddReference('ProtoGeometry')
from Autodesk.DesignScript import Geometry as geom

clr.AddReference("RevitNodes")
import Revit
from Revit import Elements

clr.ImportExtensions(Revit.Elements)
clr.ImportExtensions(Revit.GeometryConversion)

clr.AddReference("RevitAPI")
from Autodesk.Revit.DB import *
from Autodesk.Revit.DB.Structure import *

clr.AddReference("RevitServices")
from RevitServices.Persistence import DocumentManager
from RevitServices.Transactions import TransactionManager

clr.AddReference('RevitAPIUI')
from Autodesk.Revit.UI import *

import os.path
import sys

from System.Collections.Generic import List


# ============================================================
# PATH DAS CLASSES
# ============================================================

grandparent_dir = os.path.abspath(
    os.path.join(
        os.path.dirname(__file__),
        '..',
        '..',
        '..'
    )
)

sys.path.insert(0, grandparent_dir)


# ============================================================
# CLASSES / MÓDULOS
# ============================================================

from classes import WaterPipes
from classes import RvtApiCategory as cat
from classes import RvtApi as rvt
from classes import RvtClasses as cls
from classes import RvtParameterName as parameter

import rpae


# ============================================================
# CONSOLIDAR TROÇOS
# ============================================================

def consolidar_output(output_list):

    from collections import OrderedDict

    trocos_consolidados = OrderedDict()

    for item in output_list:

        troco = item["Troço"]

        if not troco:
            continue

        if troco not in trocos_consolidados:

            # Primeira ocorrência
            trocos_consolidados[troco] = item.copy()

        else:

            # ------------------------------------------------
            # IMPORTANTE:
            # Não soma J.
            # Soma o comprimento e o JxL de cada tubo, porque
            # um troço pode ter tubos com diâmetros diferentes.
            # ------------------------------------------------

            trocos_consolidados[troco]["Ltroço (m)"] += (
                item["Ltroço (m)"]
            )

            trocos_consolidados[troco]["JxL (m.c.a)"] += (
                item["JxL (m.c.a)"]
            )


    # --------------------------------------------------------
    # Arredondar os totais de cada troço
    # --------------------------------------------------------

    output_consolidado = []

    for troco, dados in trocos_consolidados.items():

        dados["Ltroço (m)"] = round(
            dados["Ltroço (m)"],
            2
        )

        dados["JxL (m.c.a)"] = round(
            dados["JxL (m.c.a)"],
            2
        )

        output_consolidado.append(
            dados
        )


    return output_consolidado


# ============================================================
# CALCULAR J ACUMULADO
# ============================================================

def calcular_jacumulado(output_list, perda_inicial=0.0):

    """
    Calcula a perda acumulada desde a origem da rede até cada
    troço. Os troços têm o nome jusante-montante.

    perda_inicial: perda antes do primeiro troço da rede
    (contador, ou rede AF + termoacumulador na rede AQ).

    Exemplo:

        A-CONTADOR = perda_inicial + JxL A-CONTADOR

        B-A = JxL B-A + J acumulado A-CONTADOR

        LV-B = JxL LV-B + J acumulado B-A
    """

    output_processado = []


    # --------------------------------------------------------
    # Inicializar Jacumulado
    # --------------------------------------------------------

    for item in output_list:

        novo_item = item.copy()

        novo_item["Jacumulado (m.c.a)"] = round(
            novo_item["JxL (m.c.a)"],
            2
        )

        output_processado.append(
            novo_item
        )


    # --------------------------------------------------------
    # Propagar acumulado
    # --------------------------------------------------------

    mudancas = True

    iteracao = 0

    max_iteracoes = len(
        output_processado
    ) + 2


    while mudancas and iteracao < max_iteracoes:

        mudancas = False

        iteracao += 1


        for item in output_processado:

            troco = item["Troço"]


            if not troco or "-" not in troco:
                continue


            # ------------------------------------------------
            # Separar prefixo / sufixo
            # ------------------------------------------------

            prefixo, sufixo = troco.split(
                "-",
                1
            )


            # ------------------------------------------------
            # Procurar troço imediatamente a jusante
            # ------------------------------------------------

            for outro_item in output_processado:

                outro_troco = outro_item["Troço"]


                if not outro_troco:
                    continue


                if "-" not in outro_troco:
                    continue


                if outro_troco == troco:
                    continue


                outro_prefixo, outro_sufixo = (
                    outro_troco.split(
                        "-",
                        1
                    )
                )


                # ------------------------------------------------
                # Exemplo:
                #
                # A-B
                # B-C
                #
                # B é o nó comum
                # ------------------------------------------------

                if sufixo == outro_prefixo:

                    acumulado_novo = round(
                        item["JxL (m.c.a)"] +
                        outro_item[
                            "Jacumulado (m.c.a)"
                        ],
                        2
                    )


                    if abs(
                        item[
                            "Jacumulado (m.c.a)"
                        ] -
                        acumulado_novo
                    ) > 0.0001:

                        item[
                            "Jacumulado (m.c.a)"
                        ] = acumulado_novo

                        mudancas = True


    # --------------------------------------------------------
    # Somar a perda antes do primeiro troço
    # --------------------------------------------------------

    for item in output_processado:

        item["Jacumulado (m.c.a)"] = round(
            item["Jacumulado (m.c.a)"] + perda_inicial,
            2
        )


    return output_processado


# ============================================================
# LIGAÇÃO ENTRE A REDE AQ E A REDE AF
# ============================================================

def tubo_ligado(conector):

    """
    Devolve o primeiro tubo ligado a um conector, saltando
    curvas e reduções.
    """

    vistos = [conector.Owner.Id]

    fila = [
        ref.Owner for ref in conector.AllRefs
    ]

    while fila:

        atual = fila.pop(0)

        if atual.Id in vistos or atual.Category is None:
            continue

        vistos.append(atual.Id)

        if atual.Category.Id == ElementId(cat.PIPES):
            return atual

        if atual.Category.Id == ElementId(cat.PIPE_FITTINGS):

            bocas = list(
                atual.MEPModel.ConnectorManager.Connectors
            )

            if len(bocas) == 2:

                for boca in bocas:

                    for ref in boca.AllRefs:

                        fila.append(ref.Owner)

    return None


def origem_das_redes_aq(doc):

    """
    Para cada rede AQ, devolve a rede AF e o troço que alimentam
    o seu termoacumulador: rede AQ -> (rede AF, troço AF)
    """

    origens = {}

    for aparelho in rvt.get_elements_bycategory(
        doc,
        cat.PLUMBING_FIXTURES
    ):

        if "termoacumulador" not in aparelho.Name.lower():
            continue

        redes_aq = []
        alimentacao = None

        for conector in (
            aparelho.MEPModel.ConnectorManager.Connectors
        ):

            if (
                conector.Domain != Domain.DomainPiping
                or conector.MEPSystem is None
            ):
                continue

            nome = conector.MEPSystem.Name

            if nome.startswith("AQ"):

                redes_aq.append(nome)

            elif nome.startswith("AF"):

                tubo = tubo_ligado(conector)

                if tubo is not None:

                    alimentacao = (
                        nome,
                        tubo.LookupParameter("Troço").AsString()
                    )

        for nome in redes_aq:

            if alimentacao is not None:

                origens[nome] = alimentacao

    return origens


# ============================================================
# DOCUMENTO
# ============================================================

doc = __revit__.ActiveUIDocument.Document


# ============================================================
# OBTER PIPES
# ============================================================

elements = rvt.get_elements_bycategory(
    doc,
    cat.PIPES
)


water_pipes = []


for ele in elements:

    parametro_sistema = ele.get_Parameter(
        BuiltInParameter.RBS_SYSTEM_NAME_PARAM
    )


    if parametro_sistema is None:
        continue


    nome_sistema = parametro_sistema.AsString()


    if not nome_sistema:
        continue


    if nome_sistema.startswith(
        ("AF", "AQ")
    ):

        water_pipe = WaterPipes(
            doc,
            ele
        )

        # Nome da rede (ex: AF_Moradia, AQ_Escritorio)
        water_pipe.rede = nome_sistema

        water_pipes.append(
            water_pipe
        )


# ============================================================
# TRANSACTION
# ============================================================

t = Transaction(
    doc,
    "AA_Qcal + J acumulado"
)

t.Start()


try:

    # ========================================================
    # CONFIRMAR QUE O SCRIPT 1 JÁ CORREU
    # ========================================================

    por_preparar = [
        p for p in water_pipes
        if not p.troco
        or p.elemento.LookupParameter(
            "Nr Dispositivos"
        ).AsDouble() < 1
        or p.elemento.LookupParameter(
            "Qacumulado"
        ).AsDouble() <= 0
    ]

    if por_preparar:

        raise Exception(
            "{} tubos sem Troço, Nr Dispositivos ou Qacumulado. "
            "Correr primeiro o script 1-Geral Nomenclatura "
            "e verificar as ligações.".format(
                len(por_preparar)
            )
        )


    # ========================================================
    # ORGANIZAR PIPES POR REDE
    # ========================================================

    redes = {}


    for p in water_pipes:

        # Agrupar pelo nome da rede e não pelo tipo de sistema

        if p.rede not in redes:

            redes[p.rede] = []


        redes[p.rede].append(p)


    # ========================================================
    # RESULTADOS FINAIS
    #
    # Aqui vamos guardar:
    #
    # rede -> resultados dos troços
    #
    # para só escrever no Revit depois de todos os cálculos.
    # ========================================================

    output_por_rede = {}


    # ========================================================
    # PROCESSAR CADA REDE
    #
    # Primeiro as redes AF: a perda inicial de cada rede AQ
    # depende da perda na AF até ao termoacumulador.
    # ========================================================

    origens_aq = origem_das_redes_aq(doc)

    for rede, elementos_rede in sorted(
        redes.items(),
        key=lambda r: (
            r[0].startswith("AQ"),
            r[0]
        )
    ):


        # ----------------------------------------------------
        # 1. ORDENAR POR:
        #
        #    cota
        #    zona
        #    troço
        # ----------------------------------------------------

        ordenados = WaterPipes.aninhar_por_zona_troco(
            elementos_rede
        )


        # ----------------------------------------------------
        # 2. NÚMERO DE DISPOSITIVOS E CAUDAL ACUMULADO
        #
        # JÁ EXISTENTE NO REVIT (script "1-Geral Nomenclatura")
        # ----------------------------------------------------

        for p in ordenados:

            p.dispositivos = int(
                p.elemento.LookupParameter(
                    "Nr Dispositivos"
                ).AsDouble()
            )

            p.caudal_acumulado = (
                p.elemento.LookupParameter(
                    "Qacumulado"
                ).AsDouble()
            )

            # Comprimento pelo eixo, com curvas, tês e válvulas
            p.comprimento = p.comprimento_eixo()


        # ----------------------------------------------------
        # 3. CALCULAR VALORES
        # ----------------------------------------------------

        output = []


        for c in ordenados:


            # ------------------------------------------------
            # Caudal de cálculo
            #
            # 1 dispositivo: não há simultaneidade, o caudal de
            # cálculo é igual ao caudal acumulado
            #
            # 2 ou mais: curva do regulamento (rpae.aa_qcal)
            # ------------------------------------------------

            if c.dispositivos == 1:

                caudal_cal = c.caudal_acumulado

            else:

                caudal_cal = rpae.aa_qcal(
                    c.caudal_acumulado
                )


            # ------------------------------------------------
            # Diâmetro de cálculo
            #
            # Velocidade máxima:
            # 1 dispositivo (ramal): 2 m/s
            # 2 ou mais (troço comum): 1.5 m/s
            # ------------------------------------------------

            if c.dispositivos == 1:

                v_max = 2.0

            else:

                v_max = 1.5

            d_cal = rpae.aa_d_cal(
                caudal_cal,
                v_max
            )


            # ------------------------------------------------
            # Diâmetro interior
            # ------------------------------------------------

            d_interno = round(
                c.inside_diameter * 304.8
            )


            # ------------------------------------------------
            # Velocidade
            # ------------------------------------------------

            velocidade = rpae.aa_velocidade(
                caudal_cal,
                d_interno
            )


            # ------------------------------------------------
            # Perda de carga unitária
            # ------------------------------------------------

            perda_carga = rpae.perda_carga(
                velocidade,
                d_interno
            )


            # ------------------------------------------------
            # JxL
            # ------------------------------------------------

            j_mca = round(
                1.5 *
                perda_carga *
                c.comprimento,
                4
            )


            # ------------------------------------------------
            # Escrever parâmetros hidráulicos
            # ------------------------------------------------

            c.set_dcal(
                d_cal
            )

            c.set_qcal(
                caudal_cal
            )

            c.set_d_interno(
                d_interno
            )

            c.set_velocity(
                velocidade
            )

            c.set_perda_carga(
                perda_carga
            )

            c.set_jl(
                j_mca
            )


            # ------------------------------------------------
            # Guardar dados
            # ------------------------------------------------

            output.append({

                "Troço": c.troco,

                "Ltroço (m)": c.comprimento,

                "J (m/m)": perda_carga,

                "JxL (m.c.a)": j_mca

            })


        # ----------------------------------------------------
        # 4. CONSOLIDAR TROÇOS
        # ----------------------------------------------------

        output_consolidado = consolidar_output(
            output
        )


        # ----------------------------------------------------
        # 5. CALCULAR J ACUMULADO
        # ----------------------------------------------------

        # Perda antes do primeiro troço:
        #
        # AF: contador
        # AQ: perda na AF até ao termoacumulador (já com o
        #     contador) + termoacumulador

        if rede.startswith("AF"):

            perda_inicial = rpae.PERDA_CONTADOR

        else:

            if rede not in origens_aq:

                raise Exception(
                    "Não foi encontrada a rede AF que alimenta "
                    "o termoacumulador da rede {}".format(rede)
                )

            rede_af, troco_af = origens_aq[rede]

            perda_af = [
                item["Jacumulado (m.c.a)"]
                for item in output_por_rede.get(rede_af, [])
                if item["Troço"] == troco_af
            ]

            if not perda_af:

                raise Exception(
                    "Não foi encontrado o troço {} da rede {}, que "
                    "alimenta a rede {}".format(
                        troco_af,
                        rede_af,
                        rede
                    )
                )

            perda_inicial = (
                perda_af[0] + rpae.PERDA_TERMOACUMULADOR
            )

        print(
            "{}: perda antes do primeiro troço = {:.2f} m.c.a".format(
                rede,
                perda_inicial
            )
        )

        output_jacumulado = calcular_jacumulado(
            output_consolidado,
            perda_inicial
        )


        # ----------------------------------------------------
        # 6. GUARDAR RESULTADO DA REDE
        # ----------------------------------------------------

        output_por_rede[rede] = (
            output_jacumulado
        )


    # ========================================================
    # CRIAR MAPA FINAL:
    #
    # (Rede, Troço) -> Jacumulado
    #
    # O mesmo nome de troço pode existir em várias redes.
    #
    # Ex:
    #
    # (AF, B-A) -> 5.32
    # (AQ, B-A) -> 3.15
    #
    # ========================================================

    jacumulados = {}


    for rede, resultados in output_por_rede.items():

        for item in resultados:

            troco = item.get(
                "Troço"
            )


            if not troco:
                continue


            valor = item.get(
                "Jacumulado (m.c.a)",
                0
            )


            jacumulados[(rede, troco)] = valor


    # ========================================================
    # ESCREVER J ACUMULADO NOS PIPES
    #
    # TODOS os pipes da mesma rede e do mesmo Troço recebem
    # exatamente o mesmo Jacumulado.
    #
    # ========================================================

    for p in water_pipes:

        troco = p.troco


        if not troco:
            continue


        if (p.rede, troco) not in jacumulados:
            continue


        valor = jacumulados[(p.rede, troco)]


        parametro_j = p.set_jacumulado(valor)


    t.Commit()


except Exception as ex:

    # --------------------------------------------------------
    # Se houver erro, fazer rollback
    # --------------------------------------------------------

    t.RollBack()

    print(
        "ERRO no cálculo de águas:"
    )

    print(
        str(ex)
    )

    raise