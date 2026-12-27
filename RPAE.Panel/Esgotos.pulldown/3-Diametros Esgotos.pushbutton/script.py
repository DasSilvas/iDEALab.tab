# -*- coding: utf-8 -*-

__title__ = "3-Diâmetros Esgotos"
__doc__ = "Altera os diâmetros dos tubos, acessórios e caixas conforme o cálculo e os mínimos"
__author__ = "Joao Ferreira, OE nº 86233"

# ============================================================
# Usa o Dcal do script 2. Depois deste, correr outra vez o 2.
#
# Mínimos: tubos de queda 110 e coletores 125 (rpae.d_pvc),
# ramais individuais pelo DN do conector do aparelho, verificados a meia secção.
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

CONFIRMAR = globals().get("CONFIRMAR", True)

doc = __revit__.ActiveUIDocument.Document

ITEM = {"TQ": "tq", "COL": "colector", "RNI": "rni"}
ORDEM = {"": 0, "RNI": 1, "TQ": 2, "COL": 3}


def dn_atual(tubo):

    return int(round(tubo.Diameter * 304.8))


def tem_tamanho(tubo, dn):

    return bool([
        s for s in tubo.PipeSegment.GetSizes()
        if abs(s.NominalDiameter * 304.8 - dn) < 0.5])


def acessorios():

    return [
        f for f in esg.obter(doc, BuiltInCategory.OST_PipeFitting)
        if [t for t in esg.tubos_ligados(f)
            if esg.sistema(t) == esg.SISTEMA]]


def propor(tubos, caixas, avisos):

    dn = {}
    trocos = {}

    for t in tubos:
        tipo = esg.tipo_tubo(t)
        if not tipo:
            dn[t.Id] = dn_atual(t)
            continue
        d_cal = t.LookupParameter("Dcal").AsDouble()
        if d_cal > 190:
            avisos.append("tubo {} precisa de {:.0f} mm: acima da tabela, "
                          "verificar".format(t.Id, d_cal))
        dn[t.Id] = regras.dn_comercial(d_cal, ITEM[tipo])
        if tipo in ("TQ", "RNI"):
            trocos.setdefault((tipo, esg.troco(t)), []).append(t.Id)

    # Ramais individuais: mínimo do anexo XIV e meia secção (art. 214.º).
    # Só aumenta, nunca reduz.
    for a in esg.obter_aparelhos(doc):
        nome = esg.nome_completo(a)
        # O DN do conector é o mínimo do aparelho; o anexo XIV é a reserva
        minimo = esg.dn_conector(a) or regras.dn_min_ramal(nome)
        # DN63 não tem acessórios
        minimo = 75 if minimo == 63 else minimo
        if minimo is None:
            avisos.append("aparelho não reconhecido, sem mínimo aplicado: "
                          "{} (id {})".format(nome, a.Id))
            continue
        ramal = esg.ramal_do_aparelho(a)
        if regras.RAMAL_MEIA_SECCAO and ramal:
            q = max([esg.caudal(t) for t in ramal])
            if q <= 0:
                q = regras.caudal_aparelho(nome)
            # A menor inclinação do ramal; não contam os troços verticais
            # nem os tocos de nível à saída do aparelho
            i = [esg.inclinacao(t) for t in ramal if not esg.vertical(t)
                 and not esg.e_queda(t)
                 and t.Location.Curve.Length * esg.PE > 0.30]
            i = min(i) if i else regras.INCLINACAO
            minimo = max(minimo, regras.dn_comercial(
                rpae.d_rni(q, inclinacao=i, rugosidade=100)))
        for t in ramal:
            dn[t.Id] = max(dn[t.Id], minimo)

    # O DN não diminui para jusante. Em cada acessório, a jusante está
    # o tubo com mais caudal; se for igual, coletor > TQ > RNI > ramal
    # e, por fim, o que está mais abaixo.
    juncoes = []

    for f in acessorios():
        ligados = [t for t in esg.tubos_ligados(f) if t.Id in dn]
        if len(ligados) < 2:
            continue
        chave = dict([
            (t.Id, (round(esg.caudal(t), 3), ORDEM[esg.tipo_tubo(t)],
                    -round(t.Location.Curve.Evaluate(0.5, True).Z, 4)))
            for t in ligados])
        maior = max(chave.values())
        if maior[0] <= 0:
            continue
        juncoes.append((
            [i for i in chave if chave[i] == maior],
            [i for i in chave if chave[i] != maior]))

    saida_caixa = []

    for c in caixas:
        saidas, entradas = esg.ligacoes_caixa(doc, c)
        saidas = [t.Id for t in saidas if t.Id in dn]
        if saidas:
            juncoes.append((
                saidas, [t.Id for t in entradas if t.Id in dn]))
            saida_caixa.append((c, saidas[0]))

    return (regras.dn_a_jusante(dn, juncoes, list(trocos.values())),
            saida_caixa)


