# -*- coding: utf-8 -*-
""" Traçado da rede pluvial, sem Revit: da caleira à parede, sítios das
caixas, cotas e DN, com desvio da rede doméstica. Metros; pontos (x, y).
"""

import math

import rpae
import rpae_esgotos
import rpae_pluviais as regras
import rpae_proposta as proposta

distancia = rpae_esgotos.distancia

# ============================================================
# CRITÉRIOS (alterar aqui)
# ============================================================

PAREDE_MAX = 0.9         # da caleira ao eixo da parede: 10 x DN90 (art. 233.º)
DESVIO_MIN = 0.25        # menos do que isto não leva duas curvas
PASSO_VAO = 0.05         # ao longo da caleira, à procura de sítio sem vãos
FOLGA_VAO = 0.10         # do eixo do tubo ao limite do vão
CUSTO_SOB = 8.0          # por metro de pé por baixo da casa
CRUZAR = 1.0             # por cada tubo da outra rede (x 3 m de coletor)
MALHA = 0.7              # entre sítios possíveis para caixas (m)
TOCO = 0.15              # troço a prumo à saída da caleira
LIMITE_PE = 4.0          # do tubo de queda à face da caixa, de preferência
SAIDA_TERRENO = 0.20     # do solo ao tubo, na descarga direta
EIXO = 0.07              # do fundo da caixa ao eixo dos tubos
ALTURA_MIN = proposta.ALTURA_MIN
PASSO = rpae_esgotos.PASSO_ALTURA
LAJE = 0.30              # laje térrea
SOB_LAJE = 0.05
FOLGA_TUBOS = 0.03       # entre as faces de dois tubos que se cruzam
FOLGA_CAIXAS = 2 * proposta.MEIA_NOVA + 0.03
MEIA_DOMESTICA = 0.45
ABAIXAR_MAX = 0.60       # a última caixa, para não bater na outra rede
ALTURA_MIN_FINAL = 0.60  # a última caixa pode subir até ficar com esta altura
FORA, DENTRO = 1, -1     # em planta: pluviais por fora, domésticos junto à casa
CUSTO_LADO = 4.0         # por metro de coletor do lado errado da outra rede
AVISO_LADO = 3.0         # avisa a partir destes metros do lado errado
PERTO_LADO = 5.0         # só conta com a outra rede a menos disto
LONGE_CASA = 5.0         # daqui para fora já não há lado de dentro
FOLGA_LADO = 0.30        # quanto tem de ir mais por fora (ou por dentro)
RESERVA = 2.4            # da parede: o que os pluviais deixam para os domésticos
FAIXA_FORA = 4.5         # até onde podem ir as caixas pluviais
ACIMA, ABAIXO = 1, -1    # os pluviais passam por cima; os domésticos, por baixo
INCLINACOES = [n / 1000.0 for n in range(10, 41, 5)]
MIN_DOMESTICO = 0.015    # com menos, o DN dos domésticos cresce de mais


# ============================================================
# DA CALEIRA À PAREDE
# ============================================================

