# -*- coding: utf-8 -*-
""" Leitura do modelo para a rede predial de águas pluviais: áreas de
drenagem, caleiras, caixas e tubos. As contas estão no rpae_pluviais.py.
"""

import unicodedata

from Autodesk.Revit.DB import *

import esgotos as esg
import rpae_pluviais as regras

# ============================================================
# NOMES USADOS NO MODELO (alterar aqui)
# ============================================================

SISTEMA = esg.SISTEMA_PLUVIAL        # nome do tipo de sistema
VISTA_AREAS = "EP_Drenar"            # início do nome das Area Plan
FAMILIA_CALEIRA = "EP FVPS - Descarga Caleira"

# Sim/Não: na caleira, o tubo de queda descarrega direto no terreno; na
# caixa, é a última e descarrega no terreno
PARAM_TERRENO = "Descarga Terreno"

# Parâmetros da caleira
P_CAUDAL = "Caudal"                  # os Fixture Units do conector, l/min
P_AREA = "Area Drenada"
P_AGUA = "Altura Agua"
P_CAPACIDADE = "Capacidade"          # l/min
P_INCLINACAO = "Inclinacao"          # %
P_LARGURA, P_ALTURA, P_DIAMETRO = ("Caleira_Largura", "Caleira_Altura",
                                   "Caleira_Diametro")
P_KS = "Ks"

# Facultativos, em Project Information. Sem eles valem os do rpae_pluviais.py
P_REGIAO = "Pluvial Regiao"          # texto: A, B ou C
P_RETORNO = "Pluvial Retorno"        # anos: 5, 10, 20, 50 ou 100
P_CHEIA = "Pluvial Seccao Cheia"     # Sim/Não

PE = esg.PE


# ============================================================
# PARÂMETROS
# ============================================================

def _simples(nome):
    """Sem acentos nem maiúsculas: Altura Água e altura agua são iguais."""
    n = unicodedata.normalize("NFD", nome if isinstance(nome, type(u""))
                              else nome.decode("utf-8"))
    return u"".join([c for c in n
                     if unicodedata.category(c) != "Mn"]).lower().strip()


def parametro(e, nome):
    p = e.LookupParameter(nome)
    if p is not None:
        return p
    alvo = _simples(nome)
    for p in e.Parameters:
        if _simples(p.Definition.Name) == alvo:
            return p
    return None


def numero(e, nome, falta=0.0):
    p = parametro(e, nome)
    if p is None or p.StorageType != StorageType.Double:
        return falta
    return p.AsDouble()


def opcoes(doc):
    """(região, retorno, secção cheia) do projeto."""
    info = doc.ProjectInformation
    regiao, retorno, cheia = (regras.REGIAO, regras.RETORNO,
                              regras.SECCAO_CHEIA)
    p = parametro(info, P_REGIAO)
    if p is not None and (p.AsString() or "").strip():
        regiao = p.AsString().strip().upper()
    p = parametro(info, P_RETORNO)
    if p is not None:
        texto = (p.AsString() or "").strip()
        if p.StorageType == StorageType.Integer:
            texto = str(p.AsInteger())
        elif p.StorageType == StorageType.Double:
            texto = str(int(round(p.AsDouble())))
        if texto and texto != "0":
            retorno = int(texto)
    p = parametro(info, P_CHEIA)
    if p is not None and p.HasValue:
        cheia = p.AsInteger() == 1
    return regiao, retorno, cheia


# ============================================================
# ELEMENTOS
# ============================================================

def tubos(doc):
    return [t for t in esg.obter(doc, BuiltInCategory.OST_PipeCurves)
            if isinstance(t, esg.Pipe) and esg.sistema(t) == SISTEMA]


def caixas(doc):
    return [f for f in esg.obter(doc, BuiltInCategory.OST_PlumbingFixtures)
            if esg.e_caixa(f) and esg.marcado(f, esg.PARAM_PLUVIAL)]


def caixas_finais(lista):
    return [c for c in lista if esg.marcado(c, esg.PARAM_FINAL)
            or esg.marcado(c, PARAM_TERRENO)]


def ligacoes_caixa(doc, caixa):
    return esg.ligacoes_caixa(doc, caixa, SISTEMA)


def e_caleira(e):
    try:
        return esg.nome_familia(e) == FAMILIA_CALEIRA
    except:
        return False


def caleiras(doc):
    return [f for f in esg.obter(doc, BuiltInCategory.OST_PlumbingFixtures)
            if e_caleira(f)]


