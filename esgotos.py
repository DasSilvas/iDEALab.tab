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

# Rede pluvial, que os botões dos domésticos ignoram: as famílias com nome
# começado por EP e tudo o que tenha este Sim/Não ligado
PREFIXO_PLUVIAL = "EP "
PARAM_PLUVIAL = "Pluvial"

# Uma família é caixa se o nome tiver uma destas palavras
NOMES_CAIXA = ["Camara_Inspeccao", "Caixa"]

# Parâmetro de tipo com a altura da caixa: usa o primeiro que existir
PARAMS_ALTURA = ["Altura Caixa", "Altura"]

# Parâmetro Sim/Não, no aparelho ou no Room: os aparelhos são usados ao
# mesmo tempo (balneários, internatos). Sem ele, conta como habitação.
PARAM_SIMULTANEO = "Uso Simultaneo"

# Parâmetro Sim/Não que identifica a última caixa
PARAM_FINAL = "Caixa de Ramal"

# Parâmetro Sim/Não da caixa da rede pública, na rua: recebe a caixa de ramal
PARAM_PUBLICA = "Caixa Publica"

# Nomes dos compartimentos do link, {id do aparelho: nome}: ver ler_nomes
NOMES_SALAS = {}

# Identifica a marca que o botão 1 deixa no que cria, para o 4 o apagar
GUID_CRIADO = "5b0f6c1e-7a2d-4c53-9f38-1e86233a0c41"
# A da rede pluvial é outra, para cada botão 4 só apagar a sua
GUID_PLUVIAL = "e2c94a77-1f6b-4d08-b3a5-90d7c81f5e26"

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


def e_pluvial(elemento):
    """Caleira, descarga ou caixa da rede pluvial."""
    try:
        if nome_familia(elemento).startswith(PREFIXO_PLUVIAL):
            return True
    except:
        pass
    return marcado(elemento, PARAM_PLUVIAL)


def obter_caixas(doc):
    """Caixas dos esgotos domésticos."""
    return [f for f in obter(doc, BuiltInCategory.OST_PlumbingFixtures)
            if e_caixa(f) and not e_pluvial(f)]


def obter_aparelhos(doc):
    """Aparelhos sanitários com pelo menos um conector de esgoto."""
    lista = []
    for f in obter(doc, BuiltInCategory.OST_PlumbingFixtures):
        if (not e_caixa(f) and not e_pluvial(f)
                and conector_esgoto(f) is not None):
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


def dn_conector(aparelho):
    """DN do conector de esgoto, que é o mínimo do ramal; None sem ele."""
    try:
        return int(round(conector_esgoto(aparelho).Radius * 2 * 304.8))
    except:
        return None


def caixas_finais(caixas):
    """Caixas com o parâmetro Caixa de Ramal ligado."""
    return [c for c in caixas if marcado(c, PARAM_FINAL)]


def caixas_publicas(caixas):
    return [c for c in caixas if marcado(c, PARAM_PUBLICA)]


def nome_completo(aparelho):
    return "{} {}".format(nome_familia(aparelho), aparelho.Name)


def elemento_sala(aparelho):
    """Room ou Space do aparelho; None se não houver."""
    for nome in ["Room", "Space"]:
        try:
            r = getattr(aparelho, nome)
            if r is not None and not isinstance(r, SpatialElement):
                # No IronPython vem um indexador, pedido por fase
                r = r[list(aparelho.Document.Phases)[-1]]
            if r is not None:
                return r
        except:
            pass
    return None


def sala(aparelho):
    r = elemento_sala(aparelho)
    return str(r.Id) if r is not None else None


def uso_simultaneo(aparelho):
    """
    True ou False, conforme o parâmetro. O valor do aparelho vale mais do
    que o do compartimento. Sem parâmetro, um balneário é de uso
    simultâneo; None nos outros casos.
    """
    for e in [aparelho, elemento_sala(aparelho)]:
        p = e.LookupParameter(PARAM_SIMULTANEO) if e is not None else None
        if p is not None and p.HasValue:
            return p.AsInteger() == 1
    if "balne" in nome_sala(aparelho).lower():
        return True
    return None


def nome_sala(aparelho):
    nome = NOMES_SALAS.get(aparelho.Id.ToString())
    if nome:
        return nome
    r = elemento_sala(aparelho)
    p = r.get_Parameter(BuiltInParameter.ROOM_NAME) if r is not None else None
    return (p.AsString() or "") if p is not None else ""


def balnearios(aparelhos):
    """Balneários contados com uso simultâneo por causa do nome."""
    return sorted(set([nome_sala(a) for a in aparelhos
                       if "balne" in nome_sala(a).lower()
                       and uso_simultaneo(a)]))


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


