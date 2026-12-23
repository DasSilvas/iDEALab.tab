# -*- coding: utf-8 -*-
""" Leitura e escrita da rede de esgotos no Revit.
Comum aos botões 1, 2 e 3 do menu Esgotos.
"""

import clr

clr.AddReference("RevitAPI")

from Autodesk.Revit.DB import *
from Autodesk.Revit.DB.Plumbing import Pipe, PipeSystemType

# ============================================================
# NOMES USADOS NO MODELO (alterar aqui)
# ============================================================

SISTEMA = "Sanitary"         # nome do tipo de sistema dos esgotos
SISTEMA_PLUVIAL = "Pluvial"  # ignorado nas caixas

# Uma família é caixa se o nome tiver uma destas palavras
NOMES_CAIXA = ["Camara_Inspeccao", "Caixa"]

# Parâmetro de tipo com a altura da caixa: usa o primeiro que existir
PARAMS_ALTURA = ["Altura Caixa", "Altura"]

PE = 0.3048


# ============================================================
# LEITURA
# ============================================================

def e_categoria(elemento, categoria):
    return (elemento.Category is not None
            and elemento.Category.Id == ElementId(categoria))


def obter(doc, categoria):
    return list(FilteredElementCollector(doc).OfCategory(categoria)
                .WhereElementIsNotElementType().ToElements())


def conectores(elemento):
    if isinstance(elemento, Pipe):
        lista = elemento.ConnectorManager.Connectors
    else:
        try:
            lista = elemento.MEPModel.ConnectorManager.Connectors
        except:
            return []
    return [c for c in lista if c.Domain == Domain.DomainPiping]


def sistema(tubo):
    p = tubo.get_Parameter(BuiltInParameter.RBS_PIPING_SYSTEM_TYPE_PARAM)
    return (p.AsValueString() or "") if p is not None else ""


def tubos_esgoto(doc):
    return [t for t in obter(doc, BuiltInCategory.OST_PipeCurves)
            if isinstance(t, Pipe) and sistema(t) == SISTEMA]


def nome_familia(elemento):
    return elemento.Symbol.Family.Name


def e_caixa(elemento):
    try:
        nome = nome_familia(elemento)
    except:
        return False
    return any([n in nome for n in NOMES_CAIXA])


def obter_caixas(doc):
    return [f for f in obter(doc, BuiltInCategory.OST_PlumbingFixtures)
            if e_caixa(f)]


def obter_aparelhos(doc):
    """Aparelhos sanitários com pelo menos um conector de esgoto."""
    lista = []
    for f in obter(doc, BuiltInCategory.OST_PlumbingFixtures):
        if not e_caixa(f) and conector_esgoto(f) is not None:
            lista.append(f)
    return lista


def conector_esgoto(aparelho):
    for c in conectores(aparelho):
        try:
            if c.PipeSystemType == PipeSystemType.Sanitary:
                return c
        except:
            pass
    return None


def nome_completo(aparelho):
    return "{} {}".format(nome_familia(aparelho), aparelho.Name)


def sala(aparelho):
    """Id do Room ou do Space do aparelho; None se não houver."""
    for nome in ["Room", "Space"]:
        try:
            r = getattr(aparelho, nome)
            if r is not None:
                return str(r.Id)
        except:
            pass
    return None


def vertical(tubo):
    p = [c.Origin for c in conectores(tubo)]
    if len(p) < 2:
        return False
    dx, dy = p[0].X - p[1].X, p[0].Y - p[1].Y
    return abs(p[0].Z - p[1].Z) > (dx * dx + dy * dy) ** 0.5


def marcado(tubo, nome):
    p = tubo.LookupParameter(nome)
    return p is not None and p.AsInteger() == 1


def caudal(tubo):
    p = tubo.get_Parameter(BuiltInParameter.RBS_PIPE_FIXTURE_UNITS_PARAM)
    return p.AsDouble() if p is not None else 0.0


def troco(tubo):
    p = tubo.LookupParameter("Troço")
    return (p.AsString() or "") if p is not None else ""


def inclinacao(tubo):
    return abs(tubo.get_Parameter(
        BuiltInParameter.RBS_PIPE_SLOPE).AsDouble())


def tipo_tubo(tubo):
    """TQ, COL, RNI ou "" (ramal individual ou por classificar)."""
    if marcado(tubo, "Tubo de Queda"):
        return "TQ"
    if marcado(tubo, "Colector"):
        return "COL"
    if marcado(tubo, "RNI"):
        return "RNI"
    return ""


def validar(tubos, caixas):
    """Para antes de escrever se faltar alguma coisa no modelo."""
    if not tubos:
        raise Exception(
            "Não há tubos com o tipo de sistema {}.".format(SISTEMA))
    faltam = set()
    for nome in ["Troço", "Tubo de Queda", "RNI", "Colector", "Qcal",
                 "Dcal", "Velocidade", "Tensao Arrastamento", "h/d"]:
        if [t for t in tubos if t.LookupParameter(nome) is None]:
            faltam.add("tubos: " + nome)
    for nome in ["Caudal acumulado", "Diâmetro"]:
        if [c for c in caixas if c.LookupParameter(nome) is None]:
            faltam.add("caixas: " + nome)
    if faltam:
        raise Exception(
            "Parâmetros em falta: {}".format(", ".join(sorted(faltam))))
    if not [t for t in tubos if tipo_tubo(t)]:
        raise Exception("Nenhum tubo marcado como Tubo de Queda, RNI "
                        "ou Colector.")
    sem_nome = [t for t in tubos
                if tipo_tubo(t) in ("TQ", "RNI") and not troco(t)]
    if sem_nome:
        raise Exception("Tubos de queda ou RNI sem Troço: {}".format(
            ", ".join([str(t.Id) for t in sem_nome])))