def dn_caleira(caleira):
    """DN do conector, que é o do tubo de queda à entrada."""
    return int(round(esg.conector_esgoto(caleira).Radius * 2 * 304.8))


def medidas(doc, caleira):
    """dict com as medidas da caleira, em metros, inclinação em % e Ks."""
    tipo = doc.GetElement(caleira.GetTypeId())
    r = {"largura": numero(tipo, P_LARGURA) * PE,
         "altura": numero(tipo, P_ALTURA) * PE,
         "diametro": numero(tipo, P_DIAMETRO) * PE,
         "ks": numero(tipo, P_KS) or regras.KS_CALEIRA,
         "i": numero(caleira, P_INCLINACAO) or regras.INCLINACAO_CALEIRA}
    if r["diametro"] > 0:
        r["nome"] = "meia cana {:.0f}".format(r["diametro"] * 1000)
    else:
        r["nome"] = "{:.0f}x{:.0f}".format(r["largura"] * 1000,
                                           r["altura"] * 1000)
    return r


def validar_caleiras(doc, lista):
    if not lista:
        raise Exception("Não há nenhuma família {} no modelo.".format(
            FAMILIA_CALEIRA))
    faltam = set()
    for c in lista:
        for nome in [P_CAUDAL, P_AREA, P_AGUA, P_CAPACIDADE]:
            p = parametro(c, nome)
            if p is None:
                faltam.add(nome)
            elif p.IsReadOnly:
                faltam.add(nome + " (bloqueado)")
        if esg.conector_esgoto(c) is None:
            faltam.add("conector Sanitary")
    if faltam:
        raise Exception("Em falta na {}, por instância: {}".format(
            FAMILIA_CALEIRA, ", ".join(sorted(faltam))))


# ============================================================
# ÁREAS
# ============================================================

def vistas_areas(doc):
    return [v for v in FilteredElementCollector(doc).OfClass(ViewPlan)
            if v.ViewType == ViewType.AreaPlan and not v.IsTemplate
            and v.Name.startswith(VISTA_AREAS)]


def areas(doc):
    """
    {Id: dict(e, m2, contornos, z)} das áreas das vistas EP_Drenar, e os
    números das que não estão fechadas.
    """
    vistas = vistas_areas(doc)
    if not vistas:
        raise Exception("Não há nenhuma Area Plan com o nome a começar por "
                        "{}.".format(VISTA_AREAS))
    quais = set([(v.AreaScheme.Id.ToString(), v.GenLevel.Id.ToString())
                 for v in vistas])
    opcoes_limite = SpatialElementBoundaryOptions()
    r, abertas = {}, []
    for a in esg.obter(doc, BuiltInCategory.OST_Areas):
        if (a.Location is None or (a.AreaScheme.Id.ToString(),
                                   a.LevelId.ToString()) not in quais):
            continue
        contornos = []
        for volta in a.GetBoundarySegments(opcoes_limite) or []:
            pontos = []
            for s in volta:
                pontos += [(p.X * PE, p.Y * PE)
                           for p in list(s.GetCurve().Tessellate())[:-1]]
            if len(pontos) > 2:
                contornos.append(pontos)
        if a.Area <= 0 or not contornos:
            abertas.append(a.Number)
            continue
        contornos.sort(key=lambda c: -regras.area(c))
        r[a.Id] = {"e": a, "m2": a.Area * PE * PE, "contornos": contornos,
                   "z": doc.GetElement(a.LevelId).Elevation * PE}
    if not r:
        raise Exception("As vistas {} não têm nenhuma área fechada.".format(
            VISTA_AREAS))
    return r, abertas