def a_prumo(tubo):
    """Vertical a sério: as diagonais a 45° do pé não contam."""
    o = [c.Origin for c in conectores(tubo)]
    return (len(o) == 2 and abs(o[0].X - o[1].X) + abs(o[0].Y - o[1].Y)
            < 0.05 * abs(o[0].Z - o[1].Z))


def e_queda(tubo):
    """Troço curto a descer a 45°, à entrada de uma forquilha."""
    return inclinacao(tubo) > 0.3


def tipo_tubo(tubo):
    """TQ, COL, RNI ou "" (ramal individual ou por classificar)."""
    if marcado(tubo, "Tubo de Queda"):
        return "TQ"
    if marcado(tubo, "Colector"):
        return "COL"
    if marcado(tubo, "RNI"):
        return "RNI"
    return ""


PARAMS_CALCULO = ["Qcal", "Dcal", "Velocidade", "Tensao Arrastamento", "h/d"]


def validar_parametros(tubos, caixas, calculo=PARAMS_CALCULO):
    """Para antes de escrever se faltar algum parâmetro no modelo."""
    if not tubos:
        raise Exception(
            "Não há tubos com o tipo de sistema {}.".format(SISTEMA))
    faltam = set()
    for nome in ["Troço", "Tubo de Queda", "RNI", "Colector"] + calculo:
        if [t for t in tubos if t.LookupParameter(nome) is None]:
            faltam.add("tubos: " + nome)
    for nome in ["Caudal acumulado", "Diâmetro"]:
        if [c for c in caixas if c.LookupParameter(nome) is None]:
            faltam.add("caixas: " + nome)
    if faltam:
        raise Exception(
            "Parâmetros em falta: {}".format(", ".join(sorted(faltam))))


def validar(tubos, caixas):
    """Para antes de calcular se a rede não estiver marcada."""
    validar_parametros(tubos, caixas)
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