def _projetar(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    l2 = dx * dx + dy * dy
    t = 0.0
    if l2 > 0:
        t = max(0.0, min(1.0, ((p[0] - a[0]) * dx
                               + (p[1] - a[1]) * dy) / l2))
    return (a[0] + t * dx, a[1] + t * dy)


def no_vao(p, z, z_fim, vaos):
    """O vão por onde passaria um tubo a prumo em p, ou None."""
    for v in vaos:
        q, larg, z0, z1 = v
        if z0 < z and z1 > z_fim and distancia(p, q) < larg / 2 + FOLGA_VAO:
            return v
    return None


def descida(p, z, paredes, raio=0.045):
    """
    Onde desce o tubo de queda de uma caleira em p, à cota z.
    paredes: exteriores, [(a, b, espessura, z0, z1)].
    Devolve (ponto na parede, parede ou None, aviso).
    """
    perto = []
    for w in paredes:
        a, b, esp, z0, z1 = w
        if not z0 <= z - 0.8 <= z1:
            continue
        q = _projetar(p, a, b)
        perto.append((distancia(p, q), q, w))
    if not perto:
        return p, None, "sem parede exterior por baixo: desce a direito"
    d, q, w = min(perto, key=lambda x: x[0])
    if d > PAREDE_MAX:
        return p, None, ("a parede exterior mais próxima está a {:.2f} m: "
                         "desce a direito, à vista".format(d))
    if d <= max(w[2] / 2 - raio, 0.0):
        return p, w, ""
    if d < DESVIO_MIN:
        return p, w, ("está a {:.2f} m do eixo da parede: pouco para o desvio, "
                      "desce a direito".format(d))
    return q, w, ""


def sitio(p, z, paredes, vaos, z_fim, beirado, contorno, outras=()):
    """
    O sítio da descarga: p, se o tubo descer sem passar em portas nem
    janelas; senão, o ponto mais próximo ao longo da caleira onde desça.
    beirado: (a, b), o lado da área por onde corre a caleira, ou None
    contorno: o da área; outras: pontos das outras caleiras.
    Devolve (ponto, vão que estava no caminho ou None); (None, vão) se não
    houver sítio.
    """
    q, w = descida(p, z, paredes)[:2]
    vao = no_vao(q, z, z_fim, vaos)
    if vao is None:
        return p, None
    eixo = beirado or (w[:2] if w else None)
    if eixo is None:
        return None, vao
    a, b = eixo
    c = distancia(a, b)
    u = ((b[0] - a[0]) / c, (b[1] - a[1]) / c)
    for n in range(1, int(c / PASSO_VAO) + 1):
        for s in (n * PASSO_VAO, -n * PASSO_VAO):
            r = (p[0] + u[0] * s, p[1] + u[1] * s)
            if not regras.dentro(r, contorno):
                continue
            q, x = descida(r, z, paredes)[:2]
            if x is None or no_vao(q, z, z_fim, vaos):
                continue
            if [1 for o in outras if distancia(o, r) < 0.30]:
                continue
            return r, vao
    return None, vao


def pontos_descida(p, z, q):
    """Da caleira à prumada: toco e troço quase horizontal, com 2%."""
    d = distancia(p, q)
    if d < 0.01:
        return [(p[0], p[1], z)]
    return [(p[0], p[1], z), (p[0], p[1], z - TOCO),
            (q[0], q[1], z - TOCO - regras.INCLINACAO * d)]


# ============================================================
# TERRENO, com a rede doméstica
# ============================================================

class _Guardados(dict):

    """Os custos servem para todas as tentativas: não se esvaziam."""

    def clear(self):
        pass


class ComOutraRede(proposta.Terreno):

    """
    O terreno com a outra rede já no modelo. Serve às duas.
    caixas: [(x, y)] a evitar; tubos: [(a, b, raio)] enterrados, com pontos
    (x, y, z). posicao: FORA ou DENTRO da outra rede, em planta.
    """

    posicao = DENTRO

    def __init__(self, salas, muros, meia, caixas, tubos, coletores=None):
        proposta.Terreno.__init__(self, salas, muros, meia)
        self.caixas = list(caixas)
        self.tubos = tubos
        # Para escolher sítios bastam os troços a sério, sem os das curvas
        self._longos = [(a[:2], b[:2], r) for a, b, r in tubos
                        if distancia(a, b) > 0.4]
        # Os coletores da outra rede: os que vão de caixa a caixa
        self.coletores = coletores
        if coletores is None:
            self.coletores = [(a, b) for a, b, r in self._longos
                              if self._na_caixa(a) and self._na_caixa(b)]
        self._lado = {}
        self._cruza = {}
        self._sob = {}
        self._ate = {}

    def por_baixo(self, a, b):
        k = (a, b)
        if k not in self._sob:
            self._sob[k] = proposta.Terreno.por_baixo(self, a, b)
        return self._sob[k]

    def _na_caixa(self, p):
        return bool([1 for c in self.caixas if distancia(p, c) < 1.0])

    def _errado(self, k):
        """Neste sítio fica do lado errado da outra rede?"""
        p = (k[0] / 4.0, k[1] / 4.0)
        aqui = self.casa(p)
        if not 0 < aqui < LONGE_CASA:
            return False
        if not self.coletores:
            return self.posicao == FORA and aqui < proposta.PAREDE + RESERVA
        q = min([_projetar(p, a, b) for a, b in self.coletores],
                key=lambda x: distancia(x, p))
        la = self.casa(q)
        if distancia(p, q) > PERTO_LADO or not 0 < la < LONGE_CASA:
            return False
        return (aqui - la) * self.posicao < FOLGA_LADO

    def lado_errado(self, a, b):
        """Metros do coletor do lado errado da outra rede, em planta."""
        c = distancia(a, b)
        n = max(int(c / 0.5), 1)
        mau = 0
        for i in range(n):
            t = (i + 0.5) / n
            k = (int(round((a[0] + (b[0] - a[0]) * t) * 4)),
                 int(round((a[1] + (b[1] - a[1]) * t) * 4)))
            v = self._lado.get(k)
            if v is None:
                v = self._lado[k] = self._errado(k)
            mau += v
        return mau * c / n

    def junto(self, a, b):
        return (proposta.Terreno.junto(self, a, b)
                + CUSTO_LADO / proposta.CUSTO_JUNTO * self.lado_errado(a, b))

    def livre(self, p):
        folga = (self.meia + MEIA_DOMESTICA) * 1.2 + 0.05
        for c in self.caixas:
            if distancia(p, c) < folga:
                return False
        for a, b, r in self.tubos:
            if (min(a[0], b[0]) - 1 < p[0] < max(a[0], b[0]) + 1
                    and min(a[1], b[1]) - 1 < p[1] < max(a[1], b[1]) + 1
                    and rpae_esgotos._dist_ponto_seg(p, a[:2], b[:2])
                    < self.meia + r + 0.10):
                return False
        return proposta.Terreno.livre(self, p)

    def estorvos(self, a, b):
        """O que o troço encontra da outra rede: caixas e tubos."""
        k = (a, b)
        if k in self._cruza:
            return self._cruza[k]
        x0, x1 = min(a[0], b[0]) - 0.7, max(a[0], b[0]) + 0.7
        y0, y1 = min(a[1], b[1]) - 0.7, max(a[1], b[1]) + 0.7
        v = 10.0 * len(self.caixas_no_caminho(a, b))
        for c, d, r in self._longos:
            if (c[0] < x0 and d[0] < x0 or c[0] > x1 and d[0] > x1
                    or c[1] < y0 and d[1] < y0 or c[1] > y1 and d[1] > y1):
                continue
            if rpae_esgotos._dist_segs(a, b, c, d) < r + 0.10:
                v += CRUZAR
        self._cruza[k] = v
        return v

    def caixas_no_caminho(self, a, b):
        x0, x1 = min(a[0], b[0]) - 0.7, max(a[0], b[0]) + 0.7
        y0, y1 = min(a[1], b[1]) - 0.7, max(a[1], b[1]) + 0.7
        return [c for c in self.caixas
                if x0 < c[0] < x1 and y0 < c[1] < y1
                and rpae_esgotos._dist_ponto_seg(c, a, b)
                < MEIA_DOMESTICA * 1.15 + 0.08]

    def muros_cruzados(self, a, b):
        return (proposta.Terreno.muros_cruzados(self, a, b)
                + self.estorvos(a, b))


class Terreno(ComOutraRede):

    """O dos pluviais. Serve só para uma última caixa."""

    FAIXA = FAIXA_FORA
    posicao = FORA

    def __init__(self, *dados):
        ComOutraRede.__init__(self, *dados)
        self.custos = _Guardados()

    def faixa(self, passo, raiz):
        return proposta.Terreno.faixa(self, max(passo, MALHA), raiz)

    def destino(self, ponto, limite, pontos, saida):
        melhor = None
        for c in pontos:
            p = pontos[c]
            k = (ponto, p)
            v = self._ate.get(k)
            if v is None:
                d = distancia(ponto, p)
                v = d + 5.0 * max(0.0, d - proposta.CAIXA_PEQUENA - limite)
                # Por baixo da casa só se não houver melhor
                v += CUSTO_SOB * self.por_baixo(ponto, p)
                v += 3.0 * self.estorvos(ponto, p)
                self._ate[k] = v
            if melhor is not None and v >= melhor[0]:
                continue
            if not rpae_esgotos.entra_bem(p, ponto, saida[c]):
                v += 200.0
            if melhor is None or v < melhor[0]:
                melhor = (v, c)
        return melhor


# ============================================================
# COTAS
# ============================================================

def _ponto_seg3(p, a, b):
    u = [b[n] - a[n] for n in range(3)]
    l2 = sum([x * x for x in u])
    t = 0.0
    if l2 > 0:
        t = max(0.0, min(1.0, sum([(p[n] - a[n]) * u[n]
                                   for n in range(3)]) / l2))
    return math.sqrt(sum([(p[n] - a[n] - t * u[n]) ** 2 for n in range(3)]))


def dist_segs3(a, b, c, d):
    """Distância entre dois segmentos no espaço."""
    u = [b[n] - a[n] for n in range(3)]
    v = [d[n] - c[n] for n in range(3)]
    w = [a[n] - c[n] for n in range(3)]
    uu, uv, vv = [sum([x[n] * y[n] for n in range(3)])
                  for x, y in ((u, u), (u, v), (v, v))]
    uw, vw = [sum([x[n] * w[n] for n in range(3)]) for x in (u, v)]
    r = [_ponto_seg3(a, c, d), _ponto_seg3(b, c, d),
         _ponto_seg3(c, a, b), _ponto_seg3(d, a, b)]
    det = uu * vv - uv * uv
    if det > 1e-9:
        s, t = (uv * vw - vv * uw) / det, (uu * vw - uv * uw) / det
        if 0 <= s <= 1 and 0 <= t <= 1:
            r.append(math.sqrt(sum([(w[n] + s * u[n] - t * v[n]) ** 2
                                    for n in range(3)])))
    return min(r)


def cotas(pontos, tampas, pai, ordem, soleira_raiz, inclinacoes, minimos):
    """
    {caixa: dict(soleira, altura, comprimento, inclinacao)} e o que falta
    descer na última caixa para a rede caber.
    """
    r, falta = {}, 0.0
    for c in ordem:
        if pai[c] is None:
            r[c] = {"soleira": soleira_raiz, "comprimento": 0.0,
                    "altura": tampas[c] - soleira_raiz, "inclinacao": None}
            falta = max(falta, minimos.get(c, 0.0) - r[c]["altura"])
            continue
        jus = r[pai[c]]["soleira"]
        comp = distancia(pontos[c], pontos[pai[c]])
        tubo = max(comp - FOLGA_CAIXAS, 0.1)

        def altura_para(i):
            return math.floor((tampas[c] - jus - i * tubo) / PASSO
                              + 1e-6) * PASSO

        altura = altura_para(inclinacoes.get(c, regras.INCLINACAO))
        funda = altura_para(regras.INCLINACAO_MIN)
        while (altura + PASSO <= funda + 1e-6 and (
                tampas[c] - altura - jus > regras.INCLINACAO_MAX * tubo + 1e-6
                or altura < minimos.get(c, ALTURA_MIN) - 1e-6)):
            altura += PASSO
        falta = max(falta, minimos.get(c, ALTURA_MIN) - altura)
        soleira = tampas[c] - altura
        r[c] = {"soleira": soleira, "altura": altura, "comprimento": comp,
                "inclinacao": (soleira - jus) / tubo}
    return r, falta


def segmentos(pontos, pai, cota, quedas, dns=None):
    """[(nome, a, b, raio)] dos coletores e dos pés dos tubos de queda."""
    r = []
    for c in pai:
        j = pai[c]
        if j is not None:
            r.append((c, pontos[c] + (cota[c]["soleira"] + EIXO,),
                      pontos[j] + (cota[j]["soleira"] + EIXO,),
                      (dns or {}).get(c, 125) / 2000.0))
    for i in sorted(quedas):
        q = quedas[i]
        c = q["caixa"]
        z = cota[c]["soleira"] + EIXO
        r.append((i, q["ponto"] + (z + regras.INCLINACAO * distancia(
            q["ponto"], pontos[c]),), pontos[c] + (z,),
                  q.get("dn_pe", q["dn"]) / 2000.0))
    return r


def conflitos(segs, tubos, pares=None):
    """[(nome, n.º do tubo doméstico)] que se tocam."""
    r = []
    for n, (nome, a, b, raio) in enumerate(segs):
        for m in (range(len(tubos)) if pares is None else pares[n]):
            c, d, rd = tubos[m]
            if dist_segs3(a, b, c, d) < raio + rd + FOLGA_TUBOS:
                r.append((nome, m))
    return r


def cota_no_cruzamento(a, b, c, d):
    """(z em ab, z em cd) onde se cruzam em planta, ou None."""
    r = (b[0] - a[0], b[1] - a[1])
    s = (d[0] - c[0], d[1] - c[1])
    det = r[0] * s[1] - r[1] * s[0]
    if abs(det) < 1e-9:
        return None
    w = (c[0] - a[0], c[1] - a[1])
    t = (w[0] * s[1] - w[1] * s[0]) / det
    u = (w[0] * r[1] - w[1] * r[0]) / det
    if not (0 <= t <= 1 and 0 <= u <= 1):
        return None
    return a[2] + t * (b[2] - a[2]), c[2] + u * (d[2] - c[2])


def trocados(segs, tubos, lado, pares=None):
    """[(nome, n.º do tubo)] dos que se cruzam do lado errado."""
    r = []
    for n, (nome, a, b, raio) in enumerate(segs):
        for m in (range(len(tubos)) if pares is None else pares[n]):
            z = cota_no_cruzamento(a, b, tubos[m][0], tubos[m][1])
            if z is not None and (z[0] - z[1]) * lado < 0:
                r.append((nome, m))
    return r


def acertar_cotas(pontos, tampas, pai, ordem, soleira_raiz, quedas, minimos,
                  tubos, lado=ACIMA, dns=None):
    """
    Escolhe a inclinação de cada coletor, de 1 a 4%: primeiro para não bater
    na outra rede, depois para lhe passar do lado certo (lado) e, por fim,
    para ficar o mais perto possível dos 2%.
    """
    quais = [i for i in INCLINACOES if lado == ACIMA or i >= MIN_DOMESTICO]
    inc = dict([(c, regras.INCLINACAO) for c in pai if pai[c] is not None])
    base = cotas(pontos, tampas, pai, ordem, soleira_raiz, inc, minimos)[0]
    segs = segmentos(pontos, pai, base, quedas, dns)
    pares = [[m for m, (c, d, rd) in enumerate(tubos)
              if rpae_esgotos._dist_segs(a[:2], b[:2], c[:2], d[:2])
              < raio + rd + 0.10] for nome, a, b, raio in segs]

    def avaliar(i):
        k, falta = cotas(pontos, tampas, pai, ordem, soleira_raiz, i, minimos)
        s = segmentos(pontos, pai, k, quedas, dns)
        n = (len(conflitos(s, tubos, pares))
             + 0.3 * len(trocados(s, tubos, lado, pares)))
        fora = sum([abs(k[c]["inclinacao"] - regras.INCLINACAO) for c in i])
        demais = sum([max(0.0, k[c]["inclinacao"] - regras.INCLINACAO_MAX)
                      for c in i])
        return (1000.0 * max(falta, 0.0) + 100.0 * n + 1000.0 * demais
                + 10.0 * fora + sum([k[c]["altura"] for c in k]) * 0.1
                # Acima de 1 m a caixa passa a ser redonda e maior
                + 0.3 * len([c for c in i if k[c]["altura"] > 1.001]))

    atual = avaliar(inc)
    for volta in range(3):
        antes = atual
        # Todos com a mesma inclinação, para sair de um beco
        if volta == 0:
            for i in quais:
                t = dict([(c, i) for c in inc])
                v = avaliar(t)
                if v < atual - 1e-9:
                    inc, atual = t, v
        for c in [x for x in ordem if x in inc]:
            for i in quais:
                t = dict(inc)
                t[c] = i
                v = avaliar(t)
                if v < atual - 1e-9:
                    inc, atual = t, v
        if atual > antes - 1e-9:
            break
    k, falta = cotas(pontos, tampas, pai, ordem, soleira_raiz, inc, minimos)
    return k, falta


def escolher_cotas(pontos, tampas, pai, ordem, soleira_raiz, quedas, minimos,
                   tubos, lado=ACIMA, sobe=ABAIXAR_MAX, desce=ABAIXAR_MAX,
                   dns=None):
    """
    Também acerta a última caixa: desce o preciso para a rede caber e, se
    houver outra rede, sobe ou desce até não lhe bater e, sempre que possível,
    passar do lado certo. Devolve dict(cotas, mudou, falta, conflitos,
    trocados, para_passar); mudou positivo é mais funda.
    """
    def com(mais):
        k, falta = acertar_cotas(pontos, tampas, pai, ordem,
                                 soleira_raiz - mais, quedas, minimos, tubos,
                                 lado, dns)
        s = segmentos(pontos, pai, k, quedas, dns)
        return {"cotas": k, "falta": falta, "mudou": mais,
                "conflitos": conflitos(s, tubos),
                "trocados": trocados(s, tubos, lado), "para_passar": 0.0}

    r = com(0.0)
    for volta in range(6):
        if r["falta"] < 0.001:
            break
        r = com(r["mudou"] + math.ceil(r["falta"] / PASSO - 1e-6) * PASSO)
    if r["falta"] > 0.001 or not (r["conflitos"] or r["trocados"]):
        return r
    base = r["mudou"]

    def nota(x):
        return (len(x["conflitos"]), len(x["trocados"]),
                round(abs(x["mudou"] - base), 3))

    feitos = set([0])
    n_sobe, n_desce = int(sobe / PASSO + 1e-6), int(desce / PASSO + 1e-6)
    for passo in (4, 2, 1):
        m = int(round((r["mudou"] - base) / PASSO))
        grosso = (range(-n_sobe, n_desce + 1, passo) if passo == 4
                  else (m - passo, m + passo))
        grosso = [n for n in grosso if -n_sobe <= n <= n_desce]
        for n in sorted(grosso, key=abs):
            if n in feitos:
                continue
            feitos.add(n)
            x = com(base + n * PASSO)
            if x["falta"] < 0.001 and nota(x) < nota(r):
                x["para_passar"] = n * PASSO
                r = x
            if not (r["conflitos"] or r["trocados"]) and passo == 4:
                break
    return r


# ============================================================
# REDE
# ============================================================

def dimensionar(pai, ordem, cota, quedas, cheia, saida_i=None):
    """({caixa: l/min}, {caixa: DN}) do coletor que sai de cada caixa."""
    q = dict([(c, 0.0) for c in pai])
    for x in quedas.values():
        q[x["caixa"]] += x["q"]
    dn = dict([(c, max([regras.DN_MIN_COLETOR] + [
        x.get("dn_pe", x["dn"]) for x in quedas.values()
        if x["caixa"] == c])) for c in pai])
    for c in reversed(ordem):
        i = cota[c]["inclinacao"]
        if i is None:
            i = saida_i or regras.INCLINACAO
        if q[c] > 0:
            dn[c] = max(dn[c], rpae.d_pvc(regras.d_cal(q[c], i, cheia),
                                          "colector"))
        j = pai[c]
        if j is not None:
            q[j] += q[c]
            dn[j] = max(dn[j], dn[c])
    return q, dn


def dn_queda(q, limite, minimo=regras.DN_MIN_TQ):
    """O menor DN em que a água na caleira não passa do limite."""
    for dn in [90, 110, 125, 160]:
        if dn >= minimo and regras.altura_agua(
                q, rpae_esgotos.D_INTERIOR[dn]) <= limite:
            return dn
    return 160


def dn_pe(q, dn, comprimento, cheia=False):
    """
    DN do pé, do tubo de queda à caixa. Com mais de 10 x DN conta como
    coletor, com o mínimo do regulamento, e nunca é menor do que o tubo.
    """
    if comprimento <= regras.DIAMETROS_PE * dn / 1000.0:
        return dn
    return max(dn, regras.DN_MIN_PE,
               rpae.d_pvc(regras.d_cal(q, regras.INCLINACAO, cheia)))


def tracar(fixas, raiz, saida_raiz, tampa_de, altura_raiz, quedas, terreno,
           piso0, cheia=False, prefixo="", saida_i=None):
    """
    O traçado de _tentar. Se ficar abaixo da outra rede nalgum cruzamento,
    tenta também com percursos mais curtos, que gastam menos altura, e fica
    com o melhor.
    """
    def uma(maior):
        minhas = dict([(i, dict(quedas[i])) for i in quedas])
        return _tentar(fixas, raiz, saida_raiz, tampa_de, altura_raiz, minhas,
                       terreno, piso0, cheia, prefixo, saida_i, maior)

    def nota(r):
        return (0.5 * sum([terreno.lado_errado(
                    r["pontos"][c], r["pontos"][r["pai"][c]])
                    for c in r["pai"] if r["pai"][c] is not None])
                + 100.0 * (len(r["conflitos"]) + len(r["contra_caixas"])
                         + (r["falta"] > 0.001))
                + 3.0 * len(r["trocados"])
                + 0.5 * sum([max(0.0, distancia(q["ponto"], r["pontos"][
                    q["caixa"]]) - proposta.CAIXA_PEQUENA - LIMITE_PE)
                    for q in r["quedas"].values()])
                + sum([q["sob"] for q in r["quedas"].values()]))

    r = uma(None)
    longe = {}
    for c in r["ordem"]:
        j = r["pai"][c]
        longe[c] = 0.0 if j is None else longe[j] + r["cotas"][c][
            "comprimento"]
    for k in (0.9, 0.8, 0.7, 0.6):
        if not (r["trocados"] or r["conflitos"]):
            break
        x = uma(k * max(longe.values()))
        if nota(x) < nota(r):
            r = x
    return r


def _tentar(fixas, raiz, saida_raiz, tampa_de, altura_raiz, quedas, terreno,
            piso0, cheia, prefixo, saida_i, maior):
    """
    Uma rede, até à caixa raiz. maior: o percurso mais longo, ou None.
    fixas: {id: (x, y)} já no modelo, com a raiz; quedas: {id: dict(ponto,
    q, dn)}; tampa_de(id, ponto): cota da tampa.
    Devolve dict com pontos, pai, ordem, saidas, tampas, cotas, q, dn e as
    quedas com a sua caixa.
    """
    r = {"raiz": raiz, "mudou": 0.0}
    if quedas:
        alcance = ((piso0 - ALTURA_MIN) - (tampa_de(raiz, fixas[raiz])
                   - altura_raiz)) / (regras.INCLINACAO * 1.1)
        pontos = proposta.propor_caixas(
            fixas, raiz, saida_raiz,
            [(q["ponto"], LIMITE_PE) for q in quedas.values()], [], terreno,
            maior or max(alcance, 1.0))
    else:
        pontos = dict(fixas)
    nomes = dict([(c, c if c in fixas else prefixo + c) for c in pontos])
    pontos = dict([(nomes[c], pontos[c]) for c in pontos])
    pai, ordem, saidas, custo = proposta.ligar(pontos, raiz, saida_raiz,
                                               terreno)
    tampas = dict([(c, tampa_de(c, pontos[c])) for c in pontos])
    minimos = {}
    for q in quedas.values():
        c = q["caixa"] = terreno.destino(q["ponto"], LIMITE_PE, pontos,
                                         saidas)[1]
        q["sob"] = terreno.por_baixo(q["ponto"], pontos[c])
        q["dn_pe"] = dn_pe(q["q"], q["dn"], distancia(
            q["ponto"], pontos[c]) - proposta.CAIXA_PEQUENA, cheia)
        if q["sob"] > 0.6:
            # O pé vai por baixo da laje: a caixa tem de ser funda
            z = (piso0 - LAJE - SOB_LAJE - q["dn_pe"] / 2000.0
                 - regras.INCLINACAO * distancia(q["ponto"], pontos[c]))
            minimos[c] = max(minimos.get(c, ALTURA_MIN),
                             math.ceil((tampas[c] - z + EIXO) / PASSO - 1e-6)
                             * PASSO)
    x = escolher_cotas(
        pontos, tampas, pai, ordem, tampas[raiz] - altura_raiz, quedas,
        minimos, terreno.tubos, ACIMA,
        max(altura_raiz - ALTURA_MIN_FINAL, 0.0))
    cota = x["cotas"]
    r.update(x)
    q, dn = dimensionar(pai, ordem, cota, quedas, cheia, saida_i)
    caixas = []
    for c in pai:
        if pai[c] is not None and terreno.caixas_no_caminho(
                pontos[c], pontos[pai[c]]):
            caixas.append(c)
    for i in quedas:
        if terreno.caixas_no_caminho(quedas[i]["ponto"],
                                     pontos[quedas[i]["caixa"]]):
            caixas.append(i)
    r.update({"pontos": pontos, "pai": pai, "ordem": ordem,
              "saidas": saidas, "tampas": tampas, "cotas": cota, "q": q,
              "dn": dn, "quedas": quedas, "contra_caixas": caixas})
    # Com os DN certos
    s = segmentos(pontos, pai, cota, quedas, dn)
    r["conflitos"] = conflitos(s, terreno.tubos)
    return r
