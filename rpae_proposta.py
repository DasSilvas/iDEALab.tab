# -*- coding: utf-8 -*-
""" Proposta de tubos de queda e caixas de visita a partir dos aparelhos e
da caixa de ramal. Sem dependência do Revit. Unidades: metros.

O que o projetista já colocou não se mexe: propõe-se só o que falta.
"""

import math

import rpae_esgotos as regras

# ============================================================
# CRITÉRIOS (alterar aqui)
# ============================================================

# Tubos de queda
DIST_ZONA = 2.5          # aparelhos a menos disto são da mesma zona
ALCANCE_TQ = 6.0         # distância em planta de um aparelho ao tubo de queda
ESP_MIN_TQ = 0.20        # espessura mínima da parede onde o tubo é embebido
PERTO_TQ = 0.35          # aparelho mais perto do que isto não deixa montar
PERTO_SANITAS = 0.60     # com duas ou mais sanitas, para caber o ramal comum
RAIO_TQ = 0.06           # tubo de 110: tem de caber dentro da parede
FOLGA_VAO = 0.20         # do eixo do tubo ao limite de uma janela ou porta

# Caixas
PAREDE = 0.30            # espessura considerada para as paredes exteriores
FOLGA_CAIXA = 0.15       # da face da caixa à parede
CAIXA_PEQUENA = 0.25     # meia largura da menor caixa: a face mais afastada
MEIA_NOVA = 0.40         # meia largura das caixas novas até 1 m de altura
MEIA_FUNDA = 0.60        # e das mais altas, que são redondas
FAIXA = 3.0              # faixa ao lado de cada fachada, prolongada até à raiz
CUSTO_TORTO = 0.8        # por metro de coletor enviesado em relação à casa
CUSTO_JUNTO = 0.4        # por metro de coletor encostado à casa
CUSTO_MURO = 3.0         # por muro atravessado: passa sob a fundação
JUNTO = 1.5              # encostado é a menos disto da face da parede
CUSTO_FUNDO = 0.3        # por metro do percurso mais longo: mais escavação
CUSTO_CAIXA = 4.0        # uma caixa a mais vale tanto como 4 m de tubo
ALCANCE_RAMAL = 8.0      # ramal enterrado, do aparelho à caixa
RAMAL_CURTO = 3.5        # daqui para cima já custa: vai sob as paredes
ENTRE_CAIXAS = 2.5       # distância mínima entre caixas
ALTURA_MIN = 0.40        # altura mínima de caixa
SOB_LAJE = 0.15          # do extradorso do tubo enterrado à face da laje

# Compartimentos onde se evita descer um tubo de queda
EVITAR = ["quarto", "sala", "estar"]


# ============================================================
# GEOMETRIA
# ============================================================

def dentro(p, pol):
    """Ponto dentro do polígono."""
    r = False
    j = len(pol) - 1
    for i in range(len(pol)):
        a, b = pol[i], pol[j]
        if (a[1] > p[1]) != (b[1] > p[1]) and p[0] < (
                (b[0] - a[0]) * (p[1] - a[1]) / (b[1] - a[1]) + a[0]):
            r = not r
        j = i
    return r


def dist_poligono(p, pol):
    """Distância ao polígono; 0 se estiver dentro."""
    if dentro(p, pol):
        return 0.0
    return min([regras._dist_ponto_seg(p, pol[i - 1], pol[i])
                for i in range(len(pol))])


def compartimento(p, salas):
    """
    (nome, polígono) do compartimento do ponto, ou do mais próximo até
    0,50 m: os aparelhos ficam muitas vezes dentro da parede.
    """
    melhor = None
    for s in salas:
        d = dist_poligono(p, s["pol"])
        if d <= 0.5 and (melhor is None or d < melhor[0]):
            melhor = (d, s)
    return melhor[1] if melhor else None


def _agrupar_perto(ids, pontos, dist):
    grupos = []
    soltos = sorted(ids)
    while soltos:
        grupo = [soltos.pop(0)]
        for g in grupo:             # a lista cresce durante o ciclo
            for o in [o for o in soltos
                      if regras.distancia(pontos[o], pontos[g]) <= dist]:
                soltos.remove(o)
                grupo.append(o)
        grupos.append(grupo)
    return grupos


# ============================================================
# TUBOS DE QUEDA
# ============================================================

def zonas(aparelhos, existentes):
    """
    Zonas de águas dos pisos de cima que ainda não têm tubo de queda.
    aparelhos: {id: dict(ponto, sanita)}; existentes: [(x, y)]
    """
    pontos = dict([(i, aparelhos[i]["ponto"]) for i in aparelhos])
    falta = [i for i in pontos if not [
        e for e in existentes
        if regras.distancia(e, pontos[i]) <= ALCANCE_TQ]]
    grupos = _agrupar_perto(falta, pontos, DIST_ZONA)
    com = [g for g in grupos if [i for i in g if aparelhos[i]["sanita"]]]
    sem = [g for g in grupos if g not in com]
    # Sem sanitas, junta-se a uma zona próxima em vez de ter tubo próprio
    for g in sem:
        perto = sorted([(min([regras.distancia(pontos[a], pontos[b])
                              for a in g for b in c]), com.index(c))
                        for c in com])
        if perto and perto[0][0] <= ALCANCE_TQ / 2:
            com[perto[0][1]] += g
        else:
            com.append(g)
    return com