# ============================================================
# LIGAÇÕES
# ============================================================

def tubos_ligados(elemento):
    """Tubo ligado a cada boca, saltando acessórios de duas bocas."""
    tubos = []
    for conector in conectores(elemento):
        vistos = [elemento.Id]
        fila = [ref.Owner for ref in conector.AllRefs]
        while fila:
            atual = fila.pop(0)
            if atual.Id in vistos:
                continue
            vistos.append(atual.Id)
            if isinstance(atual, Pipe):
                tubos.append(atual)
                break
            if e_categoria(atual, BuiltInCategory.OST_PipeFitting):
                bocas = conectores(atual)
                if len(bocas) == 2:
                    for boca in bocas:
                        for ref in boca.AllRefs:
                            fila.append(ref.Owner)
    return tubos


def ramal_do_aparelho(aparelho):
    """
    Tubos do ramal individual: do aparelho até ao primeiro tê, caixa ou
    tubo marcado como TQ, RNI ou Colector.
    """
    inicio = conector_esgoto(aparelho)
    ramal = []
    vistos = [aparelho.Id]
    fila = [ref.Owner for ref in inicio.AllRefs]
    while fila:
        atual = fila.pop(0)
        if atual.Id in vistos:
            continue
        vistos.append(atual.Id)
        if isinstance(atual, Pipe):
            if tipo_tubo(atual) or sistema(atual) != SISTEMA:
                continue
            ramal.append(atual)
        elif not (e_categoria(atual, BuiltInCategory.OST_PipeFitting)
                  and len(conectores(atual)) == 2):
            continue
        for boca in conectores(atual):
            for ref in boca.AllRefs:
                fila.append(ref.Owner)
    return ramal


def ligacoes_caixa(doc, caixa):
    """
    (saídas, entradas) de uma caixa.
    Saída: tubo ligado ao conector da caixa.
    Entradas: tubos que só tocam na caixa, sem estarem ligados a ela.
    """
    saidas = []
    for c in conectores(caixa):
        for ref in c.AllRefs:
            if isinstance(ref.Owner, Pipe):
                saidas.append(ref.Owner)
    ids = [t.Id for t in saidas]
    bb = caixa.get_BoundingBox(None)
    filtro = BoundingBoxIntersectsFilter(Outline(bb.Min, bb.Max))
    tocam = (FilteredElementCollector(doc)
             .OfCategory(BuiltInCategory.OST_PipeCurves)
             .WhereElementIsNotElementType()
             .WherePasses(filtro).ToElements())
    entradas = [t for t in tocam if isinstance(t, Pipe)
                and t.Id not in ids and sistema(t) != SISTEMA_PLUVIAL]
    return saidas, entradas


# ============================================================
# CAIXAS
# ============================================================

def direcao_saida(doc, caixa):
    """Vetor (x, y) do tubo de saída já modelado; None se não houver."""
    p = caixa.Location.Point
    for tubo in ligacoes_caixa(doc, caixa)[0]:
        vetores = [(c.Origin.X - p.X, c.Origin.Y - p.Y)
                   for c in conectores(tubo)]
        if vetores:
            v = max(vetores, key=lambda u: u[0] ** 2 + u[1] ** 2)
            if v[0] ** 2 + v[1] ** 2 > 0.01:
                return v
    return None


def altura_caixa(doc, caixa):
    """Altura do type da caixa, em metros."""
    tipo = doc.GetElement(caixa.GetTypeId())
    for nome in PARAMS_ALTURA:
        p = tipo.LookupParameter(nome)
        if p is not None and p.StorageType == StorageType.Double:
            return p.AsDouble() * PE
    nomes = sorted([p.Definition.Name for p in tipo.Parameters
                    if p.StorageType == StorageType.Double])
    raise Exception(
        "Não encontrei a altura na família {}. Acrescentar o nome certo a "
        "PARAMS_ALTURA, no esgotos.py. Parâmetros do type: {}".format(
            nome_familia(caixa), ", ".join(nomes)))


# ============================================================
# TRANSAÇÕES SEM JANELAS DE AVISO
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
                self.erros.append(falha.GetDescriptionText())
                resultado = FailureProcessingResult.ProceedWithRollBack
        return resultado


def executar(doc, nome, funcao):
    t = Transaction(doc, nome)
    avisos = Avisos()
    opcoes = t.GetFailureHandlingOptions()
    opcoes.SetFailuresPreprocessor(avisos)
    opcoes.SetClearAfterRollback(True)
    t.SetFailureHandlingOptions(opcoes)
    t.Start()
    try:
        resultado = funcao()
    except:
        t.RollBack()
        raise
    if t.Commit() != TransactionStatus.Committed:
        raise Exception("{}: {}".format(
            nome, " | ".join(avisos.erros) or "não foi possível gravar"))
    return resultado