def mudar_saida(p, novo, caixa, tubo):

    """
    Com outro diâmetro, a boca da caixa sobe para a soleira ficar na mesma
    cota. O tubo solta-se, acompanha a boca e volta a ligar-se.
    """

    par = [(k, r) for k in esg.conectores(caixa) for r in k.AllRefs
           if r.Owner.Id == tubo.Id]

    if not par:
        p.Set(novo)
        return

    ponta = par[0][1]
    onde = ponta.Origin
    par[0][0].DisconnectFrom(ponta)
    p.Set(novo)
    doc.Regenerate()
    boca = min(esg.conectores(caixa),
               key=lambda k: k.Origin.DistanceTo(onde))
    ElementTransformUtils.MoveElement(doc, tubo.Id, boca.Origin - onde)
    doc.Regenerate()
    ponta = min(esg.conectores(tubo),
                key=lambda k: k.Origin.DistanceTo(boca.Origin))
    ponta.ConnectTo(boca)


def pontas_soltas():

    n = 0
    for e in esg.tubos_esgoto(doc) + acessorios():
        n += len([c for c in esg.conectores(e) if not c.IsConnected])
    return n


def principal():

    tubos = esg.tubos_esgoto(doc)
    caixas = esg.obter_caixas(doc)

    esg.validar(tubos, caixas)

    por_calcular = [
        t for t in tubos if esg.tipo_tubo(t) and esg.caudal(t) > 0
        and t.LookupParameter("Dcal").AsDouble() <= 0]

    if por_calcular:
        raise Exception("{} tubos sem Dcal. Correr primeiro o "
                        "script 2.".format(len(por_calcular)))

    avisos = []
    dn, saida_caixa = propor(tubos, caixas, avisos)

    a_mudar = [t for t in tubos if dn[t.Id] != dn_atual(t)]

    sem_tamanho = [t for t in a_mudar if not tem_tamanho(t, dn[t.Id])]

    if sem_tamanho:
        raise Exception(
            "O tipo de tubo não tem estes diâmetros: {}. Acrescentar o "
            "tamanho ao segmento no Revit.".format(", ".join(sorted(set(
                ["DN{} ({})".format(dn[t.Id], t.Name)
                 for t in sem_tamanho])))))

    raios = []

    for f in acessorios():
        raio = f.LookupParameter("Nominal Radius")
        ligados = [t for t in esg.tubos_ligados(f) if t.Id in dn]
        if raio is None or raio.IsReadOnly or not ligados:
            continue
        novo = max([dn[t.Id] for t in ligados]) / 304.8 / 2.0
        if abs(novo - raio.AsDouble()) > 0.00001:
            raios.append((raio, novo))

    diametros_caixa = []

    for c, saida in saida_caixa:
        p = c.LookupParameter("Diâmetro")
        novo = dn[saida] / 304.8
        if not p.IsReadOnly and abs(p.AsDouble() - novo) > 0.00001:
            diametros_caixa.append((p, novo, c, doc.GetElement(saida)))

    print("DIÂMETROS PROPOSTOS")

    resumo = {}

    for t in a_mudar:
        chave = (esg.tipo_tubo(t) or "Ramal", esg.troco(t) or "-",
                 dn_atual(t), dn[t.Id])
        resumo[chave] = resumo.get(chave, 0) + 1

    for chave in sorted(resumo):
        print("{} | {} | DN{} -> DN{} | {} tubo(s)".format(
            *(chave + (resumo[chave],))))

    for a in avisos:
        print("AVISO: " + a)

    mensagem = "{} tubos, {} acessórios e {} caixas a mudar.".format(
        len(a_mudar), len(raios), len(diametros_caixa))

    print("")
    print(mensagem)

    if not (a_mudar or raios or diametros_caixa):
        print("Os diâmetros já estão certos.")
        return

    if CONFIRMAR:
        from pyrevit import forms
        if not forms.alert(
                mensagem + "\n\nA lista está na janela de resultados. "
                "Alterar o modelo?", title=__title__, yes=True, no=True):
            print("Cancelado: o modelo não foi alterado.")
            return

    def mudar_tubos():
        for t in a_mudar:
            t.LookupParameter("Diameter").Set(dn[t.Id] / 304.8)

    def mudar_outros():
        for p, novo in raios:
            p.Set(novo)
        for p, novo, c, tubo in diametros_caixa:
            mudar_saida(p, novo, c, tubo)

    soltas = pontas_soltas()

    tg = TransactionGroup(doc, "Diâmetros Esgotos")
    tg.Start()

    try:
        esg.executar(doc, "Diâmetros dos tubos", mudar_tubos)
        esg.executar(doc, "Acessórios e caixas", mudar_outros)

        if pontas_soltas() > soltas:
            raise Exception("Perderam-se ligações entre tubos.")

        errados = [t for t in tubos if dn_atual(t) != dn[t.Id]]

        if errados:
            raise Exception("{} tubos não ficaram com o diâmetro "
                            "proposto.".format(len(errados)))

        tg.Assimilate()
    except:
        tg.RollBack()
        print("ERRO, o modelo não foi alterado.")
        raise

    print("Diâmetros alterados. Correr outra vez o script 2 para atualizar "
          "velocidades e h/D.")


principal()
