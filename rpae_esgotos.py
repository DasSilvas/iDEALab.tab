# -*- coding: utf-8 -*-
""" Regras e contas dos esgotos, sem dependência do Revit.
Unidades: metros, mm nos diâmetros, l/min nos caudais, inclinação em m/m.
Base: Decreto Regulamentar n.º 23/95, critérios do projetista e
[VP] Vítor Pedroso, Manual dos Sistemas Prediais de Distribuição e
Drenagem de Águas (as páginas indicadas são as do livro).
"""

import itertools
import math

import rpae

# ============================================================
# CRITÉRIOS (alterar aqui)
# ============================================================

INCLINACAO = 0.02        # inclinação pretendida nos coletores e ramais
INCLINACAO_MIN = 0.01    # art. 214.º e 246.º
INCLINACAO_MAX = 0.04    # art. 214.º e 246.º
DIST_MAX_CAIXAS = 15.0   # art. 249.º
PASSO_ALTURA = 0.05      # alturas de caixa de 5 em 5 cm
H_D_MAX = 0.5            # meia secção, art. 214.º e 246.º

# Autolimpeza dos coletores [VP p. 273]
TENSAO_MIN = 2.45        # Pa
VELOCIDADE_MIN = 0.6     # m/s; com muitas gorduras, 1.2

# Taxa de ocupação máxima só com ventilação primária [VP p. 279, quadro
# CLIII]: (DN até, taxa). Com ventilação secundária seria 1/3.
TAXAS = [(50, 1 / 3.0), (75, 1 / 4.0), (100, 1 / 5.0), (125, 1 / 6.0),
         (9999, 1 / 7.0)]

# Diâmetros interiores do PVC Série B, EN 1329: parede de 3,0 mm até DN90 e
# de 3,2 mm de DN110 a DN160
D_INTERIOR = {40: 34.0, 50: 44.0, 75: 69.0, 90: 84.0, 110: 103.6, 125: 118.6,
              140: 133.6, 160: 153.6, 200: 192.2, 250: 240.2}

# Forquilhas a 45° da Plimat, em mm: (principal, ramal): do centro à ponta
# a jusante, à ponta a montante e à ponta do ramal
FORQUILHAS = {
    (40, 40): (54, 59, 59), (50, 50): (58, 73, 73), (75, 50): (52, 82, 90),
    (75, 75): (63, 108, 108), (90, 50): (58, 73, 92),
    (90, 90): (77, 130, 130), (110, 40): (60, 77, 102),
    (110, 50): (60, 77, 107), (110, 75): (60, 134, 133),
    (110, 90): (60, 134, 127), (110, 110): (70, 161, 161),
    (125, 75): (94, 151, 134), (125, 90): (94, 151, 138),
    (125, 110): (94, 151, 152), (125, 125): (94, 151, 151)}

# Curvas da Plimat, em mm: do centro à ponta do lado maior
CURVA_45 = {40: 52, 50: 55, 75: 70, 90: 80, 110: 87, 125: 98}
# O lado curto da curva de 90°, virada ao contrário
CURVA_90_CURTA = {40: 35, 50: 35, 75: 50, 90: 60, 110: 70}
CURVA_90 = {40: 66, 50: 80, 75: 101, 90: 106, 110: 121, 125: 136}


def dn_comercial(d, item="rni"):
    """DN que serve para o diâmetro interior d. Sem DN63: não há acessórios."""
    dn = rpae.d_pvc(d, item)
    return 75 if dn == 63 else dn


def dn_forquilha(principal, ramal):
    """O menor DN do ramal, igual ou acima, que tem forquilha a 45°."""
    ha = [r for p, r in FORQUILHAS if p == principal and r >= ramal]
    return min(ha) if ha else ramal


def entrada_45(principal, ramal):
    """
    Metros que um ramal desce, e avança, para entrar a 45° num tubo de
    queda: a perna da forquilha mais a curva.
    """
    perna = FORQUILHAS.get((principal, ramal), (0, 0, 220))[2]
    return (perna + CURVA_45.get(ramal, 110) + 10) / 1000.0 * 0.7071


# Distância máxima do tubo de queda à face da caixa, em diâmetros
# (art. 236.º) [VP p. 229-231]
DIST_TQ_CAIXA = 10