def _candidatos_tq(paredes, vaos, pisos):
    """
    Pontos no eixo das paredes exteriores, para o tubo ficar embebido:
    tem de haver parede exterior no mesmo sítio em todos os pisos, e
    nenhuma janela ou porta, em nenhum deles.
    paredes: por piso, do mais baixo para cima, [(a, b, espessura)]
    vaos: [(ponto, largura)], de todos os pisos
    pisos: por piso, a lista de compartimentos
    """
    r = []
    for a, b, esp in paredes[0]:
        comp = regras.distancia(a, b)
        if comp < 0.5 or esp < ESP_MIN_TQ:
            continue
        ux, uy = (b[0] - a[0]) / comp, (b[1] - a[1]) / comp
        meus = []
        for v, larg in vaos:
            s = (v[0] - a[0]) * ux + (v[1] - a[1]) * uy
            h = abs(-(v[0] - a[0]) * uy + (v[1] - a[1]) * ux)
            if h < esp and -larg < s < comp + larg:
                meus.append((s, larg / 2.0 + FOLGA_VAO))
        for n in range(1, int(comp / 0.1)):
            s = n * 0.1
            if [1 for c, m in meus if abs(s - c) < m]:
                continue
            p = (a[0] + ux * s, a[1] + uy * s)
            if [1 for outras in paredes[1:] if not [
                    1 for c, d, e in outras if e >= ESP_MIN_TQ
                    and regras._dist_ponto_seg(p, c, d) <= e / 2 - RAIO_TQ]]:
                continue
            salas = []
            for piso in pisos:
                perto = sorted([(dist_poligono(p, x["pol"]), k)
                                for k, x in enumerate(piso)])
                if not perto or perto[0][0] > esp / 2 + 0.2:
                    break
                salas.append(piso[perto[0][1]])
            if len(salas) == len(pisos):
                r.append((p, (ux, uy), salas))
    return r


def _canto(p, eixo, pol):
    """Está encostado a uma parede perpendicular à exterior?"""
    for i in range(len(pol)):
        a, b = pol[i - 1], pol[i]
        n = regras.distancia(a, b)
        if n < 0.3:
            continue
        cos = abs((b[0] - a[0]) * eixo[0] + (b[1] - a[1]) * eixo[1]) / n
        if cos < 0.3 and regras._dist_ponto_seg(p, a, b) <= 0.40:
            return True
    return False


def propor_quedas(aparelhos, existentes, paredes, vaos, pisos, baixo):
    """
    Um tubo de queda por zona. baixo: pontos dos aparelhos do piso térreo,
    para não descer em cima deles.
    Devolve ([dict(ponto, ids, sala, canto)], [zonas sem solução])
    """
    candidatos = _candidatos_tq(paredes, vaos, pisos)
    r, falhas = [], []
    for zona in zonas(aparelhos, existentes):
        melhor = None
        for p, eixo, salas in candidatos:
            peso = custo = 0.0
            for i in zona:
                w = 2.0 if aparelhos[i]["sanita"] else 1.0
                d = regras.distancia(p, aparelhos[i]["ponto"])
                custo += w * d + (20.0 if d > ALCANCE_TQ else 0.0)
                peso += w
            custo /= peso
            varias = len([i for i in zona if aparelhos[i]["sanita"]]) > 1
            for i in zona:
                perto = PERTO_TQ
                if varias and aparelhos[i]["sanita"]:
                    perto = PERTO_SANITAS
                custo += 10.0 * max(0.0, perto - regras.distancia(
                    p, aparelhos[i]["ponto"]))
            if melhor is not None and custo >= melhor[0]:
                continue
            canto = _canto(p, eixo, salas[0]["pol"])
            if not canto:
                custo += 2.0
            if [b for b in baixo if regras.distancia(b, p) < 0.45]:
                custo += 2.0
            for s in salas:
                if [e for e in EVITAR if e in s["nome"].lower()]:
                    custo += 2.0
            if melhor is None or custo < melhor[0]:
                melhor = (custo, p, salas[0]["nome"], canto)
        if melhor is None:
            falhas.append(zona)
        else:
            r.append({"ponto": melhor[1], "ids": zona, "sala": melhor[2],
                      "canto": melhor[3]})
    return r, falhas


# ============================================================
# RAMAIS PELA PAREDE
# ============================================================

PAREDE_DN = 0.02         # a parede tem de ter o DN mais isto (m)
FOLGA_TUBO_VAO = 0.10    # do eixo do tubo a uma janela ou porta
MAX_PAREDE = 8.0         # percurso máximo pela parede (m)


def _projetar(p, a, b):
    """(posição ao longo de a-b, distância ao eixo, ponto no eixo)"""
    n = regras.distancia(a, b)
    ux, uy = (b[0] - a[0]) / n, (b[1] - a[1]) / n
    s = (p[0] - a[0]) * ux + (p[1] - a[1]) * uy
    q = (a[0] + ux * s, a[1] + uy * s)
    return s, regras.distancia(p, q), q


def _cruzamento(a, b, c, d):
    """Onde se cruzam os eixos de duas paredes; None se forem paralelas."""
    x1, y1 = b[0] - a[0], b[1] - a[1]
    x2, y2 = d[0] - c[0], d[1] - c[1]
    det = x1 * y2 - y1 * x2
    if abs(det) < 0.2 * regras.distancia(a, b) * regras.distancia(c, d):
        return None
    t = ((c[0] - a[0]) * y2 - (c[1] - a[1]) * x2) / det
    return (a[0] + t * x1, a[1] + t * y1)