def ler_caleiras(doc, mudadas=None):
    """
    Junta cada caleira à sua área e calcula-a.
    mudadas: {Id: (x, y, z)} das que vão mudar de sítio.
    Devolve (lista de dict por caleira, avisos, opções).
    """
    regiao, retorno, cheia = opcoes(doc)
    chuva = regras.intensidade(regiao, retorno)
    lista = caleiras(doc)
    validar_caleiras(doc, lista)
    a, abertas = areas(doc)
    avisos = ["área {}: não está fechada, ignorada".format(n)
              for n in abertas]
    pontos = dict([(c.Id, tuple([v * PE for v in (
        c.Location.Point.X, c.Location.Point.Y, c.Location.Point.Z)]))
        for c in lista])
    pontos.update(mudadas or {})
    escolha, falhas = regras.associar(
        pontos, dict([(i, (a[i]["contornos"], a[i]["z"])) for i in a]))
    avisos += ["caleira {}: {}".format(i, texto) for i, texto in falhas]

    donos = {}
    for c in escolha:
        donos.setdefault(escolha[c], []).append(c)
    for i in a:
        if i not in donos:
            avisos.append("área {} ({:.1f} m2): sem caleira, não entra no "
                          "cálculo".format(a[i]["e"].Number, a[i]["m2"]))
    repetidas = set()
    for i in donos:
        if len(donos[i]) > 1:
            repetidas.update(donos[i])
            avisos.append("área {}: tem {} caleiras (ids {}). Dividir a área, "
                          "uma por caleira. Não calculadas".format(
                              a[i]["e"].Number, len(donos[i]),
                              ", ".join(sorted([str(c)
                                                for c in donos[i]]))))

    r = []
    for c in lista:
        x = {"e": c, "area": None, "m2": 0.0, "q": 0.0, "parte": 1.0,
             "capacidade": 0.0, "agua": 0.0}
        x.update(medidas(doc, c))
        x["limite"] = regras.limite_agua(x["largura"], x["altura"],
                                         x["diametro"])
        x["dn"] = dn_caleira(c)
        r.append(x)
        quem = "caleira {}".format(c.Id)
        try:
            x["capacidade"] = regras.capacidade_caleira(
                x["largura"], x["altura"], x["diametro"], x["i"], x["ks"])
        except ValueError as erro:
            avisos.append("{}: {}".format(quem, erro))
        if c.Id not in escolha or c.Id in repetidas:
            continue
        i = escolha[c.Id]
        x["area"], x["m2"] = a[i]["e"], a[i]["m2"]
        quem = "área {}".format(a[i]["e"].Number)
        x["q"] = regras.caudal(x["m2"], chuva)
        x["ponto"], x["contornos"] = pontos[c.Id], a[i]["contornos"]
        x["outras"] = [a[o]["contornos"][0] for o in a
                       if o != i and abs(a[o]["z"] - a[i]["z"]) < 0.01]
        x["parte"], aviso = regras.lado_maior(
            x["ponto"][:2], x["contornos"], x["outras"])
        if aviso:
            avisos.append("{}: {}".format(quem, aviso))
        x["agua"] = regras.altura_agua(x["q"], interior(x["dn"]))
        if x["q"] * x["parte"] > x["capacidade"] + 0.1:
            avisos.append("ATENÇÃO, {}: a caleira {} leva {:.0f} l/min e "
                          "chegam {:.0f}".format(
                              quem, x["nome"], x["capacidade"],
                              x["q"] * x["parte"]))
        if x["agua"] > x["limite"] + 0.0005:
            avisos.append("ATENÇÃO, {}: precisa de {:.0f} mm de água na "
                          "caleira e só pode ter {:.0f}. Aumentar o tubo de "
                          "queda ou a caleira".format(
                              quem, x["agua"] * 1000, x["limite"] * 1000))
        if not regras.CALEIRA_MIN <= x["i"] <= regras.CALEIRA_MAX:
            avisos.append("{}: caleira com {:.2f}%, fora de {} a {}%".format(
                quem, x["i"], regras.CALEIRA_MIN, regras.CALEIRA_MAX))
        if x["dn"] < regras.DN_MIN_TQ:
            avisos.append("{}: descarga DN{}, abaixo do mínimo DN{}".format(
                quem, x["dn"], regras.DN_MIN_TQ))
    return r, avisos, {"regiao": regiao, "retorno": retorno, "cheia": cheia,
                       "chuva": chuva}


def interior(dn):
    """Diâmetro interior do tubo Série B, em mm."""
    import rpae_esgotos
    return rpae_esgotos.D_INTERIOR.get(dn, dn * 0.95)


def escrever_caleira(x):
    e = x["e"]
    parametro(e, P_CAUDAL).Set(round(x["q"], 1))
    parametro(e, P_AREA).Set(x["m2"] / PE / PE)
    parametro(e, P_AGUA).Set(x["agua"] / PE)
    p = parametro(e, P_CAPACIDADE)
    if p.Definition.GetDataType() == SpecTypeId.Flow:
        p.Set(UnitUtils.ConvertToInternalUnits(
            x["capacidade"], UnitTypeId.LitersPerMinute))
    else:
        p.Set(round(x["capacidade"], 1))


def dar_nome(area, nome):
    """Escreve TQP.nn no nome da área, para conferir com a tag do tubo."""
    p = area.get_Parameter(BuiltInParameter.ROOM_NAME)
    if p is not None and not p.IsReadOnly and p.AsString() != nome:
        p.Set(nome)
