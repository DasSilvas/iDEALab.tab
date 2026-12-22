# -*- coding: utf-8 -*-

__title__ = "3-Diâmetros Águas"
__doc__ = "Coloca os tubos, curvas, tês e válvulas com o diâmetro comercial que cumpre o diâmetro de cálculo (Dcal)"
__author__ = "Joao Ferreira, OE nº 86233"

# ============================================================
# ORDEM DOS SCRIPTS
#
# 1 -> 2 -> 3 -> 2 (velocidades e perdas reais) -> 4
# ============================================================

import clr
import os
import sys

clr.AddReference("RevitAPI")

from Autodesk.Revit.DB import *
from Autodesk.Revit.DB.Plumbing import Pipe


# ============================================================
# IMPORTAR CLASSES
# ============================================================

grandparent_dir = os.path.abspath(
    os.path.join(
        os.path.dirname(__file__),
        "..",
        "..",
        ".."
    )
)

if grandparent_dir not in sys.path:

    sys.path.insert(
        0,
        grandparent_dir
    )

from classes import RvtApi as rvt
from classes import RvtApiCategory as cat


# ============================================================
# CONFIGURAÇÃO
# ============================================================

# Famílias de válvulas que acompanham o diâmetro do tubo.
# Cada família tem um tipo por diâmetro, identificado pelo
# parâmetro de tipo "Connection Size".

FAMILIAS_VALVULAS = [
    "Válvula Seccionamento",
    "Válvula Retenção"
]

# Pedir confirmação antes de alterar o modelo

CONFIRMAR = globals().get("CONFIRMAR", True)


# ============================================================
# DOCUMENTO
# ============================================================

doc = __revit__.ActiveUIDocument.Document


# ============================================================
# FUNÇÕES
# ============================================================

def mm(valor):

    return round(valor * 304.8, 1)


def nome_rede(elemento):

    p = elemento.get_Parameter(
        BuiltInParameter.RBS_SYSTEM_NAME_PARAM
    )

    if p is None:
        return ""

    return p.AsString() or ""


def e_agua(elemento):

    return nome_rede(elemento).startswith(
        ("AF", "AQ")
    )


def conectores(elemento):

    if isinstance(elemento, Pipe):
        return list(elemento.ConnectorManager.Connectors)

    try:
        return list(elemento.MEPModel.ConnectorManager.Connectors)

    except:
        return []


def e_acessorio(elemento):

    return (
        elemento.Category is not None
        and elemento.Category.Id == ElementId(
            BuiltInCategory.OST_PipeFitting
        )
    )


def tubos_ligados(elemento):

    """
    Devolve o tubo ligado a cada boca do elemento, saltando
    reduções e curvas intermédias.

    Mesma ideia do encontrar_pipe do Dim Esgotos.
    """

    tubos = []

    for conector in conectores(elemento):

        vistos = [elemento.Id]

        fila = [
            ref.Owner for ref in conector.AllRefs
        ]

        while fila:

            atual = fila.pop(0)

            if atual.Id in vistos:
                continue

            vistos.append(atual.Id)

            if isinstance(atual, Pipe):

                tubos.append(atual)

                break

            if e_acessorio(atual):

                bocas = conectores(atual)

                if len(bocas) == 2:

                    for boca in bocas:

                        for ref in boca.AllRefs:

                            fila.append(ref.Owner)

    return tubos


def diametro_comercial(tubo):

    """
    Menor diâmetro nominal, dos tamanhos disponíveis no próprio
    tubo, com diâmetro interior igual ou superior ao Dcal.
    Sem tolerância.
    """

    d_cal = tubo.LookupParameter("Dcal").AsDouble()

    tamanhos = sorted(
        [
            (t.InnerDiameter, t.NominalDiameter)
            for t in tubo.PipeSegment.GetSizes()
            if t.UsedInSizing
        ]
    )

    for interior, nominal in tamanhos:

        if interior * 304.8 >= d_cal - 0.0001:
            return nominal

    return None


def pontas_soltas(elementos):

    return len(
        [
            c
            for e in elementos
            for c in conectores(e)
            if not c.IsConnected
        ]
    )


# ============================================================
# TRANSAÇÃO SEM JANELAS DE AVISO
# ============================================================