class Paredes(object):

    """Percursos dentro das paredes de um piso, à cota de um tubo."""

    def __init__(self, paredes, vaos, z):
        """
        paredes: [(a, b, espessura)]; vaos: [(ponto, largura, zmin, zmax)]
        z: cota aproximada do tubo
        """
        self.paredes = []
        for a, b, esp in sorted(paredes, key=lambda w: -w[2]):
            if regras.distancia(a, b) < 0.2:
                continue
            # Paredes repetidas no mesmo sítio contam uma vez
            if [1 for c, d, e in self.paredes
                    if regras._dist_ponto_seg(a, c, d) < 0.05
                    and regras._dist_ponto_seg(b, c, d) < 0.05]:
                continue
            self.paredes.append((a, b, esp))
        self.vaos = [(v[0], v[1]) for v in vaos
                     if v[2] - FOLGA_TUBO_VAO < z < v[3] + FOLGA_TUBO_VAO]

    def atras(self, ponto, sentido):
        """
        (distância ao eixo, parede, ponto no eixo, espessura) da parede em
        que entra um aparelho, na direção do conector; ou None.
        """
        melhor = None
        for n, (a, b, esp) in enumerate(self.paredes):
            comp = regras.distancia(a, b)
            s, dist, q = _projetar(ponto, a, b)
            if not 0 <= s <= comp or not 0.0 < dist <= 0.35:
                continue
            frente = ((q[0] - ponto[0]) * sentido[0]
                      + (q[1] - ponto[1]) * sentido[1]) / dist
            if frente < 0.95:
                continue
            if melhor is None or dist < melhor[0]:
                melhor = (dist, n, q, esp)
        return melhor

    def encostada(self, ponto, sentido, dn):
        """(parede, ponto no eixo) em que entra um aparelho; ou (None, motivo)."""
        melhor = self.atras(ponto, sentido)
        if melhor is None:
            return None, "não está encostado a uma parede"
        dist, n, q, esp = melhor
        if esp < dn / 1000.0 + PAREDE_DN:
            return None, "a parede tem {:.0f} mm e não leva DN{}".format(
                esp * 1000, dn)
        if dist < regras.CURVA_90_CURTA.get(dn, 140) / 1000.0 + 0.007:
            return None, ("só há {:.0f} mm até ao eixo da parede e a curva "
                          "não cabe".format(dist * 1000))
        return n, q

    def leva(self, linha, dn, desde):
        """
        Se as paredes por onde passa a linha levam o DN, nos últimos
        metros (desde) até ao tubo de queda.
        """
        resto = 0.0
        for a, b in reversed(list(zip(linha[:-1], linha[1:]))):
            if resto >= desde - 0.05:
                break
            comp = regras.distancia(a, b)
            resto += comp
            if comp < 0.05:
                continue
            m = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            if not [w for w in self.paredes
                    if w[2] >= dn / 1000.0 + PAREDE_DN
                    and regras._dist_ponto_seg(m, w[0], w[1]) < 0.05]:
                return False
        return True

    def _livre(self, a, b):
        n = regras.distancia(a, b)
        if n < 0.01:
            return True
        for v, larg in self.vaos:
            s, dist, q = _projetar(v, a, b)
            m = larg / 2.0 + FOLGA_TUBO_VAO
            if dist < 0.3 and -m < s < n + m:
                return False
        return True

    def caminho(self, inicio, fim, dn):
        """
        Pontos do percurso mais curto, pelos eixos das paredes, entre dois
        pontos que já estão nos eixos; None se não houver.
        """
        nos = {}
        por_parede = {}

        def no(p):
            for k in nos:
                if regras.distancia(nos[k], p) < 0.02:
                    return k
            nos[len(nos)] = p
            return len(nos) - 1

        servem = [n for n, w in enumerate(self.paredes)
                  if w[2] >= dn / 1000.0 + PAREDE_DN]
        for n in servem:
            a, b, esp = self.paredes[n]
            comp = regras.distancia(a, b)
            pontos = []
            for p in (inicio, fim):
                s, dist, q = _projetar(p, a, b)
                if dist < 0.05 and -0.1 <= s <= comp + 0.1:
                    pontos.append(p)
            for m in servem:
                if m == n:
                    continue
                c, d, e = self.paredes[m]
                x = _cruzamento(a, b, c, d)
                if x and regras._dist_ponto_seg(x, a, b) < e / 2 + 0.1 \
                        and regras._dist_ponto_seg(x, c, d) < esp / 2 + 0.1:
                    pontos.append(x)
            ids = sorted(set([no(p) for p in pontos]),
                         key=lambda k: _projetar(nos[k], a, b)[0])
            por_parede[n] = ids
        vizinhos = dict([(k, set()) for k in nos])
        for ids in por_parede.values():
            for i, j in zip(ids[:-1], ids[1:]):
                if self._livre(nos[i], nos[j]):
                    vizinhos[i].add(j)
                    vizinhos[j].add(i)
        i0, i1 = no(inicio), no(fim)
        if i0 not in vizinhos or i1 not in vizinhos:
            return None
        custo, antes, feitos = {i0: 0.0}, {}, set()
        while True:
            abertos = [k for k in custo if k not in feitos]
            if not abertos:
                return None
            k = min(abertos, key=lambda x: custo[x])
            if k == i1:
                break
            feitos.add(k)
            for v in vizinhos[k]:
                c = custo[k] + regras.distancia(nos[k], nos[v])
                if c < custo.get(v, 1e9):
                    custo[v], antes[v] = c, k
        r = [nos[i1]]
        while k != i0:
            k = antes[k]
            r.insert(0, nos[k])
        if regras.comprimento(r) > MAX_PAREDE:
            return None
        # Tirar os pontos a meio de um troço reto
        n = 1
        while n < len(r) - 1:
            if regras._dist_ponto_seg(r[n], r[n - 1], r[n + 1]) < 0.01:
                r.pop(n)
            else:
                n += 1
        # Paredes um pouco tortas: a curva não aceita mais de 90°
        for n in range(len(r) - 2, 0, -1):
            a, b, c = r[n - 1], r[n], r[n + 1]
            ab, bc = regras.distancia(a, b), regras.distancia(b, c)
            u = ((b[0] - a[0]) / ab, (b[1] - a[1]) / ab)
            frente = (c[0] - b[0]) * u[0] + (c[1] - b[1]) * u[1]
            recuo = 0.01 * bc - frente
            if -0.05 * bc < frente < 0 and recuo < ab / 2:
                r[n] = (b[0] - u[0] * recuo, b[1] - u[1] * recuo)
        return r


def ao_longo(linha, p, tolerancia=0.05):
    """Metros de p até ao fim da linha; None se não estiver nela."""
    resto = 0.0
    for a, b in reversed(list(zip(linha[:-1], linha[1:]))):
        if regras._dist_ponto_seg(p, a, b) < tolerancia:
            return resto + regras.distancia(p, b)
        resto += regras.distancia(a, b)
    return None