# Abertura dos tubos de queda para o exterior (art. 233.º, n.º 5)
SAIDA_COBERTURA = 0.60   # acima da cobertura, ao criar
SAIDA_COBERTURA_MIN = 0.50   # o mínimo do regulamento, ao verificar
SAIDA_TERRACO = 2.00     # acima do pavimento, se for terraço
SAIDA_VERGA = 1.00       # acima das vergas de portas e janelas próximas
SAIDA_DIST_VAO = 4.0     # próximas são a menos disto

# Ramais individuais a meia secção (art. 214.º). Só pôr False se o sifão
# respeitar a distância à secção ventilada do anexo XVI.
RAMAL_MEIA_SECCAO = True

# Agrupamento dos aparelhos
DIST_GRUPO = 2.0         # sem Room: distância máxima entre vizinhos
DIST_ISOLADO = 2.5       # aparelho sozinho junta-se a um grupo próximo

# Anexo XIV: (nomes, DN mínimo do ramal em mm, caudal em l/min).
# A ordem conta: os nomes mais específicos estão primeiro.
APARELHOS = [
    (("maquina", "máquina"), 50, 60),
    (("lava-lou", "lava lou", "lavalou", "lava-loi", "lava loi", "lavaloi"),
     50, 30),
    (("tanque",), 50, 60),
    (("espaldar",), 75, 90),
    (("mictorio", "mictório", "urinol"), 50, 60),
    (("sanita", "retrete"), 90, 90),
    (("lavatorio", "lavatório"), 40, 30),
    (("bide", "bidé"), 40, 30),
    (("chuveiro", "duche"), 40, 30),
    (("banheira",), 40, 60),
]


def _anexo_xiv(nome):
    nome = nome.lower()
    for palavras, dn, q in APARELHOS:
        for palavra in palavras:
            if palavra in nome:
                return dn, q
    return None, None


def dn_min_ramal(nome):
    """DN mínimo do ramal pelo nome do aparelho; None se não reconhecer."""
    return _anexo_xiv(nome)[0]


def caudal_aparelho(nome):
    """Caudal de descarga (l/min); None se não reconhecer."""
    return _anexo_xiv(nome)[1]


def e_sanita(nome):
    nome = nome.lower()
    return "sanita" in nome or "retrete" in nome


# ============================================================
# TRAÇADO
# ============================================================

def distancia(a, b):
    """Distância em planta entre dois pontos (x, y)."""
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2)


def entra_bem(caixa, montante, saida):
    """
    Um tubo só pode chegar à caixa pela metade de trás: o ângulo entre a
    entrada e a saída nunca é inferior a 90°.

    montante: ponto de onde vem o tubo
    saida: vetor (x, y) da saída da caixa, ou None se não se souber
    """
    if saida is None:
        return True
    dx, dy = montante[0] - caixa[0], montante[1] - caixa[1]
    n = math.sqrt(dx * dx + dy * dy) * math.sqrt(
        saida[0] ** 2 + saida[1] ** 2)
    return n < 1e-9 or (dx * saida[0] + dy * saida[1]) / n <= 0.005


def saidas_caixas(pontos, pai, saida_raiz=None):
    """{id: vetor da saída}; o da última caixa pode ser None."""
    r = {}
    for c in pai:
        if pai[c] is None:
            r[c] = saida_raiz
        else:
            j = pontos[pai[c]]
            r[c] = (j[0] - pontos[c][0], j[1] - pontos[c][1])
    return r


def ligar_caixas(pontos, raiz, saida_raiz=None):
    """
    Liga todas as caixas à última (raiz) com o menor comprimento total,
    sem ângulos inferiores a 90° entre a entrada e a saída.
    pontos: {id: (x, y)}
    Devolve (pai, ordem): pai[id] é a caixa a jusante; a ordem vai da
    última caixa para montante.
    """
    pai = {raiz: None}
    ordem = [raiz]
    while len(ordem) < len(pontos):
        saidas = saidas_caixas(pontos, pai, saida_raiz)
        melhor = None
        for c in pontos:
            if c in pai:
                continue
            for j in ordem:
                mau = not entra_bem(pontos[j], pontos[c], saidas[j])
                v = (mau, distancia(pontos[c], pontos[j]))
                if melhor is None or v < melhor[0]:
                    melhor = (v, c, j)
        pai[melhor[1]] = melhor[2]
        ordem.append(melhor[1])
    return pai, ordem