class Avisos(IFailuresPreprocessor):

    def __init__(self):

        self.erros = []

    def PreprocessFailures(self, acesso):

        resultado = FailureProcessingResult.Continue

        for falha in list(acesso.GetFailureMessages()):

            if falha.GetSeverity() == FailureSeverity.Warning:

                acesso.DeleteWarning(falha)

            else:

                self.erros.append(
                    falha.GetDescriptionText()
                )

                resultado = (
                    FailureProcessingResult.ProceedWithRollBack
                )

        return resultado


def executar(nome, funcao):

    t = Transaction(doc, nome)

    avisos = Avisos()

    opcoes = t.GetFailureHandlingOptions()
    opcoes.SetFailuresPreprocessor(avisos)
    opcoes.SetClearAfterRollback(True)
    t.SetFailureHandlingOptions(opcoes)

    t.Start()

    try:

        funcao()

    except:

        t.RollBack()

        raise

    if t.Commit() != TransactionStatus.Committed:

        raise Exception(
            "{}: {}".format(
                nome,
                " | ".join(avisos.erros) or "não foi possível gravar"
            )
        )


# ============================================================
# ELEMENTOS
# ============================================================

def obter(categoria):

    return [
        e for e in rvt.get_elements_bycategory(doc, categoria)
        if e_agua(e)
    ]


tubos = obter(cat.PIPES)


# ============================================================
# CONFIRMAR QUE OS SCRIPTS 1 E 2 JÁ CORRERAM
# ============================================================

por_calcular = [
    p for p in tubos
    if not p.LookupParameter("Troço").AsString()
    or p.LookupParameter("Dcal").AsDouble() <= 0
]

if not tubos:

    raise Exception(
        "Não há tubos em redes AF ou AQ."
    )

if por_calcular:

    raise Exception(
        "{} tubos sem Troço ou sem Dcal. "
        "Correr primeiro os scripts 1 e 2.".format(
            len(por_calcular)
        )
    )


# ============================================================
# DIÂMETROS PROPOSTOS
# ============================================================

propostos = {}
sem_diametro = []

for p in tubos:

    d = diametro_comercial(p)

    if d is None:

        # Dcal maior do que o maior tamanho disponível
        sem_diametro.append(p)

        d = p.Diameter

    propostos[p.Id] = d


# ------------------------------------------------------------
# Curvas e tês: maior tubo ligado
# ------------------------------------------------------------

def acessorios_a_mudar():

    lista = []

    for f in obter(cat.PIPE_FITTINGS):

        raio = f.LookupParameter("Nominal Radius")

        if raio is None or raio.IsReadOnly:
            continue

        ligados = tubos_ligados(f)

        if not ligados:
            continue

        novo = max(
            [propostos[p.Id] for p in ligados]
        ) / 2.0

        if abs(novo - raio.AsDouble()) > 0.00001:

            lista.append((raio, novo))

    return lista


# ------------------------------------------------------------
# Válvulas: tipo da mesma família com o diâmetro do tubo
# ------------------------------------------------------------

valvulas = []
valvulas_sem_tipo = []

for v in obter(cat.PIPE_ACCESSORIES):

    familia = v.Symbol.Family

    if familia.Name not in FAMILIAS_VALVULAS:
        continue

    ligados = tubos_ligados(v)

    if not ligados:
        continue

    d = max(
        [propostos[p.Id] for p in ligados]
    )

    tipo_novo = None

    for tipo_id in familia.GetFamilySymbolIds():

        tipo = doc.GetElement(tipo_id)

        tamanho = tipo.LookupParameter("Connection Size")

        if (
            tamanho is not None
            and abs(tamanho.AsDouble() - d) < 0.0001
        ):

            tipo_novo = tipo

    if tipo_novo is None:

        valvulas_sem_tipo.append((v, d))

    elif tipo_novo.Id != v.Symbol.Id:

        valvulas.append((v, tipo_novo, d))


# ============================================================
# LISTA DE ALTERAÇÕES
# ============================================================

tubos_a_mudar = [
    p for p in tubos
    if abs(propostos[p.Id] - p.Diameter) > 0.00001
]

resumo = {}