def cotas_parede(chefe, outros, i, dn):
    """
    Cotas de um ramal pela parede, com inclinação i.
    chefe: (s, zc, dn do ramal); outros: {id: (s, zc, dn do ramal)}
    s: metros até ao tubo de queda; zc: cota do conector

    Cada aparelho entra na parede, curva e desce a 45° até ao ramal.
    Devolve (z0, descida do chefe, {id: descida}); a cota do ramal a s
    metros do tubo de queda é z0 + i*s. None se não couber.
    """
    def minimo(ramal):
        perna = regras.FORQUILHAS.get((dn, ramal), (0, 0, 220))[2]
        return (regras.CURVA_90[ramal] + perna + 10) / 1000.0 * 0.7071

    s, zc, meu = chefe
    primeiro = (regras.CURVA_90[meu] + regras.CURVA_45[meu] + 10) \
        / 1000.0 * 0.7071
    z0 = zc - i * s
    if outros:
        z0 = min([z0] + [z - minimo(r) - i * (x - minimo(r))
                         for x, z, r in outros.values()])
    d = (zc - z0 - i * s) / (1 - i)
    if d < 0.005:
        d = 0.0
    elif d < primeiro:
        d = primeiro
        z0 = zc - d - i * (s - d)
    return z0, d, dict([(k, (z - z0 - i * x) / (1 - i))
                        for k, (x, z, r) in outros.items()])


def sanitas_na_parede(rede, sanitas, tq, dn, dn_tq):
    """
    Ramal reto por trás das sanitas, dentro da parede, com as entradas a
    45° na horizontal. O eixo do tubo pode não ser o da parede.
    sanitas: {id: dict(boca, sentido, zc, dn)}; tq: (x, y)
    Devolve (solução, motivo); um deles é None.
    """
    ids = sorted(sanitas)
    varias = len(ids) > 1
    avanco = 0.0
    if varias:
        maior = max([sanitas[i]["dn"] for i in ids])
        avanco = (regras.CURVA_45[maior] + 18 + regras.FORQUILHAS.get(
            (dn, regras.dn_forquilha(dn, maior)), (0, 0, 160))[2]
        ) / 1000.0 * 0.7071
        fundo = 0.032 + avanco
    else:
        fundo = regras.CURVA_90_CURTA.get(dn, 140) / 1000.0 + 0.007
    atras = dict([(i, rede.atras(sanitas[i]["boca"], sanitas[i]["sentido"]))
                  for i in ids])
    if None in atras.values():
        return None, "não há parede por trás"
    if len(set([v[1] for v in atras.values()])) > 1:
        return None, "não estão todas na mesma parede"
    dist, n, q, esp = max(atras.values(), key=lambda v: v[0])
    perto = min([v[0] for v in atras.values()])
    a, b = rede.paredes[n][:2]
    s, d, p = _projetar(tq, a, b)
    folga = dn / 2000.0 + PAREDE_DN
    # Na parede do tubo de queda, o ramal tem de ir ao eixo dela
    if d < 0.05 and -0.1 <= s <= regras.distancia(a, b) + 0.1:
        eixo = perto
        precisa = max(2 * (fundo - (perto - esp / 2)), 2 * folga)
    else:
        eixo = max(fundo, perto)
        precisa = max(fundo + folga - (perto - esp / 2), 2 * folga)
    if esp < precisa - 0.002:
        return None, ("a parede tem {:.0f} cm e são precisos {:.0f} para "
                      "DN{}".format(esp * 100, math.ceil(precisa * 100 - 0.2),
                                    dn))
    v = sanitas[ids[0]]["sentido"]
    m = eixo - perto
    paredes = list(rede.paredes)
    paredes[n] = ((a[0] + v[0] * m, a[1] + v[1] * m),
                  (b[0] + v[0] * m, b[1] + v[1] * m), esp)
    nova = Paredes(paredes, [], 0)
    nova.vaos = rede.vaos
    eixos = {}
    for i in ids:
        x = nova.atras(sanitas[i]["boca"], v)
        if x is None:
            return None, "não há parede por trás"
        eixos[i] = x[2]
    linhas = dict([(i, nova.caminho(eixos[i], tq, dn)) for i in ids])
    if None in linhas.values():
        return None, "não há percurso pelas paredes até ao tubo de queda"
    chefe = max(ids, key=lambda i: regras.comprimento(linhas[i]))
    linha = linhas[chefe]
    s = dict([(i, ao_longo(linha, eixos[i])) for i in ids])
    if None in s.values():
        return None, "ficam para os dois lados do tubo de queda"
    if not nova.leva(linha, dn, s[chefe]):
        return None, "o percurso passa numa parede fina de mais para DN{}" \
            .format(dn)
    # Do último canto ao tubo de queda: a curva do canto e a entrada
    reto = regras.distancia(linha[-2], linha[-1])
    falta = regras.entrada_45(dn_tq, dn) + (
        regras.CURVA_45[dn] + regras.CURVA_90[dn]) / 1000.0
    if reto < falta:
        return None, ("só há {:.2f} m a direito até ao tubo de queda e são "
                      "precisos {:.2f}".format(reto, falta))
    return {"linha": linha, "eixos": eixos, "chefe": chefe, "s": s,
            "avanco": avanco, "sobra": reto - falta,
            "outros": dict([(i, avanco) for i in ids if i != chefe])}, None


# ============================================================
# CAIXAS
# ============================================================