def numerar_caixas(pontos, pai, raiz):
    """
    Ordem de numeração, de montante para jusante: uma caixa tem sempre um
    número maior do que todas as que descarregam nela, e a última caixa
    tem o maior. Quando há vários ramos, começa pelo que tem a caixa mais
    a norte (Y do modelo) e numera-o até ao fim antes de passar ao outro.
    """
    filhos = dict([(c, []) for c in pai])
    for c in pai:
        if pai[c] is not None:
            filhos[pai[c]].append(c)

    def ramo(c):
        """(Y mais a norte, caixas do ramo por ordem)"""
        ramos = sorted([ramo(f) for f in filhos[c]],
                       key=lambda r: -r[0])
        lista = []
        for y, caixas in ramos:
            lista += caixas
        return max([pontos[c][1]] + [r[0] for r in ramos]), lista + [c]

    return ramo(raiz)[1]


def cotas_caixas(pontos, tampas, pai, ordem, soleira_raiz,
                 inclinacao=INCLINACAO, passo=PASSO_ALTURA, folga=0.0):
    """
    Cotas de soleira, da última caixa para montante.

    A altura é arredondada PARA BAIXO: a soleira sobe um pouco e a
    inclinação real nunca fica abaixo da pretendida. Só se passar de 4%
    é que se aceita uma altura maior, sem descer de 1%.
    folga: o que o tubo tem a menos do que a distância entre centros.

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
        tubo = max(comp - folga, 0.1)
        minima = jus["soleira"] + inclinacao * tubo
        altura = math.floor((tampas[c] - minima) / passo + 1e-6) * passo
        soleira = tampas[c] - altura
        if (soleira - jus["soleira"] > INCLINACAO_MAX * tubo + 1e-6
                and soleira - passo - jus["soleira"]
                >= INCLINACAO_MIN * tubo - 1e-6):
            altura += passo
            soleira -= passo
        r[c] = {"soleira": soleira, "altura": altura, "comprimento": comp,
                "inclinacao": ((soleira - jus["soleira"]) / tubo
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
# AGRUPAR APARELHOS
# ============================================================

def agrupar(aparelhos):
    """
    aparelhos: {id: dict(ponto, sala, sanita, destino)}
    sala é o compartimento, ou None se o modelo não o souber.

    Devolve grupos com um só destino, só de sanitas ou só de águas de
    sabão: [dict(ids, sanitas, destino)]
    """
    # 1. Compartimentos; sem Room, junta vizinhos próximos
    salas = {}
    soltos = []
    for i in sorted(aparelhos):
        if aparelhos[i]["sala"] is None:
            soltos.append(i)
        else:
            salas.setdefault(aparelhos[i]["sala"], []).append(i)
    conjuntos = [salas[k] for k in sorted(salas)]
    while soltos:
        grupo = [soltos.pop(0)]
        for g in grupo:             # a lista cresce durante o ciclo
            perto = [o for o in soltos if distancia(
                aparelhos[o]["ponto"], aparelhos[g]["ponto"]) <= DIST_GRUPO]
            for o in perto:
                soltos.remove(o)
                grupo.append(o)
        conjuntos.append(grupo)

    # 2. Separar sanitas de águas de sabão. Vai tudo para o destino mais
    #    frequente, exceto quem está longe dos outros e tem outro mais perto
    grupos = []
    for conjunto in conjuntos:
        for sanitas in (False, True):
            ids = [i for i in conjunto if aparelhos[i]["sanita"] == sanitas]
            if not ids:
                continue
            destinos = [aparelhos[i]["destino"] for i in ids]
            destino = max(sorted(set(destinos)), key=destinos.count)
            perto = [i for i in ids if aparelhos[i]["destino"] == destino]
            por_destino = {destino: perto}
            for i in ids:
                if i in perto:
                    continue
                d = min([distancia(aparelhos[i]["ponto"],
                                   aparelhos[j]["ponto"]) for j in perto])
                alvo = (destino if d <= DIST_ISOLADO
                        else aparelhos[i]["destino"])
                por_destino.setdefault(alvo, [])
                por_destino[alvo] = por_destino[alvo] + [i]
            for alvo in sorted(por_destino):
                grupos.append({"ids": por_destino[alvo], "sanitas": sanitas,
                               "destino": alvo})
    return grupos


# ============================================================
# TRAÇADO DOS RAMAIS (em planta, com ligações a 45°)
# ============================================================

FOLGA = 0.12             # distância mínima entre eixos de ramais
# Junto ao destino é normal os ramais aproximarem-se
PERTO_TQ = 0.35          # tubo de queda
PERTO_CAIXA = 0.42       # caixa de 60x60: daqui para dentro já é a caixa


def comprimento(linha):
    return sum([distancia(linha[n], linha[n + 1])
                for n in range(len(linha) - 1)])


def _dist_ponto_seg(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    n = dx * dx + dy * dy
    t = 0.0
    if n > 0:
        t = max(0.0, min(1.0, (
            (p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / n))
    return distancia(p, (a[0] + t * dx, a[1] + t * dy))


def _dist_segs(a, b, c, d):
    # Longe um do outro: não interessa a distância exata
    if (min(a[0], b[0]) - max(c[0], d[0]) > 0.3
            or min(c[0], d[0]) - max(a[0], b[0]) > 0.3
            or min(a[1], b[1]) - max(c[1], d[1]) > 0.3
            or min(c[1], d[1]) - max(a[1], b[1]) > 0.3):
        return 9.0

    def lado(p, q, r):
        return ((q[0] - p[0]) * (r[1] - p[1])
                - (q[1] - p[1]) * (r[0] - p[0]))
    if (lado(a, b, c) * lado(a, b, d) < 0
            and lado(c, d, a) * lado(c, d, b) < 0):
        return 0.0
    return min(_dist_ponto_seg(a, c, d), _dist_ponto_seg(b, c, d),
               _dist_ponto_seg(c, a, b), _dist_ponto_seg(d, a, b))


def _segmentos(linha):
    return [(linha[n], linha[n + 1]) for n in range(len(linha) - 1)
            if distancia(linha[n], linha[n + 1]) > 1e-6]


def _fora_do_circulo(linha, centro, raio):
    """A linha sem o pedaço final que está junto ao centro."""
    linha = list(linha)
    while len(linha) > 1 and distancia(linha[-1], centro) < raio:
        a, b = linha[-2], linha[-1]
        if distancia(a, centro) <= raio:
            linha.pop()
            continue
        dentro, fora = 1.0, 0.0
        for _ in range(25):
            t = (dentro + fora) / 2
            p = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
            if distancia(p, centro) < raio:
                dentro = t
            else:
                fora = t
        linha[-1] = (a[0] + (b[0] - a[0]) * fora,
                     a[1] + (b[1] - a[1]) * fora)
        break
    return linha


def conflitos(linha, outras, centro, raio):
    """
    Troços da linha que cruzam ou encostam às outras, sem contar o que
    se passa junto ao centro (o destino ou a entrada no ramal).
    """
    n = 0
    meus = _segmentos(_fora_do_circulo(linha, centro, raio))
    for outra in outras:
        for c, d in _segmentos(_fora_do_circulo(outra, centro, raio)):
            n += len([1 for a, b in meus if _dist_segs(a, b, c, d) < FOLGA])
    return n


# Espaço para as peças (tê, redução e curva), em metros
TROCO_45 = 0.16          # último troço a 45° antes do entroncamento
# Paredes exteriores [(a, b, espessura)], onde os ramais podem entrar para
# chegar ao tubo de queda, mas não correr ao comprido. Preenchido por quem usa
PAREDES = []

# Função que diz se um ponto está dentro da casa, neste piso (ou None)
DENTRO = [None]

# Peso de cruzar outro ramal em planta. Nos pisos de cima passam a alturas
# diferentes e o cruzamento é aceitável: usar 1
CRUZAR = [50]


_visto = {}


def usar_piso(paredes, dentro):
    """Prepara o traçado de um piso de cima."""
    PAREDES[:] = paredes
    DENTRO[0] = dentro
    CRUZAR[0] = 1
    _visto.clear()


def _dentro(p):
    # Numa malha de 5 cm, para não repetir contas
    k = (int(round(p[0] * 20)), int(round(p[1] * 20)))
    if k not in _visto:
        _visto[k] = DENTRO[0]((k[0] / 20.0, k[1] / 20.0))
    return _visto[k]


def fora_da_casa(linha):
    """Metros da linha fora da casa."""
    if DENTRO[0] is None:
        return 0.0
    r = 0.0
    for a, b in _segmentos(linha):
        n = int(distancia(a, b) / 0.25) + 1
        mau = len([1 for i in range(n + 1) if not _dentro(
            (a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n))])
        r += distancia(a, b) * mau / (n + 1)
    return r


def na_parede(linha):
    """Metros da linha que correm ao comprido dentro de uma parede."""
    r = 0.0
    for a, b in _segmentos(linha):
        for c, d, esp in PAREDES:
            if (_dist_ponto_seg(a, c, d) < esp / 2 + 0.05
                    and _dist_ponto_seg(b, c, d) < esp / 2 + 0.05
                    and distancia(a, b) > 0.35):
                r += distancia(a, b)
                break
    return r


ENTRE_PECAS = 0.24       # entre entroncamentos seguidos, ou até uma curva
ATE_TQ = 0.36            # do último entroncamento ao tubo de queda
RETO_MIN = [0.12]        # troço reto entre duas curvas; sanitas, 0,17
CUSTO_CURVA = 0.5        # cada curva pesa como meio metro de tubo
CUSTO_RECUO = 3.0        # andar para trás em relação ao tubo de queda


def _entradas(s, h, c, minimo=TROCO_45, alvos=()):
    """
    Caminhos possíveis do aparelho (s, h) até ao ramal h = c, sempre a
    entrar a 45° no sentido do escoamento.

    k é o desvio inicial a 45°: para o lado do destino, ou para o lado
    contrário se for negativo, para contornar outro ramal.
    """
    dh = abs(h - c)
    livre = s - abs(c)
    if dh < 0.02:
        return [[(s, h), (s, c)]] if livre >= -1e-9 else []
    sinal = 1.0 if h > c else -1.0
    caminhos = []
    # alvos: posições livres no ramal, onde interessa entrar
    desvios = [0.0, 0.25, 0.5, 0.8, 1.2, -0.25, -0.5, -0.8]
    desvios += [s - minimo - x for x in alvos if abs(s - minimo - x) > 0.2]
    for k in desvios:
        for dm in (minimo, 0.5, dh - abs(k), livre - k):
            if (dm < minimo - 1e-9 or abs(k) + dm > dh + 1e-9
                    or k + dm > livre + 1e-9):
                continue
            if minimo == TROCO_45 and 0.01 < dh - abs(k) - dm < RETO_MIN[0]:
                continue
            if k < 0 and dh - abs(k) - dm < 0.1:
                continue        # sem troço reto a meio, a curva seria de 90°
            caminhos.append([(s, h), (s - k, h - sinal * abs(k)),
                             (s - k, c + sinal * dm), (s - k - dm, c)])
    # Paralelo ao ramal e só depois a 45°: afasta entradas do mesmo sítio
    if minimo == TROCO_45 and dh >= minimo:
        for p in (0.5, 1.0):
            if p + dh <= livre + 1e-9:
                caminhos.append([(s, h), (s - p, h), (s - p - dh, c)])
    if not caminhos and c == 0 and livre >= 0:
        # Em frente ao destino: entra nele diretamente
        caminhos.append([(s, h), (0.0, 0.0)])
    return caminhos


def _tronco(pts, c, obstaculos, para_xy, perto, saida=None,
            minimo=TROCO_45):
    """
    Um ramal ao longo de um eixo. pts: {id: (s, h)}, com s a distância ao
    destino ao longo do eixo e h o afastamento. O ramal corre em h = c e
    entra no destino com um troço final a 45°. None se não for possível.
    perto: raio junto ao destino onde não contam cruzamentos
    saida: vetor da saída da caixa de destino (ver entra_bem)
    """
    fim = abs(c)
    destino = para_xy((0.0, 0.0))
    individuais = {}
    entrada = {}
    custo = 0.0
    n_conflitos = 0
    n_angulos = 0

    def angulo_mau(linha):
        """1 se a linha chegar à caixa pelo lado da saída."""
        troco = _segmentos(linha)
        if not troco or distancia(troco[-1][1], destino) > 1e-6:
            return 0
        return 0 if entra_bem(destino, troco[-1][0], saida) else 1

    def aperto(s):
        """Quantas peças ficam perto de mais desta entrada."""
        if minimo != TROCO_45 or saida is not None:
            return 0
        n = len([1 for x in entrada.values() if abs(x - s) < ENTRE_PECAS])
        if c == 0:
            return n + (s < ATE_TQ and len(pts) > 1)
        return n + (s - fim < ENTRE_PECAS and len(pts) > 1)

    def feitio(o):
        """Peso das curvas e dos recuos de um caminho (s, h)."""
        t = _segmentos(o)
        recuo = max([0.0] + [b[0] - a[0] for a, b in t])
        return (CUSTO_CURVA * max(len(t) - 1, 0)
                + (CUSTO_RECUO + 2.0 * recuo if recuo > 0.02 else 0.0))

    def escolher(i):
        s, h = pts[i]
        melhor = None
        folga = ENTRE_PECAS + 0.01
        alvos = [x + d for x in entrada.values() for d in (folga, -folga)]
        alvos.append(ATE_TQ + 0.01 if c == 0 else fim + folga)
        if minimo != TROCO_45 or saida is not None:
            alvos = []
        for o in _entradas(s, h, c, minimo, alvos):
            xy = [para_xy(q) for q in o]
            n = (conflitos(xy, individuais.values(), xy[-1], 0.15)
                 + CRUZAR[0] * conflitos(xy, obstaculos, destino, perto))
            mau = angulo_mau(xy)
            v = (comprimento(o) + 2.0 * n + 200.0 * mau
                 + 10.0 * na_parede(xy) + 30.0 * fora_da_casa(xy)
                 + 20.0 * aperto(o[-1][0]) + feitio(o))
            if melhor is None or v < melhor[0] - 1e-9:
                melhor = (v, xy, o[-1][0], n, mau)
        return melhor

    # Quem escolhe primeiro: o mais perto do destino ou o mais perto do
    # ramal. Fica a ordem que der melhor resultado
    melhores = None
    for por_ordem in (
            sorted(pts, key=lambda k: (pts[k][0], abs(pts[k][1] - c))),
            sorted(pts, key=lambda k: (abs(pts[k][1] - c), pts[k][0]))):
        individuais.clear()
        entrada.clear()
        escolha = {}
        # A primeira volta escolhe por ordem; as outras reveem cada
        # aparelho em função do que os outros escolheram
        for volta in range(3):
            mudou = False
            for i in por_ordem:
                individuais.pop(i, None)
                entrada.pop(i, None)
                novo = escolher(i)
                if novo is None:
                    return None
                mudou = (mudou or i not in escolha
                         or novo[1] != escolha[i][1])
                escolha[i] = novo
                individuais[i] = novo[1]
                entrada[i] = novo[2]
            if not mudou:
                break
        total = sum([e[0] for e in escolha.values()])
        if melhores is None or total < melhores[0] - 1e-9:
            melhores = (total, escolha)

    escolha = melhores[1]
    individuais.clear()
    entrada.clear()
    for i in escolha:
        individuais[i] = escolha[i][1]
        entrada[i] = escolha[i][2]

    for i in escolha:
        custo += escolha[i][0]
        n_conflitos += escolha[i][3]
        n_angulos += escolha[i][4]

    ordem = sorted(entrada, key=lambda k: -entrada[k])

    # Quem entra diretamente no destino não está a usar o ramal comum
    if len(ordem) > 1:
        custo += 3.0 * len([i for i in ordem
                            if entrada[i] - fim + fim * math.sqrt(2) < 0.10])

    trocos = []
    for n, i in enumerate(ordem):
        if n + 1 < len(ordem):
            pontos = [(entrada[i], c), (entrada[ordem[n + 1]], c)]
        else:
            pontos = [(entrada[i], c), (fim, c), (0.0, 0.0)]
        limpos = [pontos[0]]
        for q in pontos[1:]:
            if distancia(q, limpos[-1]) > 1e-6:
                limpos.append(q)
        if len(limpos) > 1:
            linha = [para_xy(q) for q in limpos]
            alheios = CRUZAR[0] * conflitos(linha, obstaculos, destino,
                                            perto)
            mau = angulo_mau(linha)
            custo += (comprimento(linha) + 2.0 * alheios + 200.0 * mau
                      + 10.0 * na_parede(linha) + 30.0 * fora_da_casa(linha))
            n_angulos += mau
            n_conflitos += alheios
            trocos.append({"linha": linha, "ids": ordem[:n + 1]})

    return {"custo": custo, "conflitos": n_conflitos, "angulos": n_angulos,
            "trocos": trocos, "individuais": individuais}


def tracar_ramal(pontos, destino, angulo=0.0, obstaculos=(), saida=None,
                 perto=PERTO_TQ):
    """
    Traça o ramal de um grupo até ao destino (tubo de queda ou caixa).
    Experimenta os dois eixos do compartimento e vários afastamentos, e
    fica com o mais curto que não cruze os ramais já traçados.

    angulo: orientação do compartimento, em radianos
    saida: vetor da saída da caixa de destino (ver entra_bem)
    Devolve dict(individuais, trocos, conflitos, angulos). Um troço com
    um só aparelho ainda é ramal individual; com dois ou mais, é RNI.
    """
    cs, sn = math.cos(angulo), math.sin(angulo)
    melhor = None
    for eixo in (0, 1):
        locais = {}
        for i in pontos:
            dx, dy = pontos[i][0] - destino[0], pontos[i][1] - destino[1]
            u, v = dx * cs + dy * sn, -dx * sn + dy * cs
            locais[i] = (u, v) if eixo == 0 else (v, u)
        total = {"custo": 0.0, "conflitos": 0, "angulos": 0,
                 "trocos": [], "individuais": {}}
        feitos = list(obstaculos)
        for lado in (1.0, -1.0):
            meus = dict([(i, (abs(locais[i][0]), locais[i][1]))
                         for i in locais if (locais[i][0] >= 0) == (lado > 0)])
            if not meus:
                continue

            def para_xy(q, eixo=eixo, lado=lado):
                u, v = (q[0] * lado, q[1]) if eixo == 0 else (
                    q[1], q[0] * lado)
                return (destino[0] + u * cs - v * sn,
                        destino[1] + u * sn + v * cs)

            afastamentos = set([0.0, 0.3, -0.3, 0.5, -0.5])
            for i in meus:
                for d in (-0.4, -0.2, 0.0, 0.2, 0.4):
                    afastamentos.add(round(meus[i][1] + d, 1))
            afastamentos = sorted([x for x in afastamentos if x == 0
                                   or abs(x) >= TROCO_45],
                                  key=lambda x: (abs(x), x))
            for minimo in (TROCO_45, 0.1):
                opcoes = [_tronco(meus, c, feitos, para_xy, perto, saida,
                                  minimo) for c in afastamentos]
                if [o for o in opcoes if o]:
                    break
            t = min([o for o in opcoes if o], key=lambda o: o["custo"])
            # Um só ramal por compartimento, sempre que possível
            total["custo"] += t["custo"] + (3.0 if total["trocos"] else 0.0)
            total["conflitos"] += t["conflitos"]
            total["angulos"] += t["angulos"]
            total["trocos"] += t["trocos"]
            total["individuais"].update(t["individuais"])
            feitos += [x["linha"] for x in t["trocos"]]
            feitos += list(t["individuais"].values())
        if melhor is None or total["custo"] < melhor["custo"]:
            melhor = total
    return melhor


def tracar_grupos(grupos, aparelhos, destinos, obstaculos=(), saidas=None):
    """
    Traça todos os grupos de um piso. Nos que chegam ao mesmo destino,
    experimenta a ordem em que se desviam uns dos outros e fica com a
    que dá menos cruzamentos e menos tubo.

    aparelhos: {id: dict(ponto, angulo, ...)}; destinos: {id: (x, y)}
    obstaculos: linhas já ocupadas, por exemplo os coletores
    saidas: {id: vetor da saída}, só para caixas
    Devolve [(grupo, ramal)].
    """
    por_destino = {}
    for g in grupos:
        por_destino.setdefault(g["destino"], []).append(g)

    resultado = []
    feitos = list(obstaculos)

    for destino in sorted(por_destino):
        meus = sorted(por_destino[destino],
                      key=lambda g: (g["sanitas"], -len(g["ids"])))
        if len(meus) <= 4:
            ordens = list(itertools.permutations(meus))
        else:
            ordens = [meus, sorted(meus, key=lambda g: not g["sanitas"])]
        melhor = None
        for ordem in ordens:
            linhas = list(feitos)
            ramais = []
            custo = 0.0
            for g in ordem:
                RETO_MIN[0] = 0.17 if g["sanitas"] else 0.12
                r = tracar_ramal(
                    dict([(i, aparelhos[i]["ponto"]) for i in g["ids"]]),
                    destinos[destino], aparelhos[g["ids"][0]]["angulo"],
                    linhas, (saidas or {}).get(destino),
                    PERTO_TQ if saidas is None else PERTO_CAIXA)
                linhas += [t["linha"] for t in r["trocos"]]
                linhas += list(r["individuais"].values())
                ramais.append((g, r))
                custo += r["custo"]
            if melhor is None or custo < melhor[0] - 1e-9:
                melhor = (custo, ramais, linhas)
        resultado += melhor[1]
        feitos = melhor[2]
    return resultado


def tracar_piso(aparelhos, destinos, obstaculos=(), saidas=None):
    """
    Agrupa e traça todos os aparelhos de um piso.

    Um aparelho de sabão sozinho no compartimento junta-se ao grupo de
    sabão mais próximo com o mesmo destino, se isso não criar cruzamentos.
    """
    def tracar(grupos):
        r = tracar_grupos(grupos, aparelhos, destinos, obstaculos, saidas)
        return r, sum([x["conflitos"] + x["angulos"] for g, x in r])

    grupos = agrupar(aparelhos)
    resultado, n = tracar(grupos)

    for g in [g for g in grupos if len(g["ids"]) == 1 and not g["sanitas"]]:
        if g not in grupos:
            continue
        ponto = aparelhos[g["ids"][0]]["ponto"]
        perto = []
        for o in grupos:
            if o is g or o["sanitas"] or o["destino"] != g["destino"]:
                continue
            d = min([distancia(ponto, aparelhos[i]["ponto"])
                     for i in o["ids"]])
            if d <= DIST_ISOLADO:
                perto.append((d, grupos.index(o)))
        if not perto:
            continue
        o = grupos[min(perto)[1]]
        novo = [x for x in grupos if x is not g and x is not o]
        novo.append({"ids": o["ids"] + g["ids"], "sanitas": False,
                     "destino": o["destino"]})
        r2, n2 = tracar(novo)
        if n2 <= n:
            grupos, resultado, n = novo, r2, n2

    return resultado


# ============================================================
# DIÂMETROS
# ============================================================

def caudal_calculo(acumulado, n=None, n_sim=0, q_sim=0.0):
    """
    Caudal de cálculo, em l/min [VP p. 272].

    - até 2 aparelhos: igual ao acumulado, sem simultaneidade
    - aparelhos de uso simultâneo (balneários, internatos, quartéis):
      contam por inteiro
    - os restantes: curva do regulamento

    n: número de aparelhos a montante (None se não se souber)
    n_sim, q_sim: quantos são de uso simultâneo, e o caudal deles
    """
    q_sim = min(q_sim, acumulado)
    outros = acumulado - q_sim
    if n is None or n - n_sim > 2:
        outros = rpae.q_cal(outros) if outros > 0 else 0.0
    return float(min(acumulado, q_sim + outros))


def taxa_maxima(dn):
    """Taxa de ocupação máxima só com ventilação primária."""
    for limite, taxa in TAXAS:
        if dn <= limite:
            return taxa


def taxa_ocupacao(q, d_interior):
    """Parte da secção do tubo de queda ocupada pela água [VP p. 280]."""
    return (q / (0.019 * d_interior ** (8 / 3.0))) ** 0.6


def d_cal_tq(q):
    """
    Diâmetro interior necessário no tubo de queda, com a taxa máxima do
    tamanho que resulta: 1/6 até DN125, 1/7 acima.
    """
    d = rpae.d_tq(q, taxa_maxima(125))
    if rpae.d_pvc(d, "tq") > 125:
        d = rpae.d_tq(q, taxa_maxima(160))
    return d


def aviso_ocupacao(q, dn, d_interior):
    """Texto do aviso se a ventilação primária não chegar; None se chegar."""
    taxa, maxima = taxa_ocupacao(q, d_interior), taxa_maxima(dn)
    if taxa <= maxima + 0.001:
        return None
    maior = max(rpae.d_pvc(d_cal_tq(q), "tq"), dn)
    texto = ("DN{} com {:.1f}% de ocupação, máximo {:.1f}%: a ventilação "
             "primária não chega. ".format(dn, taxa * 100, maxima * 100))
    if maior > dn:
        texto += "Subir para DN{}, dividir".format(maior)
    else:
        texto += "Aumentar o tubo, dividir"
    texto += " o caudal por dois tubos de queda"
    if taxa <= 1 / 3.0:
        texto += " ou pôr ventilação secundária"
    return texto


def distancia_a_face(ponto, centro, meia_x, meia_y):
    """Distância do ponto à face da caixa, na direção do centro."""
    dx, dy = abs(ponto[0] - centro[0]), abs(ponto[1] - centro[1])
    escala = max(dx / meia_x if meia_x > 0 else 9e9 if dx else 0,
                 dy / meia_y if meia_y > 0 else 9e9 if dy else 0)
    if escala <= 1:
        return 0.0
    return distancia(ponto, centro) * (1 - 1.0 / escala)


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
