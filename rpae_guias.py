# -*- coding: utf-8 -*-
""" Guias de RNI: o projetista desenha por onde o ramal passa e o botão 1
monta-o. Só contas em planta, sem dependência do Revit. Metros.
"""

import math

import rpae_esgotos as regras

LONGE = 3.0              # da guia ao aparelho, e da ponta ao tubo de queda
ACERTO = 0.30            # quanto se desloca o último troço para acertar
ENTRE_PONTAS = 0.30      # pontas de troços seguidos (a curva ocupa espaço)
ANGULO = 5.0             # tolerância às curvas de 45° e 90°


class GuiaInvalida(Exception):
    pass


def _lado(a, b):
    """(vetor unitário de a para b, comprimento)."""
    n = regras.distancia(a, b)
    return ((b[0] - a[0]) / n, (b[1] - a[1]) / n), n


def _viragem(a, b, c):
    """Mudança de direção em b, em graus."""
    u, v = _lado(a, b)[0], _lado(b, c)[0]
    return math.degrees(math.acos(max(-1.0, min(
        1.0, u[0] * v[0] + u[1] * v[1]))))


def _cruzam(a, b, c, d):
    """Onde se encontram os eixos de dois troços; None se paralelos."""
    (ux, uy), n = _lado(a, b)
    (vx, vy), m = _lado(c, d)
    det = ux * vy - uy * vx
    if abs(det) < 0.05:
        return None
    t = ((c[0] - a[0]) * vy - (c[1] - a[1]) * vx) / det
    return (a[0] + ux * t, a[1] + uy * t)


def juntar(trocos):
    """
    Os troços [(a, b)] de uma guia, por qualquer ordem, numa só linha com
    os vértices nos cantos.
    """
    validos = [t for t in trocos if regras.distancia(*t) > 0.03]
    if not validos:
        raise GuiaInvalida("não tem nenhum troço horizontal")

    def seguir(n, virar):
        """A linha a começar nesta ponta: (soma dos intervalos, troços)."""
        faltam = list(validos)
        t = faltam.pop(n)
        r, total = [(t[1], t[0]) if virar else t], 0.0
        while faltam:
            dist, k, v = min([(regras.distancia(r[-1][1], t[v]), k, v)
                              for k, t in enumerate(faltam) for v in (0, 1)])
            if dist > ENTRE_PONTAS:
                return None
            total += dist
            t = faltam.pop(k)
            r.append((t[1], t[0]) if v else t)
        return total, r

    # Com troços curtos, qualquer ponta parece a seguinte: fica a ordem com
    # menos intervalos
    linhas = [seguir(n, v) for n in range(len(validos)) for v in (0, 1)]
    linhas = [x for x in linhas if x]
    if not linhas:
        raise GuiaInvalida("tem ramificações ou troços soltos: desenhar uma "
                           "só linha, sem os ramais dos aparelhos")
    linha = min(linhas, key=lambda x: round(x[0], 4))[1]
    if len(linha) > 2 and regras.distancia(
            linha[0][0], linha[-1][1]) < ENTRE_PONTAS / 2:
        raise GuiaInvalida("fecha-se sobre si própria")

    r = [linha[0][0]]
    for (a, b), (c, d) in zip(linha[:-1], linha[1:]):
        meio = ((b[0] + c[0]) / 2, (b[1] + c[1]) / 2)
        x = _cruzam(a, b, c, d)
        r.append(x if x and regras.distancia(x, meio) < ENTRE_PONTAS
                 else meio)
    r.append(linha[-1][1])
    return limpar(r)


def limpar(linha):
    """Tira os pontos a meio de um troço reto e os repetidos."""
    r = [linha[0]]
    for p in linha[1:]:
        if regras.distancia(p, r[-1]) > 0.02:
            r.append(p)
    n = 1
    while n < len(r) - 1:
        if _viragem(r[n - 1], r[n], r[n + 1]) < 1.5:
            r.pop(n)
        else:
            n += 1
    return r


def conferir(linha):
    """Só há peças para 45° e 90°."""
    for a, b, c in zip(linha[:-2], linha[1:-1], linha[2:]):
        v = _viragem(a, b, c)
        if min(abs(v - 45), abs(v - 90)) > ANGULO:
            raise GuiaInvalida("tem um canto de {:.0f}° e só há peças para "
                               "45° e 90°".format(v))