class Terreno(object):

    """Onde se pode pôr caixas e por onde podem passar os coletores."""

    FAIXA = FAIXA

    def __init__(self, salas, muros, meia):
        self.pols = [s["pol"] for s in salas]
        self.bb = [(min([q[0] for q in p]), min([q[1] for q in p]),
                    max([q[0] for q in p]), max([q[1] for q in p]))
                   for p in self.pols]
        self.muros = muros
        self.meia = meia
        self._casa = {}
        self._malha = {}
        self._livre = {}
        self._passa = {}
        self.meios = {}
        self.custos = {}
        self.custo_caixa = CUSTO_CAIXA
        self.raiz = None
        self._perto = {}
        self.angulo = self._direcao()

    def _direcao(self):
        """Direção das fachadas: a mais comum nos compartimentos, 0 a 90°."""
        lados = []
        for p in self.pols:
            for a, b in zip(p, p[1:] + p[:1]):
                n = regras.distancia(a, b)
                if n > 0.5:
                    lados.append((math.atan2(b[1] - a[1], b[0] - a[0])
                                  % (math.pi / 2), n))
        if not lados:
            return 0.0

        def perto(u, v):
            d = abs(u - v)
            return min(d, math.pi / 2 - d) < 0.05

        return max([u for u, n in lados],
                   key=lambda u: sum([n for v, n in lados if perto(u, v)]))

    def rodar(self, p, sentido=1):
        """Coordenadas segundo as fachadas; com -1, o contrário."""
        c, s = math.cos(self.angulo), math.sin(self.angulo) * sentido
        return (p[0] * c + p[1] * s, p[1] * c - p[0] * s)

    def torto(self, a, b):
        """0 se o troço for paralelo a uma fachada, 1 se estiver a 45°."""
        t = math.atan2(b[1] - a[1], b[0] - a[0]) - self.angulo
        return abs(math.sin(2 * t))

    def junto(self, a, b):
        """Metros do troço encostados à casa."""
        comp = regras.distancia(a, b)
        n = max(int(comp / 0.8), 1)
        mau = 0
        for i in range(n):
            t = (i + 0.5) / n
            k = (int(round((a[0] + (b[0] - a[0]) * t) * 2)),
                 int(round((a[1] + (b[1] - a[1]) * t) * 2)))
            if k not in self._perto:
                self._perto[k] = self.casa(
                    (k[0] / 2.0, k[1] / 2.0)) < PAREDE + JUNTO
            mau += self._perto[k]
        return mau * comp / n

    def casa(self, p):
        """Distância à casa, contada da face interior das paredes."""
        k = (round(p[0], 2), round(p[1], 2))
        if k not in self._casa:
            d = 99.0
            for pol, b in zip(self.pols, self.bb):
                dx = max(b[0] - p[0], 0, p[0] - b[2])
                dy = max(b[1] - p[1], 0, p[1] - b[3])
                if dx * dx + dy * dy < d * d:
                    d = min(d, dist_poligono(p, pol))
                if d == 0:
                    break
            self._casa[k] = d
        return self._casa[k]

    def _debaixo(self, p):
        """Está por baixo da casa? Numa malha de 10 cm, para ser rápido."""
        k = (int(round(p[0] * 10)), int(round(p[1] * 10)))
        if k not in self._malha:
            q, lim = (k[0] / 10.0, k[1] / 10.0), PAREDE + 0.1
            self._malha[k] = bool([
                1 for pol, b in zip(self.pols, self.bb)
                if b[0] - lim < q[0] < b[2] + lim
                and b[1] - lim < q[1] < b[3] + lim
                and dist_poligono(q, pol) < lim])
        return self._malha[k]

    def livre(self, p):
        """Cabe aqui uma caixa?"""
        m = PAREDE + FOLGA_CAIXA + self.meia
        for pol, b in zip(self.pols, self.bb):
            if (b[0] - m < p[0] < b[2] + m and b[1] - m < p[1] < b[3] + m
                    and dist_poligono(p, pol) < m):
                return False
        for a, b, esp in self.muros:
            if regras._dist_ponto_seg(p, a, b) < esp / 2 + self.meia + 0.05:
                return False
        return True

    def quase_livre(self, p):
        """O mesmo, numa malha de 10 cm, para ser rápido."""
        k = (int(round(p[0] * 10)), int(round(p[1] * 10)))
        if k not in self._livre:
            self._livre[k] = self.livre((k[0] / 10.0, k[1] / 10.0))
        return self._livre[k]

    def destino(self, ponto, limite, pontos, saida):
        """(custo, caixa) de um tubo de queda. A rede pluvial tem outro."""
        return destino(ponto, limite, pontos, saida)

    def muros_cruzados(self, a, b):
        """Quantos muros e paredes soltas o troço atravessa."""
        def lado(p, q, r):
            return ((q[0] - p[0]) * (r[1] - p[1])
                    - (q[1] - p[1]) * (r[0] - p[0]))
        n = 0
        for c, d, esp in self.muros:
            # O muro do lote, junto à caixa de ramal, tem de se atravessar
            if (self.raiz is not None and regras._dist_ponto_seg(
                    self.raiz, c, d) < 1.5):
                continue
            if (lado(a, b, c) * lado(a, b, d) < 0
                    and lado(c, d, a) * lado(c, d, b) < 0):
                n += 1
        return n

    def por_baixo(self, a, b):
        """Metros do troço que passam por baixo da casa."""
        k = (round(a[0], 2), round(a[1], 2), round(b[0], 2), round(b[1], 2))
        if k not in self._passa:
            comp = regras.distancia(a, b)
            n = max(int(comp / 0.4), 1)
            mau = 0
            for i in range(1, n):
                t = i / float(n)
                if self._debaixo((a[0] + (b[0] - a[0]) * t,
                                  a[1] + (b[1] - a[1]) * t)):
                    mau += 1
            self._passa[k] = mau * comp / n
        return self._passa[k]

    def faixa(self, passo, raiz):
        """
        Sítios para caixas: até FAIXA da casa e, para lá disso, ao lado de
        cada fachada, no seu prolongamento até à caixa de ramal.
        Devolve (todos, os que estão numa malha com o dobro do passo).
        """
        folga = PAREDE + self.meia + self.FAIXA
        x0 = min([b[0] for b in self.bb] + [raiz[0]]) - folga
        y0 = min([b[1] for b in self.bb] + [raiz[1]]) - folga
        x1 = max([b[2] for b in self.bb] + [raiz[0]]) + folga
        y1 = max([b[3] for b in self.bb] + [raiz[1]]) + folga
        cantos = [self.rodar(q) for p in self.pols for q in p]
        lim = [(min([q[n] for q in cantos]) - PAREDE,
                max([q[n] for q in cantos]) + PAREDE) for n in (0, 1)]
        fim = self.rodar(raiz)

        def ao_lado(p):
            q = self.rodar(p)
            for n in (0, 1):
                a, b = lim[n]
                c, d = lim[1 - n]
                if (min(c, fim[1 - n]) <= q[1 - n] <= max(d, fim[1 - n])
                        and (0 <= a - q[n] <= self.FAIXA or 0 <= q[n] - b
                             <= self.FAIXA)):
                    return True
            return False

        r, largos = [], []
        for i in range(int((x1 - x0) / passo) + 1):
            for j in range(int((y1 - y0) / passo) + 1):
                p = (x0 + i * passo, y0 + j * passo)
                d = self.casa(p)
                # Longe da casa basta uma malha de metro a metro
                if d > folga and (i % 2 or j % 2 or not ao_lado(p)):
                    continue
                if self.livre(p):
                    r.append(p)
                    if not (i % 2 or j % 2):
                        largos.append(p)
        # E o mais encostado possível à casa: entre ela e um muro pode só
        # haver sítio aí, e a malha passar ao lado
        d = PAREDE + FOLGA_CAIXA + self.meia + 0.02
        for pol in self.pols:
            for a, b in zip(pol, pol[1:] + pol[:1]):
                n = regras.distancia(a, b)
                if n < 0.5:
                    continue
                u = ((b[0] - a[0]) / n, (b[1] - a[1]) / n)
                for k in range(int(n) + 1):
                    s = min(k + 0.5, n)
                    for v in (d, -d):
                        p = (a[0] + u[0] * s - u[1] * v,
                             a[1] + u[1] * s + u[0] * v)
                        if self.livre(p) and not [
                                q for q in r if regras.distancia(p, q) < 0.2]:
                            r.append(p)
                            largos.append(p)
        return r, largos