def ligacoes_caixa(doc, caixa, so_sistema=None):
    """
    (saídas, entradas) de uma caixa. Entradas: as do sistema pedido ou, sem
    ele, todas menos as pluviais.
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
    # Só conta o tubo que acaba na caixa (ponta livre lá dentro); os outros
    # pedaços do mesmo ramal também podem tocar-lhe e contariam a dobrar
    margem = 0.02 / PE

    def acaba_aqui(t):
        for c in conectores(t):
            o = c.Origin
            if (not c.IsConnected
                    and bb.Min.X - margem <= o.X <= bb.Max.X + margem
                    and bb.Min.Y - margem <= o.Y <= bb.Max.Y + margem
                    and bb.Min.Z - margem <= o.Z <= bb.Max.Z + margem):
                return True
        return False

    entradas = [t for t in tocam if isinstance(t, Pipe)
                and t.Id not in ids
                and (sistema(t) == so_sistema if so_sistema
                     else sistema(t) != SISTEMA_PLUVIAL)
                and acaba_aqui(t)]
    return saidas, entradas


def _vizinhos(elemento):
    r = []
    for boca in conectores(elemento):
        for ref in boca.AllRefs:
            dono = ref.Owner
            if dono.Id != elemento.Id and [
                    c for c in [BuiltInCategory.OST_PipeCurves,
                                BuiltInCategory.OST_PipeFitting,
                                BuiltInCategory.OST_PipeAccessory,
                                BuiltInCategory.OST_PlumbingFixtures]
                    if e_categoria(dono, c)]:
                r.append(dono)
    return r


def aparelhos_a_montante(doc, tubos, caixas, caudal_por_nome):
    """
    {tubo: (n, n_sim, q_sim)}: quantos aparelhos descarregam em cada tubo,
    quantos são de uso simultâneo e o caudal destes. Segue a rede de caixa
    em caixa. Os tubos que não conseguir seguir ficam de fora.
    """
    por_id = dict([(c.Id, c) for c in caixas])
    ligacoes = dict([(c.Id, ligacoes_caixa(doc, c)) for c in caixas])
    conta = {}
    totais = {}
    em_curso = set()

    def soma(a, b):
        return (a[0] + b[0], a[1] + b[1], a[2] + b[2])

    def do_aparelho(aparelho, tubo):
        if not uso_simultaneo(aparelho):
            return (1, 0, 0.0)
        q = caudal(tubo) if isinstance(tubo, Pipe) else 0.0
        if q <= 0:
            q = caudal_por_nome(nome_completo(aparelho)) or 0.0
        return (1, 1, q)

    def percorrer(raiz):
        """Conta tudo o que está a montante da raiz e devolve o total."""
        ordem = [raiz]
        pai = {raiz.Id: None}
        valor = {raiz.Id: (0, 0, 0.0)}
        for e in ordem:             # a lista cresce durante o ciclo
            if e_categoria(e, BuiltInCategory.OST_PlumbingFixtures):
                continue
            for v in _vizinhos(e):
                if v.Id in pai:
                    continue
                pai[v.Id] = e.Id
                valor[v.Id] = (0, 0, 0.0)
                if v.Id in por_id:
                    valor[v.Id] = da_caixa(v.Id)
                elif e_categoria(v, BuiltInCategory.OST_PlumbingFixtures):
                    valor[v.Id] = do_aparelho(v, e)
                ordem.append(v)
        for e in reversed(ordem):
            if pai[e.Id] is not None:
                valor[pai[e.Id]] = soma(valor[pai[e.Id]], valor[e.Id])
            if isinstance(e, Pipe):
                conta[e.Id] = valor[e.Id]
        return valor[raiz.Id]

    def da_caixa(i):
        if i in totais:
            return totais[i]
        if i in em_curso:
            raise Exception("Há caixas ligadas em círculo: {}.".format(i))
        em_curso.add(i)
        total = (0, 0, 0.0)
        for entrada in ligacoes[i][1]:
            total = soma(total, percorrer(entrada))
        em_curso.discard(i)
        totais[i] = total
        return total

    for i in por_id:
        da_caixa(i)

    # Depois da última caixa: tudo leva o total dela
    for i in por_id:
        fila = [t for t in ligacoes[i][0] if t.Id not in conta]
        vistos = set([t.Id for t in fila])
        for e in fila:
            if isinstance(e, Pipe):
                conta[e.Id] = totais[i]
            for v in _vizinhos(e):
                if v.Id not in vistos and not e_categoria(
                        v, BuiltInCategory.OST_PlumbingFixtures):
                    vistos.add(v.Id)
                    fila.append(v)

    # Redes que ainda não chegam a uma caixa: a saída é a ponta solta com
    # mais caudal
    soltos = [t for t in tubos if caudal(t) > 0
              and [c for c in conectores(t) if not c.IsConnected]]
    for t in sorted(soltos, key=lambda x: -caudal(x)):
        if t.Id not in conta:
            percorrer(t)

    return dict([(i, conta[i]) for i in conta if conta[i][0] > 0])


# ============================================================
# CAIXAS
# ============================================================

def marca_de(e):
    return e.get_Parameter(
        BuiltInParameter.ALL_MODEL_MARK).AsString() or ""


def nome_queda(tubos, prefixo="TQ"):
    """
    TQ.nn de um tubo de queda: o Troço ou, se faltar, o Mark, onde se
    escrevia antes. "" se não tiver nenhum.
    """
    for m in [troco(t) for t in tubos] + [marca_de(t) for t in tubos]:
        if m.startswith(prefixo + ".") and m[len(prefixo) + 1:].isdigit():
            return m
    return ""


def limpar_mark(tubo):
    """O nome está no Troço: tira o TQ.nn repetido do Mark."""
    if marca_de(tubo).startswith("TQ."):
        tubo.get_Parameter(BuiltInParameter.ALL_MODEL_MARK).Set("")
        return True
    return False


def meia_largura(caixa):
    """Metade da largura e do comprimento em planta (x, y), em metros."""
    bb = caixa.get_BoundingBox(None)
    return ((bb.Max.X - bb.Min.X) * PE / 2, (bb.Max.Y - bb.Min.Y) * PE / 2)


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


def _esquema(guid=GUID_CRIADO):
    from Autodesk.Revit.DB import ExtensibleStorage as ES
    from System import Guid, String
    g = Guid(guid)
    esquema = ES.Schema.Lookup(g)
    if esquema is None:
        b = ES.SchemaBuilder(g)
        b.SetReadAccessLevel(ES.AccessLevel.Public)
        b.SetWriteAccessLevel(ES.AccessLevel.Public)
        b.SetSchemaName("iDEALab_Esgotos" if guid == GUID_CRIADO
                        else "iDEALab_Pluviais")
        b.AddSimpleField("Origem", String)
        esquema = b.Finish()
    return ES, esquema


def marcar_criado(e, guia="", guid=GUID_CRIADO):
    """
    Marca invisível: foi o botão 1 que criou este elemento. guia: o texto
    da guia que lhe deu origem, para o botão 4 a repor.
    """
    from System import String
    ES, esquema = _esquema(guid)
    dados = ES.Entity(esquema)
    dados.Set[String]("Origem", "1-Tracado" + ("|" + guia if guia else ""))
    e.SetEntity(dados)


def origem(e):
    """O que marcar_criado escreveu; "" se não foi o botão 1."""
    from System import String
    ES, esquema = _esquema()
    dados = e.GetEntity(esquema)
    return dados.Get[String]("Origem") if dados.IsValid() else ""


def criados(doc, guid=GUID_CRIADO):
    """Os elementos criados pelo botão 1, e só esses."""
    from System import Guid
    ES, esquema = _esquema(guid)
    return list(FilteredElementCollector(doc).WhereElementIsNotElementType()
                .WherePasses(ES.ExtensibleStorageFilter(Guid(guid))))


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