def ate_queda(linha, q, reto45, reto90):
    """
    A guia, já virada para jusante, até ao tubo de queda q.
    reto45, reto90: o que o último troço precisa de ter a direito, depois
    de um canto de 45° ou de 90°.
    """
    linha = list(linha)
    a, b = linha[-2], linha[-1]
    u = _lado(a, b)[0]
    s = (q[0] - a[0]) * u[0] + (q[1] - a[1]) * u[1]
    h = -(q[0] - a[0]) * u[1] + (q[1] - a[1]) * u[0]
    opcoes = []

    if abs(h) <= ACERTO and s > 0.25:
        # Desloca-se o último troço até ficar no eixo do tubo de queda
        novo = (a[0] - u[1] * h, a[1] + u[0] * h)
        if len(linha) > 2:
            novo = _cruzam(linha[-3], a, novo, q) if abs(h) > 1e-6 else a
        if novo:
            opcoes.append(linha[:-2] + [novo, q])
    if abs(h) > 0.02:
        for m in (s - abs(h), s):
            canto = (a[0] + u[0] * m, a[1] + u[1] * m)
            if m > 0.25:
                opcoes.append(linha[:-1] + [canto, q])

    for r in opcoes:
        r = limpar(r)
        if len(r) > 2 and regras.distancia(r[-3], r[-2]) < 0.25:
            continue
        canto = _viragem(*r[-3:]) if len(r) > 2 else 0
        if canto > 90 + ANGULO:
            continue
        if regras.distancia(r[-2], q) >= (reto90 if canto > 60 else reto45):
            conferir(r)
            return r
    raise GuiaInvalida(
        "a ponta não consegue chegar ao tubo de queda: precisa de pelo menos "
        "{:.2f} m a direito até ele".format(reto45))


def endireitar(linha):
    """A curva não aceita mais de 90°: recua um pouco o canto."""
    r = list(linha)
    for n in range(len(r) - 2, 0, -1):
        a, b, c = r[n - 1], r[n], r[n + 1]
        u, ab = _lado(a, b)
        bc = regras.distancia(b, c)
        frente = (c[0] - b[0]) * u[0] + (c[1] - b[1]) * u[1]
        recuo = 0.01 * bc - frente
        if frente < 0 and recuo < ab / 2:
            r[n] = (b[0] - u[0] * recuo, b[1] - u[1] * recuo)
    return r


def dist_linha(p, linha):
    return min([regras._dist_ponto_seg(p, a, b)
                for a, b in regras._segmentos(linha)])


def nas_paredes(linha, paredes):
    """
    As paredes [(a, b, espessura)] por onde a guia corre ao comprido; []
    se algum troço for por fora delas.
    """
    r = []
    for a, b in regras._segmentos(linha):
        seus = [w for w in paredes
                if regras._dist_ponto_seg(a, w[0], w[1]) < w[2] / 2 + 0.05
                and regras._dist_ponto_seg(b, w[0], w[1]) < w[2] / 2 + 0.05
                and abs(math.sin(math.radians(_viragem(
                    (0, 0), _lado(a, b)[0], (
                        _lado(a, b)[0][0] + _lado(w[0], w[1])[0][0],
                        _lado(a, b)[0][1] + _lado(w[0], w[1])[0][1]))))) < 0.1]
        if not seus and regras.distancia(a, b) > 0.35:
            return []
        r += seus
    return r


# ============================================================
# LIGAR OS APARELHOS
# ============================================================

def _caminhos(s, h, minimo, alvos):
    """Os de _entradas e mais dois, para quem está fora do comprimento."""
    r = regras._entradas(s, h, 0.0, minimo, alvos)
    sinal, dh = 1.0 if h > 0 else -1.0, abs(h)
    if dh >= minimo:
        for x in alvos:
            p = s - dh - x
            if p > 0.12:
                r.append([(s, h), (s - p, h), (x, 0.0)])
    if dh < minimo + 0.12:
        # Encostado à guia: afasta-se e volta, sempre a 45°
        for lado in (sinal, -sinal):
            for d in (0.18, 0.30):
                fora = h + lado * d
                if abs(fora) >= minimo:
                    r.append([(s, h), (s - d, fora), (s - d - 0.18, fora),
                              (s - d - 0.18 - abs(fora), 0.0)])
    return r