def _intermedias(comp):
    """Quantas caixas a meio de um troço reto, para respeitar os 15 m."""
    return max(int(math.ceil(comp / regras.DIST_MAX_CAIXAS - 1e-6)) - 1, 0)


def pontos_a_meio(ter, a, b):
    """
    Caixas a meio de um troço reto, com 15 m no máximo entre elas. Se uma
    cair em cima de um muro, desliza até 2 m; se não chegar, põe mais uma.
    """
    chave = (round(a[0], 2), round(a[1], 2), round(b[0], 2), round(b[1], 2))
    if chave in ter.meios:
        return ter.meios[chave]
    comp = regras.distancia(a, b)
    k = _intermedias(comp)
    r = []

    def ponto(s):
        return (a[0] + (b[0] - a[0]) * s / comp,
                a[1] + (b[1] - a[1]) * s / comp)

    for n in ((k, k + 1) if k else ()):
        r, antes = [], 0.0
        for i in range(1, n + 1):
            s = comp * i / (n + 1)
            for d in sorted([x * 0.1 for x in range(-20, 21)], key=abs):
                resto = comp - s - d
                if (s + d - antes <= regras.DIST_MAX_CAIXAS + 1e-6
                        and resto <= regras.DIST_MAX_CAIXAS * (n + 1 - i)
                        + 1e-6 and ter.quase_livre(ponto(s + d))):
                    r.append(ponto(s + d))
                    antes = s + d
                    break
        if len(r) == n:
            break
    else:
        r = [ponto(comp * i / (k + 1)) for i in range(1, k + 1)]
    ter.meios[chave] = r
    return r


def _custo_coletor(ter, a, b):
    v = ter.custos.get((a, b))
    if v is None:
        c = regras.distancia(a, b)
        # De preferência paralelo às fachadas e afastado da casa. O último
        # troço, até à caixa de ramal, pode ir enviesado: conta menos
        fim = 0.0
        if ter.raiz is not None and regras.distancia(b, ter.raiz) < 0.01:
            fim = min(c, regras.DIST_MAX_CAIXAS)
        v = (c + CUSTO_TORTO * ter.torto(a, b) * (c - 0.7 * fim)
             + CUSTO_JUNTO * ter.junto(a, b)
             + 15.0 * ter.por_baixo(a, b)
             + CUSTO_MURO * ter.muros_cruzados(a, b)
             + 100.0 * max(0.0, ENTRE_CAIXAS - c)
             + CUSTO_CAIXA * len(pontos_a_meio(ter, a, b)))
        ter.custos[(a, b)] = v
    return v


def ligar(pontos, raiz, saida_raiz, ter):
    """Árvore de caixas: {id: caixa a jusante}, ordem e custo."""
    pai, ordem, total = {raiz: None}, [raiz], 0.0
    saida = {raiz: saida_raiz}
    # A melhor ligação de cada caixa por ligar: só muda com a última entrada
    faltam = [c for c in pontos if c != raiz]
    melhores, j = {}, raiz
    while faltam:
        melhor = None
        for c in faltam:
            v = ter.custos.get((pontos[c], pontos[j]))
            if v is None:
                v = _custo_coletor(ter, pontos[c], pontos[j])
            x = melhores.get(c)
            if x is None or v < x[0]:
                if not regras.entra_bem(pontos[j], pontos[c], saida[j]):
                    v += 200.0
                if x is None or v < x[0]:
                    x = melhores[c] = (v, j)
            if melhor is None or x[0] < melhor[0]:
                melhor = (x[0], c, x[1])
        v, c, k = melhor
        pai[c] = k
        ordem.append(c)
        faltam.remove(c)
        saida[c] = (pontos[k][0] - pontos[c][0], pontos[k][1] - pontos[c][1])
        total += v
        j = c
    return pai, ordem, saida, total


def destino(ponto, limite, pontos, saida):
    """
    (custo, caixa) para um tubo de queda (com limite até à face da caixa)
    ou para um ramal enterrado (limite None). Tudo em linha reta.
    """
    melhor = None
    for c in pontos:
        d = regras.distancia(ponto, pontos[c])
        v = d
        if limite is not None:
            v += 500.0 * max(0.0, d - CAIXA_PEQUENA - limite)
        elif d > RAMAL_CURTO:
            v += 2.0 * (d - RAMAL_CURTO)
            v += 10.0 * max(0.0, d - ALCANCE_RAMAL)
        if not regras.entra_bem(pontos[c], ponto, saida[c]):
            v += 200.0
        if melhor is None or v < melhor[0]:
            melhor = (v, c)
    return melhor