for p in tubos_a_mudar:

    chave = (
        nome_rede(p),
        p.LookupParameter("Troço").AsString(),
        mm(p.Diameter),
        mm(propostos[p.Id])
    )

    resumo[chave] = resumo.get(chave, 0) + 1


print("")
print("==========================================")
print("DIÂMETROS PROPOSTOS")
print("==========================================")

for rede, troco, atual, novo in sorted(resumo):

    print(
        "{} | {} | DN{:g} -> DN{:g} | {} tubo(s)".format(
            rede,
            troco,
            atual,
            novo,
            resumo[(rede, troco, atual, novo)]
        )
    )

for v, tipo, d in valvulas:

    print(
        "{} | {} {} | {:g} -> {:g} mm".format(
            nome_rede(v),
            v.Symbol.Family.Name,
            v.Id,
            mm(v.Symbol.LookupParameter("Connection Size").AsDouble()),
            mm(d)
        )
    )

for v, d in valvulas_sem_tipo:

    print(
        "AVISO: {} {} não tem tipo de {:g} mm".format(
            v.Symbol.Family.Name,
            v.Id,
            mm(d)
        )
    )

for p in sem_diametro:

    print(
        "AVISO: o tubo {} precisa de {:g} mm e não há "
        "tamanho disponível".format(
            p.Id,
            p.LookupParameter("Dcal").AsDouble()
        )
    )

mensagem = (
    "{} tubos e {} válvulas a mudar.".format(
        len(tubos_a_mudar),
        len(valvulas)
    )
)

print("")
print(mensagem)


# ============================================================
# CONFIRMAR
# ============================================================

ha_alteracoes = bool(
    tubos_a_mudar
    or valvulas
    or acessorios_a_mudar()
)

avancar = ha_alteracoes

if ha_alteracoes and CONFIRMAR:

    from pyrevit import forms

    avancar = forms.alert(
        mensagem + "\n\nA lista está na janela de resultados. "
        "Alterar o modelo?",
        title="3-Diâmetros Águas",
        yes=True,
        no=True
    )


# ============================================================
# ALTERAR O MODELO
# ============================================================

def mudar_tubos():

    for p in tubos_a_mudar:

        p.LookupParameter("Diameter").Set(
            propostos[p.Id]
        )


def mudar_acessorios():

    # A lista é feita antes de mudar qualquer acessório
    for raio, novo in acessorios_a_mudar():

        raio.Set(novo)


def mudar_valvulas():

    for v, tipo, d in valvulas:

        if not tipo.IsActive:

            tipo.Activate()

    doc.Regenerate()

    for v, tipo, d in valvulas:

        v.ChangeTypeId(tipo.Id)


def rede_completa():

    return (
        obter(cat.PIPES)
        + obter(cat.PIPE_FITTINGS)
        + obter(cat.PIPE_ACCESSORIES)
    )


if not ha_alteracoes:

    print("Os diâmetros já estão certos, não há nada a alterar.")

elif not avancar:

    print("Cancelado: o modelo não foi alterado.")

else:

    soltas_antes = pontas_soltas(rede_completa())

    tg = TransactionGroup(
        doc,
        "Diâmetros Águas"
    )

    tg.Start()

    try:

        executar("Diâmetros dos tubos", mudar_tubos)
        executar("Diâmetros dos acessórios", mudar_acessorios)
        executar("Tipos das válvulas", mudar_valvulas)

        # ----------------------------------------------------
        # Verificar o resultado
        # ----------------------------------------------------

        soltas_depois = pontas_soltas(rede_completa())

        if soltas_depois > soltas_antes:

            raise Exception(
                "{} ligações perdidas".format(
                    soltas_depois - soltas_antes
                )
            )

        errados = [
            p for p in obter(cat.PIPES)
            if p.Id in propostos
            and abs(p.Diameter - propostos[p.Id]) > 0.00001
        ]

        if errados:

            raise Exception(
                "{} tubos não ficaram com o diâmetro "
                "proposto".format(
                    len(errados)
                )
            )

        tg.Assimilate()

        print("Diâmetros alterados com sucesso.")
        print(
            "Correr outra vez o script 2 para atualizar "
            "velocidades e perdas de carga."
        )

    except Exception as ex:

        tg.RollBack()

        print("ERRO, o modelo não foi alterado:")
        print(str(ex))

        raise
