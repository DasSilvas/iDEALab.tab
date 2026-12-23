# -*- coding: utf-8 -*-
""" Regras e contas dos esgotos, sem dependência do Revit.
Unidades: metros, mm nos diâmetros, l/min nos caudais, inclinação em m/m.
Base: Decreto Regulamentar n.º 23/95 e critérios do projetista.
"""

import math

# ============================================================
# CRITÉRIOS (alterar aqui)
# ============================================================

INCLINACAO = 0.02        # inclinação pretendida nos coletores e ramais
INCLINACAO_MIN = 0.01    # art. 214.º e 246.º
INCLINACAO_MAX = 0.04    # art. 214.º e 246.º
DIST_MAX_CAIXAS = 15.0   # art. 249.º
PASSO_ALTURA = 0.05      # alturas de caixa de 5 em 5 cm
H_D_MAX = 0.5            # meia secção, art. 214.º e 246.º

# Diâmetro mínimo do ramal individual (mm), anexo XIV.
# A ordem conta: os nomes mais específicos estão primeiro.
DN_RAMAL = [
    (("lava-lou", "lava lou", "lavalou", "lava-loi", "lava loi", "lavaloi"), 50),
    (("maquina", "máquina"), 50),
    (("tanque",), 50),
    (("espaldar",), 75),
    (("mictorio", "mictório", "urinol"), 50),
    (("sanita", "retrete"), 90),
    (("lavatorio", "lavatório"), 40),
    (("bide", "bidé"), 40),
    (("chuveiro", "duche"), 40),
    (("banheira",), 40),
]


def dn_min_ramal(nome):
    """DN mínimo do ramal pelo nome do aparelho; None se não reconhecer."""
    nome = nome.lower()
    for palavras, dn in DN_RAMAL:
        for palavra in palavras:
            if palavra in nome:
                return dn
    return None


# ============================================================
# TRAÇADO
# ============================================================

def distancia(a, b):
    """Distância em planta entre dois pontos (x, y)."""
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2)


def ligar_caixas(pontos, raiz):
    """
    Liga todas as caixas à última (raiz) com o menor comprimento total.
    pontos: {id: (x, y)}
    Devolve (pai, ordem): pai[id] é a caixa a jusante; a ordem vai da
    última caixa para montante.
    """
    pai = {raiz: None}
    ordem = [raiz]
    while len(ordem) < len(pontos):
        melhor = None
        for c in pontos:
            if c in pai:
                continue
            for j in ordem:
                d = distancia(pontos[c], pontos[j])
                if melhor is None or d < melhor[0]:
                    melhor = (d, c, j)
        pai[melhor[1]] = melhor[2]
        ordem.append(melhor[1])
    return pai, ordem


def cotas_caixas(pontos, tampas, pai, ordem, soleira_raiz,
                 inclinacao=INCLINACAO, passo=PASSO_ALTURA):
    """
    Cotas de soleira, da última caixa para montante.

    A altura é arredondada PARA BAIXO: a soleira sobe um pouco e a
    inclinação real nunca fica abaixo da pretendida.

    Devolve {id: dict(soleira, altura, comprimento, inclinacao)}
    """
    r = {}
    for c in ordem:
        if pai[c] is None:
            r[c] = {"soleira": soleira_raiz,
                    "altura": tampas[c] - soleira_raiz,
                    "comprimento": 0.0, "inclinacao": None}
            continue
        jus = r[pai[c]]
        comp = distancia(pontos[c], pontos[pai[c]])
        minima = jus["soleira"] + inclinacao * comp
        altura = math.floor((tampas[c] - minima) / passo + 1e-6) * passo
        soleira = tampas[c] - altura
        r[c] = {"soleira": soleira, "altura": altura, "comprimento": comp,
                "inclinacao": ((soleira - jus["soleira"]) / comp
                               if comp > 0 else None)}
    return r


def avisos_caixa(dados):
    """Problemas de uma caixa e do coletor que sai dela."""
    avisos = []
    if dados["altura"] <= 0:
        avisos.append("sem altura: o coletor fica acima da tampa")
    if dados["comprimento"] > DIST_MAX_CAIXAS + 1e-6:
        n = int(math.ceil(dados["comprimento"] / DIST_MAX_CAIXAS - 1e-6)) - 1
        avisos.append("mais de 15 m: falta(m) {} caixa(s)".format(n))
    i = dados["inclinacao"]
    if i is not None and i > INCLINACAO_MAX + 1e-6:
        avisos.append("inclinação acima de 4%")
    return avisos


# ============================================================
# DIÂMETROS
# ============================================================

def dn_a_jusante(dn, juncoes, trocos):
    """
    Garante que o DN não diminui no sentido do escoamento (art. 216.º)
    e que cada tubo de queda tem o mesmo DN em toda a altura (art. 231.º).

    dn: {tubo: DN}. Só aumenta, nunca reduz.
    juncoes: lista de (tubos a jusante, tubos a montante)
    trocos: lista de listas de tubos que têm de ter o mesmo DN
    """
    dn = dict(dn)
    mudou = True
    while mudou:
        mudou = False
        regras = [(list(j), list(j) + list(m)) for j, m in juncoes]
        regras += [(list(t), list(t)) for t in trocos]
        for alvo, todos in regras:
            if not alvo:
                continue
            maior = max([dn[p] for p in todos])
            for p in alvo:
                if dn[p] < maior:
                    dn[p] = maior
                    mudou = True
    return dn