def _avaliar(pontos, raiz, saida_raiz, quedas, ramais, ter, alcance):
    pai, ordem, saida, total = ligar(pontos, raiz, saida_raiz, ter)
    total += ter.custo_caixa * len(pontos)
    # Percurso de cada caixa até à raiz: gasta altura
    longe = {raiz: 0.0}
    for c in ordem[1:]:
        longe[c] = longe[pai[c]] + regras.distancia(pontos[c],
                                                    pontos[pai[c]])
    total += CUSTO_FUNDO * max(longe.values())
    if alcance is not None:
        total += 20.0 * sum([max(0.0, v - alcance) for v in longe.values()])
    ids = list(pontos)
    for n, c in enumerate(ids):
        for j in ids[:n]:
            if pai[c] != j and pai[j] != c:
                total += 100.0 * max(0.0, ENTRE_CAIXAS - regras.distancia(
                    pontos[c], pontos[j]))
    for p, limite in quedas:
        total += ter.destino(p, limite, pontos, saida)[0]
    for p in ramais:
        total += 1.5 * destino(p, None, pontos, saida)[0]
    return total


def _caminho(ter, malha, a, alvos):
    """Caixas intermédias de a até ao alvo mais fácil, à volta da casa."""
    custo = {a: 0.0}
    antes = {a: None}
    feitos = set()
    todos = [a] + malha + alvos
    while True:
        abertos = [p for p in custo if p not in feitos]
        if not abertos:
            return []
        p = min(abertos, key=lambda q: custo[q])
        if p in alvos:
            r = []
            p = antes[p]
            while p is not None and p != a:
                r.append(p)
                p = antes[p]
            return r
        feitos.add(p)
        for q in todos:
            if q in feitos:
                continue
            d = regras.distancia(p, q)
            v = custo[p] + d + CUSTO_CAIXA * (1 + _intermedias(d))
            if v >= custo.get(q, 1e9) or ter.por_baixo(p, q) > 0:
                continue
            v = custo[p] + CUSTO_CAIXA + _custo_coletor(ter, p, q)
            if v < custo.get(q, 1e9):
                custo[q] = v
                antes[q] = p


def caixas_interiores(quedas, fixas, ter, salas, paredes, aparelhos, raiz):
    """
    Uma caixa dentro de casa para cada tubo de queda que não tenha sítio
    para ela no exterior, nem outra caixa, dentro do limite.
    quedas: [(ponto, limite até à face)]; fixas: {id: (x, y)} já no modelo
    paredes: [(a, b, espessura)] do piso; aparelhos: pontos do piso térreo
    Devolve ({id: ponto}, [n.º dos que ficaram sem sítio]).
    """
    r, falhas, fora = {}, [], None
    meia = ter.meia
    for n, (tq, limite) in enumerate(quedas):
        raio = limite + CAIXA_PEQUENA
        volta = [(tq[0] + d * math.cos(math.radians(g)),
                  tq[1] + d * math.sin(math.radians(g)))
                 for d in [raio * k / 6.0 for k in range(1, 7)]
                 for g in range(0, 360, 10)]
        if ([1 for p in list(fixas.values()) + list(r.values())
                if regras.distancia(p, tq) <= raio + 0.01]
                or [1 for p in volta if ter.livre(p)]):
            continue
        if fora is None:
            fora = ter.faixa(0.5, raiz)[0]
        alvo = min(list(fixas.values()) + fora,
                   key=lambda p: regras.distancia(p, tq))
        melhor = None
        d = meia + 0.30
        while d <= raio - 0.02:
            for g in range(0, 360, 10):
                p = (tq[0] + d * math.cos(math.radians(g)),
                     tq[1] + d * math.sin(math.radians(g)))
                s = compartimento(p, salas)
                if s is None or not dentro(p, s["pol"]):
                    continue
                # As caixas ficam alinhadas com o coletor: conta a diagonal
                if [1 for a, b, esp in paredes if regras._dist_ponto_seg(
                        p, a, b) < esp / 2 + meia * 1.1]:
                    continue
                if [1 for q in aparelhos
                        if regras.distancia(p, q) < meia + 0.25]:
                    continue
                if not regras.entra_bem(p, tq, (alvo[0] - p[0],
                                                alvo[1] - p[1])):
                    continue
                v = regras.distancia(p, alvo) + 0.5 * d
                if [1 for e in EVITAR + ["cozinha"]
                        if e in s["nome"].lower()]:
                    v += 3.0
                if melhor is None or v < melhor[0]:
                    melhor = (v, p)
            d += 0.10
        if melhor is None:
            falhas.append(n)
        else:
            r["I{}".format(len(r) + 1)] = melhor[1]
    return r, falhas