def ramal(pontos, guia, obstaculos=(), fim_min=regras.ATE_TQ):
    """
    Liga os aparelhos {id: (x, y)} à guia, a entrar a 45° no sentido do
    escoamento. O ramal começa no aparelho mais a montante: a guia é
    encurtada ou prolongada até ele.
    fim_min: distância mínima da última junção ao tubo de queda.
    Devolve o mesmo que regras.tracar_ramal.
    """
    trocos, resto = [], 0.0
    for a, b in reversed(regras._segmentos(guia)):
        u, n = _lado(b, a)
        ultimo, primeiro = not trocos, a == guia[0]
        trocos.append({
            "b": b, "u": u, "resto": resto,
            "lo": fim_min if ultimo else regras.ENTRE_PECAS,
            "hi": n + LONGE if primeiro else n - regras.ENTRE_PECAS})
        resto += n
    destino = guia[-1]
    folga = regras.ENTRE_PECAS + 0.01

    def escolher(i, individuais, entrada):
        melhor = None
        for t in trocos:
            u, b = t["u"], t["b"]
            dx, dy = pontos[i][0] - b[0], pontos[i][1] - b[1]
            s, h = dx * u[0] + dy * u[1], -dx * u[1] + dy * u[0]
            alvos = [t["lo"] + 0.01, t["hi"] - 0.01]
            alvos += [m - t["resto"] + k for m in entrada.values()
                      for k in (folga, -folga)]
            alvos = [x for x in alvos if t["lo"] <= x <= t["hi"]]
            for minimo in (regras.TROCO_45, 0.1):
                achou = False
                for o in _caminhos(s, h, minimo, alvos):
                    x = o[-1][0]
                    if not t["lo"] - 1e-9 <= x <= t["hi"] + 1e-9:
                        continue
                    achou = True
                    m = t["resto"] + x
                    xy = [(b[0] + u[0] * p - u[1] * q,
                           b[1] + u[1] * p + u[0] * q) for p, q in o]
                    n = (regras.conflitos(xy, individuais.values(),
                                          xy[-1], 0.15)
                         + regras.CRUZAR[0] * regras.conflitos(
                             xy, obstaculos, destino, regras.PERTO_TQ))
                    # À mesma altura, não pode atravessar a própria guia
                    na_guia = regras.conflitos(xy, [guia], xy[-1], 0.25)
                    retos = regras._segmentos(o)
                    recuo = max([0.0] + [q[0] - p[0] for p, q in retos])
                    v = (regras.comprimento(xy) + 2.0 * n + 5.0 * na_guia
                         + 10.0 * regras.na_parede(xy)
                         + 30.0 * regras.fora_da_casa(xy)
                         + 20.0 * len([1 for y in entrada.values()
                                       if abs(y - m) < regras.ENTRE_PECAS])
                         + regras.CUSTO_CURVA * max(len(retos) - 1, 0)
                         + (regras.CUSTO_RECUO + 2.0 * recuo
                            if recuo > 0.02 else 0.0))
                    # A direito para baixo, só o primeiro do ramal
                    if len(o) == 2 and entrada and m < max(entrada.values()):
                        v += 50.0
                    if melhor is None or v < melhor[0] - 1e-9:
                        melhor = (v, xy, m, n)
                if achou:
                    break
        if melhor is None:
            raise GuiaInvalida("não há maneira de entrar a 45° a partir "
                               "do aparelho id {}".format(i))
        return melhor

    melhores = None
    perto = sorted(pontos, key=lambda i: (dist_linha(pontos[i], guia), i))
    longe = sorted(pontos, key=lambda i: (
        -regras.distancia(pontos[i], destino), i))
    for ordem in (perto, longe, longe[::-1]):
        escolha = {}
        for volta in range(4):
            mudou = False
            for i in ordem:
                velho = escolha.pop(i, None)
                novo = escolher(
                    i, dict([(k, escolha[k][1]) for k in escolha]),
                    dict([(k, escolha[k][2]) for k in escolha]))
                mudou = mudou or velho is None or novo[1] != velho[1]
                escolha[i] = novo
            if not mudou:
                break
        total = sum([e[0] for e in escolha.values()])
        if melhores is None or total < melhores[0] - 1e-9:
            melhores = (total, escolha)

    escolha = melhores[1]
    ordem = sorted(escolha, key=lambda i: -escolha[i][2])
    cantos = [(t["resto"], t["b"]) for t in trocos]
    r = []
    for n, i in enumerate(ordem):
        ate = escolha[ordem[n + 1]][2] if n + 1 < len(ordem) else 0.0
        linha = [escolha[i][1][-1]]
        linha += [p for m, p in reversed(cantos)
                  if ate + 1e-6 < m < escolha[i][2] - 1e-6]
        linha.append(escolha[ordem[n + 1]][1][-1] if n + 1 < len(ordem)
                     else destino)
        r.append({"linha": linha, "ids": ordem[:n + 1]})

    return {"custo": melhores[0], "angulos": 0, "trocos": r,
            "conflitos": sum([e[3] for e in escolha.values()])
            + sum([regras.conflitos(t["linha"], obstaculos, destino,
                                    regras.PERTO_TQ) for t in r]),
            "individuais": dict([(i, escolha[i][1]) for i in escolha])}


def cruzamentos(a, b):
    """
    Onde duas redes de segmentos 3D se cruzam em planta:
    [distância na vertical entre eixos].
    """
    r = []
    for p, q in a:
        for c, d in b:
            if regras._dist_segs(p[:2], q[:2], c[:2], d[:2]) > 0:
                continue
            x = _cruzam(p, q, c, d) if min(
                regras.distancia(p, q), regras.distancia(c, d)) > 0.01 \
                else None
            if x is None:
                continue
            z = []
            for m, n in ((p, q), (c, d)):
                k = regras.distancia(m, x) / regras.distancia(m, n)
                z.append(m[2] + (n[2] - m[2]) * k)
            r.append(abs(z[0] - z[1]))
    return r