def propor_caixas(fixas, raiz, saida_raiz, quedas, ramais, ter,
                  alcance=None, interiores=0):
    """
    interiores: quantas das fixas são caixas novas, dentro de casa
    alcance: percurso máximo até à raiz com a altura disponível
    fixas: {id: (x, y)} já no modelo, incluindo a raiz (caixa de ramal)
    quedas: [(ponto, limite até à face)]; ramais: [ponto] do piso térreo
    Devolve {id: ponto}: as fixas e as novas, com id "N1", "N2"...
    """
    ter.raiz = fixas[raiz]
    ter.custos.clear()
    # Se já há caixas no modelo, é para as ligar: só põe mais se for preciso
    ter.custo_caixa = CUSTO_CAIXA if len(fixas) - interiores == 1 \
        else 15.0
    malha, larga = ter.faixa(0.5, fixas[raiz])

    vistos = {}

    def custo(novas):
        chave = tuple(sorted(novas))
        if chave not in vistos:
            vistos[chave] = _custo(novas)
        return vistos[chave]

    def _custo(novas):
        pontos = dict(fixas)
        for n, p in enumerate(novas):
            pontos["N{}".format(n + 1)] = p
        return _avaliar(pontos, raiz, saida_raiz, quedas, ramais, ter,
                        alcance)

    # Partida: uma caixa por tubo de queda e por zona do piso térreo,
    # ligadas à caixa de ramal à volta da casa
    alvos = [q[0] for q in quedas]
    soltos = dict(enumerate(ramais))
    for g in _agrupar_perto(soltos, soltos, 3.5):
        alvos.append((sum([soltos[i][0] for i in g]) / len(g),
                      sum([soltos[i][1] for i in g]) / len(g)))
    # Duas partidas: ramos a juntarem-se pelo caminho, ou cada um direto à
    # caixa de ramal. Fica a que der melhor resultado
    melhor, partidas = None, []
    for juntar in (True, False):
        novas = []
        for a in alvos:
            if not malha:
                break
            p = min(malha, key=lambda q: regras.distancia(q, a))
            if p in novas or [f for f in fixas.values()
                              if regras.distancia(f, a)
                              <= regras.distancia(p, a) + 0.3]:
                continue
            caminho = _caminho(ter, larga, p, list(fixas.values()) + (novas if juntar
                                                        else []))
            novas += [p] + [q for q in caminho if q not in novas]

        partida = sorted(novas)
        if partida in partidas:
            continue
        partidas.append(partida)

        # Melhorar: tirar caixas, mudá-las de sítio e acrescentar
        atual = custo(novas)
        vizinhos = 2.1
        # Duas vezes: depois de afinar, ainda pode valer a pena mudar
        for vez in (1, 2):
            for volta in range(12):
                antes = atual
                for n in reversed(range(len(novas))):
                    t = novas[:n] + novas[n + 1:]
                    v = custo(t)
                    if v < atual - 1e-6:
                        novas, atual = t, v
                for n in range(len(novas)):
                    aqui = novas[n]
                    for q in malha:
                        if 0 < regras.distancia(q, aqui) <= vizinhos:
                            t = novas[:n] + [q] + novas[n + 1:]
                            v = custo(t)
                            if v < atual - 1e-6:
                                novas, atual = t, v
                for q in larga:
                    v = custo(novas + [q])
                    if v < atual - 1e-6:
                        novas, atual = novas + [q], v
                if atual > antes - 1e-6:
                    # Pôr uma caixa e alinhar a mais próxima com ela
                    feito = novas, atual
                    for q in larga:
                        a = ter.rodar(q)
                        for m in range(len(novas)):
                            if not 1.0 < regras.distancia(novas[m], q) < 7.0:
                                continue
                            b = ter.rodar(novas[m])
                            for p in [(a[0], b[1] + x) for x in (-1.5, 0, 1.5)] \
                                    + [(b[0] + x, a[1]) for x in (-1.5, 0, 1.5)]:
                                p = ter.rodar(p, -1)
                                if regras.distancia(p, q) < ENTRE_CAIXAS \
                                        or not ter.livre(p):
                                    continue
                                t = novas[:m] + [p] + novas[m + 1:] + [q]
                                v = custo(t)
                                if v < feito[1] - 1e-6:
                                    feito = t, v
                    novas, atual = feito
                if atual > antes - 1e-6:
                    # Tirar uma caixa só compensa, às vezes, se a do lado
                    # também mudar de sítio
                    for n in reversed(range(len(novas))):
                        t = novas[:n] + novas[n + 1:]
                        for m in sorted(range(len(t)), key=lambda k:
                                        regras.distancia(t[k], novas[n]))[:2]:
                            for q in malha:
                                if regras.distancia(q, t[m]) <= vizinhos:
                                    u = t[:m] + [q] + t[m + 1:]
                                    v = custo(u)
                                    if v < atual - 1e-6:
                                        novas, atual = u, v
                                        break
                            if atual < antes - 1e-6:
                                break
                        if atual < antes - 1e-6:
                            break
                if atual > antes - 1e-6:
                    break

            # Afinar a posição, de 10 em 10 cm
            for passo in (0.3, 0.1):
                for volta in range(6):
                    antes = atual
                    for n in range(len(novas)):
                        for dx in (-passo, 0, passo):
                            for dy in (-passo, 0, passo):
                                q = (novas[n][0] + dx, novas[n][1] + dy)
                                if not ter.livre(q):
                                    continue
                                t = novas[:n] + [q] + novas[n + 1:]
                                v = custo(t)
                                if v < atual - 1e-6:
                                    novas, atual = t, v
                    if atual > antes - 1e-6:
                        break
        if melhor is None or atual < melhor[0] - 1e-6:
            melhor = (atual, novas)
    novas = melhor[1]

    r = dict(fixas)
    for n, p in enumerate(novas):
        r["N{}".format(n + 1)] = p

    # Troços com mais de 15 m: caixas intermédias, igualmente espaçadas
    pai = ligar(r, raiz, saida_raiz, ter)[0]
    for c in list(pai):
        if pai[c] is None:
            continue
        for i, p in enumerate(pontos_a_meio(ter, r[c], r[pai[c]])):
            r["{}/{}".format(c, i + 1)] = p
    return r


# ============================================================
# MARCAS
# ============================================================

def marca(prefixo, n):
    """TQ.01, ED.01, RNI.01"""
    return "{}.{:02d}".format(prefixo, n)


def numerar_quedas(marcas, ordem, prefixo="TQ"):
    """
    marcas: {id: marca atual ou ""}; ordem: ids pela ordem pretendida.
    Quem já tem uma marca TQ.nn única fica com ela.
    """
    r, usados = {}, set()
    for i in ordem:
        m = marcas.get(i) or ""
        if (m.startswith(prefixo + ".") and m[len(prefixo) + 1:].isdigit()
                and m not in usados):
            r[i] = m
            usados.add(m)
    n = 1
    for i in ordem:
        if i in r:
            continue
        while marca(prefixo, n) in usados:
            n += 1
        r[i] = marca(prefixo, n)
        usados.add(r[i])
    return r
