# -*- coding: utf-8 -*-
""" Deteção de níveis, paredes, vãos, pavimentos e tetos numa nuvem de pontos.

Python puro, sem Revit nem numpy, para poder ser testado fora do Revit.
Tudo em metros. Os pontos chegam por uma função:

    ler(origem, angulo, comp, larg, z0, z1, dist) -> [(x, y, z), ...]

que devolve os pontos dentro de um paralelepípedo: canto "origem" (x, y),
lados "comp" e "larg" rodados de "angulo", entre as cotas z0 e z1, com um
afastamento médio "dist" entre pontos.
"""

from __future__ import division

import math

# ---------------------------------------------------------------- Critérios
PE_DIREITO_MIN = 1.90       # abaixo disto não é um piso
AREA_MIN_PLANO = 3.0        # m2, para um plano horizontal contar
PAREDE_MIN = 0.07           # espessura
PAREDE_MAX = 0.60
FACE_MIN = 0.50             # comprimento mínimo de uma face de parede
FALHA_FACE = 0.35           # falha que se tapa numa face (sombra, parede em T)
JUNTAR = 0.60               # falha que se tapa entre paredes alinhadas
ALTURA_LIMPA = 2.15         # acima das portas e da maior parte dos móveis
PORTA_LARG = (0.55, 3.00)
PORTA_ALT_MIN = 1.80
JANELA_LARG = (0.30, 5.00)
JANELA_ALT_MIN = 0.30
SALA_MIN = 1.0              # m2

CEL_D, CEL_S = 0.02, 0.05   # malha das faces: atravessada, ao longo
CEL_V = 0.05                # malha do alçado de cada parede
CEL_P = 0.05                # malha da planta


def mediana(v):
    v = sorted(v)
    n = len(v)
    return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2


def chao(x):
    return int(math.floor(x))


def local(p, t):
    """Para o referencial rodado de t."""
    c, s = math.cos(t), math.sin(t)
    return (p[0] * c + p[1] * s, -p[0] * s + p[1] * c)


def mundo(p, t):
    return local(p, -t)


# ------------------------------------------------------------------ Níveis
def niveis(pontos):
    """
    Planos horizontais. Devolve (pisos, ignorados):
    pisos: [dict(z, teto, area)], de baixo para cima; teto None se não
    houver teto por cima (cobertura ou terreno).
    """
    cel, dz = 0.20, 0.02
    colunas, fino = {}, {}
    for x, y, z in pontos:
        k = (chao(x / cel), chao(y / cel))
        colunas.setdefault(k, set()).add(chao(z / dz))
        q = chao(z / 0.005)
        fino[q] = fino.get(q, 0) + 1

    # As colunas das paredes têm pontos a todas as alturas: não contam
    limpas = dict([(k, v) for k, v in colunas.items() if len(v) <= 40])
    area = {}
    for v in limpas.values():
        for b in v:
            for n in (b, b + 1):            # junta duas faixas seguidas
                if n == b or b not in v or (b + 1) not in v:
                    area[n] = area.get(n, 0) + 1
    if not area:
        return [], []
    fundo = mediana(list(area.values()))
    maior = max(area.values()) - fundo
    minimo = max(AREA_MIN_PLANO / cel ** 2, 0.10 * maior)
    planos = []
    for b in sorted(area, key=lambda n: -area[n]):
        if area[b] - fundo < minimo:
            break
        if not [p for p in planos if abs(p["b"] - b) * dz < 0.10]:
            # Cota: mediana dos pontos à volta do pico
            c = b * dz
            faixa = [(q, fino.get(q, 0)) for q in
                     range(chao((c - 0.03) / 0.005), chao((c + 0.03) / 0.005))]
            soma, meio, z = sum([n for q, n in faixa]) / 2.0, 0, c
            for q, n in faixa:
                meio += n
                if meio >= soma:
                    z = (q + 0.5) * 0.005
                    break
            planos.append({"b": b, "z": z, "area": 0.0, "piso": 0, "teto": 0,
                           "coberto": 0})
    planos.sort(key=lambda p: p["z"])

    for v in limpas.values():
        ha = [p for p in planos
              if [1 for n in (-2, -1, 0, 1) if p["b"] + n in v]]
        for i, p in enumerate(ha):
            cima = ha[i + 1]["z"] - p["z"] if i + 1 < len(ha) else None
            baixo = p["z"] - ha[i - 1]["z"] if i else None
            p["area"] += cel ** 2
            if baixo is not None and baixo >= PE_DIREITO_MIN and (
                    cima is None or cima < 1.2):
                p["teto"] += 1
            elif cima is None or cima >= PE_DIREITO_MIN:
                p["piso"] += 1
                p["coberto"] += cima is not None

    pisos, tetos, fora = [], [], []
    for p in planos:
        (pisos if p["piso"] >= p["teto"] and p["piso"] else tetos).append(p)
    # Mesas, bancadas e degraus: perto de um piso com mais área coberta
    peso = lambda p: p["coberto"] + 0.1 * p["piso"]
    bons = []
    for p in sorted(pisos, key=peso, reverse=True):
        if [q for q in bons if abs(q["z"] - p["z"]) < 1.5]:
            fora.append(p)
        else:
            bons.append(p)
    bons.sort(key=lambda p: p["z"])
    r = []
    for i, p in enumerate(bons):
        lim = bons[i + 1]["z"] if i + 1 < len(bons) else p["z"] + 6.0
        t = [q for q in tetos if p["z"] + PE_DIREITO_MIN <= q["z"] < lim]
        t = max(t, key=lambda q: q["area"])["z"] if t else None
        r.append({"z": p["z"], "teto": t, "area": p["area"]})
    return r, [(p["z"], p["area"]) for p in fora]


# ----------------------------------------------------------------- Direção
def direcao(pontos):
    """Ângulo (0 a 90º) em que as paredes ficam mais alinhadas."""
    passo = max(1, len(pontos) // 8000)
    amostra = pontos[::passo]

    def nota(t, cel):
        c, s = math.cos(t), math.sin(t)
        a, b = {}, {}
        for p in amostra:
            k = chao((p[0] * c + p[1] * s) / cel)
            a[k] = a.get(k, 0) + 1
            k = chao((-p[0] * s + p[1] * c) / cel)
            b[k] = b.get(k, 0) + 1
        return sum([v * v for v in a.values()] + [v * v for v in b.values()])

    t = 0.0
    for alcance, passo_g, cel in ((45.0, 1.0, 0.10), (1.0, 0.1, 0.03),
                                  (0.1, 0.02, 0.02)):
        n = int(round(alcance / passo_g))
        t = max([t + math.radians(k * passo_g) for k in range(-n, n + 1)],
                key=lambda a: nota(a, cel))
    return t % (math.pi / 2)


def so_verticais(pontos):
    """
    Tira do corte tetos falsos, tampos e padieiras: numa parede, cada
    célula da planta tem pontos a várias alturas.
    """
    for cel in (0.05, 0.10):            # nuvem pouco densa: células maiores
        col = {}
        for p in pontos:
            col.setdefault((chao(p[0] / cel), chao(p[1] / cel)),
                           []).append(p)
        if not col or mediana([len(v) for v in col.values()]) >= 12:
            break
    r = []
    for v in col.values():
        if len(set([chao(p[2] / 0.04) for p in v])) >= 4:
            r += v
    return r


def afinar(pontos, t):
    """Acerta o ângulo pela inclinação das faces mais compridas."""
    q = [local(p, t) for p in pontos]
    soma, peso = 0.0, 0.0
    for eixo in (0, 1):
        sd = [(p[eixo], p[1 - eixo]) for p in q]
        for d, s0, s1 in sorted(faces(sd), key=lambda f: f[1] - f[2])[:6]:
            if s1 - s0 < 2.0:
                continue
            v = [p for p in sd if s0 <= p[0] <= s1 and abs(p[1] - d) < 0.02]
            n = float(len(v))
            ms, md = sum([p[0] for p in v]) / n, sum([p[1] for p in v]) / n
            a = sum([(p[0] - ms) ** 2 for p in v])
            b = sum([(p[0] - ms) * (p[1] - md) for p in v])
            soma += (b if eixo == 0 else -b)
            peso += a
    t = t + soma / peso if peso else t
    reto = round(t / (math.pi / 2)) * math.pi / 2
    return reto if abs(t - reto) < math.radians(0.1) else t


# ------------------------------------------------------------------- Faces
def corridas(celulas, falha):
    """[(primeira, última, quantas)] de células seguidas."""
    r = []
    for c in sorted(celulas):
        if r and c - r[-1][1] <= falha:
            r[-1] = (r[-1][0], c, r[-1][2] + 1)
        else:
            r.append((c, c, 1))
    return r


def faces(sd):
    """Linhas d = constante numa lista de (s, d). [(d, s0, s1)]"""
    malha = {}
    for s, d in sd:
        x = malha.setdefault(chao(d / CEL_D), {}).setdefault(
            chao(s / CEL_S), [0, 0.0])
        x[0] += 1
        x[1] += d
    cand = []
    for l in malha:
        a, b = malha[l], malha.get(l + 1, {})
        soma = {}
        for m in (a, b):
            for c in m:
                q = soma.setdefault(c, [0, 0.0])
                q[0] += m[c][0]
                q[1] += m[c][1]
        boas = [c for c in soma if soma[c][0] >= 3]
        for c0, c1, n in corridas(boas, int(FALHA_FACE / CEL_S) + 1):
            if (c1 - c0 + 1) * CEL_S < FACE_MIN or n < 0.65 * (c1 - c0 + 1):
                continue
            uso = [soma[c] for c in boas if c0 <= c <= c1]
            peso = sum([u[0] for u in uso])
            cand.append((peso, l, c0, c1, sum([u[1] for u in uso]) / peso))
    cand.sort(reverse=True)
    r, tomadas = [], set()
    for peso, l, c0, c1, d in cand:
        livres = [c for c in range(c0, c1 + 1) if (l, c) not in tomadas]
        if len(livres) < 0.6 * (c1 - c0 + 1):
            continue
        # A ponta pode já ser de outra face da mesma linha
        c0, c1 = min(livres), max(livres)
        if (c1 - c0 + 1) * CEL_S < FACE_MIN:
            continue
        for c in range(c0 - 1, c1 + 2):
            for n in range(-2, 4):
                tomadas.add((l + n, c))
        r.append((d, c0 * CEL_S, (c1 + 1) * CEL_S))
    return r


def tirar(intervalo, usados):
    """O que sobra do intervalo depois de tirar os usados."""
    r = [intervalo]
    for u0, u1 in usados:
        n = []
        for a, b in r:
            if u1 <= a or u0 >= b:
                n.append((a, b))
                continue
            if u0 > a:
                n.append((a, u0))
            if u1 < b:
                n.append((u1, b))
        r = n
    return r


# --------------------------------------------------------- Mapa dos tetos
def mapa_teto(pontos, cel=0.10):
    """
    {(i, j): cota} das células com teto: muitos pontos à mesma cota, no
    topo, e poucos por baixo (senão é parede ou móvel).
    """
    col = {}
    for x, y, z in pontos:
        col.setdefault((chao(x / cel), chao(y / cel)), []).append(z)
    r = {}
    for k, zs in col.items():
        topo = max(zs)
        alto = [z for z in zs if z > topo - 0.05]
        if len(alto) >= 2 and len(zs) - len(alto) <= len(alto):
            r[k] = mediana(alto)
    # Manchas à mesma cota e com largura: uma padieira não é teto
    bom, por_ver = {}, set(r)
    while por_ver:
        pilha, m = [por_ver.pop()], set()
        while pilha:
            k = pilha.pop()
            m.add(k)
            for v in ((k[0] + 1, k[1]), (k[0] - 1, k[1]),
                      (k[0], k[1] + 1), (k[0], k[1] - 1)):
                if v in por_ver and abs(r[v] - r[k]) < 0.04:
                    por_ver.remove(v)
                    pilha.append(v)
        z = mediana([r[k] for k in m])
        for k in _abrir(_fechar(m, 1), 2):
            bom[k] = r.get(k, z)
    return bom


def com_teto(teto, pts, cel=0.10):
    """Parte dos pontos (x, y) que tem teto por cima."""
    if not pts:
        return 0.0
    return len([1 for p in pts if (chao(p[0] / cel), chao(p[1] / cel))
                in teto]) / float(len(pts))


# ----------------------------------------------------------------- Paredes
def _paredes_direcao(pontos, t, eixo, teto, esp_padrao):
    """
    Paredes ao longo de um eixo (0 ou 1) do referencial rodado de t.
    Devolve (paredes, faces, soltas).
    """
    q = [local(p, t) for p in pontos]
    fs = sorted(faces([(p[eixo], p[1 - eixo]) for p in q]))

    def xy(s, d):
        return mundo((s, d) if eixo == 0 else (d, s), t)

    def linha(d, s0, s1):
        n = max(3, int((s1 - s0) / 0.10))
        return [xy(s0 + (k + 0.5) * (s1 - s0) / n, d) for k in range(n)]

    usados = dict([(i, []) for i in range(len(fs))])
    pares, seg = [], []
    for i, a in enumerate(fs):
        for j in range(i + 1, len(fs)):
            b = fs[j]
            e = b[0] - a[0]
            if PAREDE_MIN <= e <= PAREDE_MAX and (
                    min(a[2], b[2]) - max(a[1], b[1]) >= 0.30):
                pares.append((e, i, j))
    for e, i, j in sorted(pares):
        a, b = fs[i], fs[j]
        for s0, s1 in tirar((max(a[1], b[1]), min(a[2], b[2])),
                            usados[i] + usados[j]):
            if s1 - s0 < 0.30:
                continue
            m = (a[0] + b[0]) / 2
            # Com teto entre as faces é um armário ou uma corete, não parede
            if e >= 0.25 and com_teto(teto, linha(m, s0, s1)) > 0.4:
                continue
            # Um roupeiro encostado também não: no resto do comprimento da
            # parede há sala onde devia estar a espessura
            if e >= 0.25 and max(
                    com_teto(teto, linha(a[0] + 0.20, a[1], a[2])),
                    com_teto(teto, linha(b[0] - 0.20, b[1], b[2]))) > 0.4:
                continue
            usados[i].append((s0, s1))
            usados[j].append((s0, s1))
            seg.append({"d": m, "s0": s0, "s1": s1, "esp": e, "lados": 2,
                        "i": i, "j": j, "face": 0})
    soltas = []
    for i, f in enumerate(fs):
        for s0, s1 in tirar((f[1], f[2]), usados[i]):
            if s1 - s0 < FACE_MIN:
                continue
            menos = com_teto(teto, linha(f[0] - 0.20, s0, s1))
            mais = com_teto(teto, linha(f[0] + 0.20, s0, s1))
            irmas = [g for g in seg if g["lados"] == 2 and i in (g["i"],
                                                                 g["j"])]
            if irmas:                       # mesma face, mesma espessura
                g = max(irmas, key=lambda g: g["s1"] - g["s0"])
                lado, e = (1 if g["i"] == i else -1), g["esp"]
                if (mais if lado > 0 else menos) > 0.4:
                    continue
            elif max(menos, mais) >= 0.5 and min(menos, mais) <= 0.3:
                lado, e = (1 if menos > mais else -1), esp_padrao
            else:
                soltas.append((xy(s0, f[0]), xy(s1, f[0])))
                continue
            seg.append({"d": f[0] + lado * e / 2, "s0": s0, "s1": s1,
                        "esp": e, "lados": 1, "i": i, "j": None,
                        "face": -lado})

    # Juntar troços da mesma parede
    seg.sort(key=lambda g: (g["s0"], g["d"]))
    juntos = []
    for g in seg:
        for h in juntos:
            if (abs(g["d"] - h["d"]) <= 0.03 and abs(g["esp"] - h["esp"])
                    <= 0.03 and g["s0"] - h["s1"] <= JUNTAR):
                a, b = h["s1"] - h["s0"], g["s1"] - g["s0"]
                if g["lados"] == h["lados"]:
                    h["d"] = (h["d"] * a + g["d"] * b) / (a + b)
                    h["esp"] = (h["esp"] * a + g["esp"] * b) / (a + b)
                elif g["lados"] == 2:
                    h.update(d=g["d"], esp=g["esp"], lados=2, face=0)
                h["s1"] = max(h["s1"], g["s1"])
                break
        else:
            juntos.append(dict(g))
    r = []
    for h in juntos:
        if h["s1"] - h["s0"] < FACE_MIN:
            continue
        r.append({"a": xy(h["s0"], h["d"]), "b": xy(h["s1"], h["d"]),
                  "esp": h["esp"], "lados": h["lados"],
                  # sinal do lado da face lida, à esquerda de a->b
                  "face": h["face"] * (1 if eixo == 0 else -1)})
    return r, [(f[0], f[1], f[2]) for f in fs], soltas


def detetar_paredes(pontos, teto, esp_padrao):
    """
    [dict(a, b, esp, lados, face)], ângulo principal e faces soltas.
    a, b: eixo da parede. lados: faces lidas (2, ou 1 com a espessura
    assumida). As paredes oblíquas saem nas voltas seguintes.
    """
    r, soltas, angulos = [], [], []
    resto = [(p[0], p[1]) for p in pontos]
    total = len(resto)
    for volta in range(4):
        if len(resto) < max(500, 0.03 * total):
            break
        t = afinar(resto, direcao(resto))
        novas, tapados = [], []
        for eixo in (0, 1):
            w, fs, s = _paredes_direcao(resto, t, eixo, teto, esp_padrao)
            novas += w
            tapados.append(fs)
            soltas += s
        angulos.append(t)
        if not novas:
            break
        r += novas
        fica = []
        for p in resto:
            q = local(p, t)
            dentro = False
            for eixo in (0, 1):
                s, d = q[eixo], q[1 - eixo]
                for f in tapados[eixo]:
                    if abs(d - f[0]) <= 0.06 and f[1] - .1 <= s <= f[2] + .1:
                        dentro = True
                        break
                if dentro:
                    break
            if not dentro:
                fica.append(p)
        resto = fica
    return r, (angulos[0] if angulos else 0.0), soltas


def _uv(w):
    dx, dy = w["b"][0] - w["a"][0], w["b"][1] - w["a"][1]
    c = math.hypot(dx, dy)
    return (dx / c, dy / c), c


def cruzar(p, u, q, v):
    """Interseção das retas p+u e q+v: (parâmetro em p, parâmetro em q)."""
    det = u[0] * v[1] - u[1] * v[0]
    if abs(det) < 0.05:
        return None
    dx, dy = q[0] - p[0], q[1] - p[1]
    return ((dx * v[1] - dy * v[0]) / det, (dx * u[1] - dy * u[0]) / det)


def fechar_cantos(paredes):
    """Leva as pontas até ao eixo das paredes que cruzam."""
    novas = []
    for w in paredes:
        u, c = _uv(w)
        ini, fim = None, None
        for o in paredes:
            if o is w:
                continue
            v, co = _uv(o)
            x = cruzar(w["a"], u, o["a"], v)
            if x is None:
                continue
            folga = o["esp"] / 2 + 0.30
            if not -(w["esp"] / 2 + 0.30) <= x[1] <= co + w["esp"] / 2 + 0.30:
                continue
            if abs(x[0]) <= folga and (ini is None or abs(x[0]) < abs(ini)):
                ini = x[0]
            if abs(x[0] - c) <= folga and (fim is None or abs(x[0] - c)
                                           < abs(fim - c)):
                fim = x[0]
        ini, fim = ini or 0.0, c if fim is None else fim
        n = dict(w)
        n["a0"], n["b0"] = w["a"], w["b"]       # o que foi mesmo lido
        if fim - ini > 0.20:
            n["a"] = (w["a"][0] + u[0] * ini, w["a"][1] + u[1] * ini)
            n["b"] = (w["a"][0] + u[0] * fim, w["a"][1] + u[1] * fim)
        novas.append(n)
    return novas


# -------------------------------------------------------------------- Vãos
def _manchas(cel):
    """Conjuntos de células vizinhas."""
    por_ver, r = set(cel), []
    while por_ver:
        pilha, m = [por_ver.pop()], []
        while pilha:
            i, j = pilha.pop()
            m.append((i, j))
            for v in ((i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)):
                if v in por_ver:
                    por_ver.remove(v)
                    pilha.append(v)
        r.append(m)
    return r


def vaos(szd, comp, piso, teto, esp, lados, face):
    """
    Vãos de uma parede. szd: pontos (s, z, d), s ao longo do eixo e d a
    contar do eixo. Devolve [dict(tipo, s, larg, z0, z1, certo)], com z a
    contar do piso. tipo: "porta", "janela" ou "total" (até ao teto).
    """
    ns, nz = int(comp / CEL_V), int((teto - piso) / CEL_V)
    if ns < 4 or nz < 10:
        return []
    m = [{}, {}]
    meio = {}
    pf = []
    for s, z, d in szd:
        z -= piso
        k = (chao(s / CEL_V), chao(z / CEL_V))
        if not (0 <= k[0] < ns and 0 <= k[1] < nz):
            continue
        if abs(abs(d) - esp / 2) <= 0.025:
            n = 0 if d > 0 else 1
            m[n][k] = m[n].get(k, 0) + 1
            pf.append((s, z, n))
        elif abs(d) < esp / 2 - 0.035:
            meio[k] = meio.get(k, 0) + 1
    todas = [(i, j) for i in range(ns) for j in range(nz)]
    vazio = [set([k for k in todas if n.get(k, 0) < 2]) for n in m]
    if lados == 2:
        procura = [(vazio[0] & vazio[1], (0, 1), True),
                   (vazio[0], (0,), False), (vazio[1], (1,), False)]
    else:
        n = 0 if face > 0 else 1
        procura = [(vazio[n], (n,), False)]

    r = []
    for cel, quais, certo in procura:
        # Tirar fiapos de uma célula, que ligam manchas diferentes
        cel = set([k for k in cel if
                   ((k[0] + 1, k[1]) in cel or (k[0] - 1, k[1]) in cel) and
                   ((k[0], k[1] + 1) in cel or (k[0], k[1] - 1) in cel)])
        for mancha in _manchas(cel):
            if len(mancha) * CEL_V ** 2 < 0.08:
                continue
            ci, cj = {}, {}
            for i, j in mancha:
                ci[i] = ci.get(i, 0) + 1
                cj[j] = cj.get(j, 0) + 1
            # Retângulo: colunas e linhas cheias a mais de metade
            ti, tj = max(ci.values()), max(cj.values())
            i_ = [i for i in ci if ci[i] >= 0.5 * ti]
            j_ = [j for j in cj if cj[j] >= 0.5 * tj]
            i0, i1, j0, j1 = min(i_), max(i_) + 1, min(j_), max(j_) + 1
            dentro = len([1 for i, j in mancha if i0 <= i < i1
                          and j0 <= j < j1])
            if dentro < 0.75 * (i1 - i0) * (j1 - j0):
                continue
            s0, s1, z0, z1 = [x * CEL_V for x in (i0, i1, j0, j1)]
            # Acertar as arestas pelos pontos da parede à volta
            esq = dict([(j, []) for j in range(j0 + 1, j1 - 1)])
            dir_ = dict([(j, []) for j in range(j0 + 1, j1 - 1)])
            bai = dict([(i, []) for i in range(i0 + 1, i1 - 1)])
            cim = dict([(i, []) for i in range(i0 + 1, i1 - 1)])
            for s, z, n in pf:
                if n not in quais:
                    continue
                i, j = chao(s / CEL_V), chao(z / CEL_V)
                if j in esq:
                    if s0 - 0.10 <= s <= s0 + 0.10:
                        esq[j].append(s)
                    elif s1 - 0.10 <= s <= s1 + 0.10:
                        dir_[j].append(s)
                if i in bai:
                    if z0 - 0.10 <= z <= z0 + 0.10:
                        bai[i].append(z)
                    elif z1 - 0.10 <= z <= z1 + 0.10:
                        cim[i].append(z)

            def aresta(grupo, f, valor):
                v = [f(x) for x in grupo.values() if x]
                return mediana(v) if len(v) >= 3 else valor

            s0, s1 = aresta(esq, max, s0), aresta(dir_, min, s1)
            z0, z1 = aresta(bai, max, z0), aresta(cim, min, z1)
            larg, alt = s1 - s0, z1 - z0

            if z0 <= 0.15:
                z0 = 0.0
                if z1 >= teto - piso - 0.10:
                    # Junto às pontas é só a parede que encosta
                    if larg < PORTA_LARG[0] or larg > PORTA_LARG[1]:
                        continue
                    tipo = "total"
                elif PORTA_LARG[0] <= larg <= PORTA_LARG[1] and (
                        z1 >= PORTA_ALT_MIN):
                    tipo = "porta"
                else:
                    continue
            elif JANELA_LARG[0] <= larg <= JANELA_LARG[1] and (
                    alt >= JANELA_ALT_MIN and z1 < teto - piso - 0.02):
                tipo = "janela"
            else:
                continue
            if [v for v in r if min(v["s"] + v["larg"] / 2, s1)
                    - max(v["s"] - v["larg"] / 2, s0) > 0.05]:
                continue
            # Um móvel encostado também tapa a parede. O que distingue o
            # vão são as ombreiras, o aro ou a folha dentro da espessura
            borda = [(i, j) for j in range(j0, j1) for i in (i0, i1 - 1)]
            ha = len([1 for i, j in borda if [1 for n in (-1, 0, 1)
                                              if meio.get((i + n, j), 0)]])
            r.append({"tipo": tipo, "s": (s0 + s1) / 2, "larg": larg,
                      "z0": z0, "z1": z1,
                      "certo": certo or ha >= 0.35 * len(borda)})
    return sorted(r, key=lambda v: v["s"])


# -------------------------------------------------------- Planta e contornos
def _contornos(cel):
    """Anéis à volta de um conjunto de células, em cantos inteiros."""
    prox = {}
    for i, j in cel:
        for a, b, v in (((i, j), (i + 1, j), (i, j - 1)),
                        ((i + 1, j), (i + 1, j + 1), (i + 1, j)),
                        ((i + 1, j + 1), (i, j + 1), (i, j + 1)),
                        ((i, j + 1), (i, j), (i - 1, j))):
            if v not in cel:
                prox.setdefault(a, []).append(b)
    r = []
    while prox:
        ini = min(prox)
        anel, p, ant = [ini], ini, None
        while True:
            op = prox[p]
            if len(op) > 1 and ant is not None:
                # Num canto partilhado, virar à esquerda: anéis simples
                dx, dy = p[0] - ant[0], p[1] - ant[1]
                op.sort(key=lambda q: -(dx * (q[1] - p[1])
                                        - dy * (q[0] - p[0])))
            q = op.pop(0)
            if not op:
                del prox[p]
            ant, p = p, q
            if p == ini:
                break
            anel.append(p)
        r.append(anel)
    return r


def area(pol):
    return sum([a[0] * b[1] - b[0] * a[1]
                for a, b in zip(pol, pol[1:] + pol[:1])]) / 2.0


def _simplificar(pol, tol):
    """Douglas-Peucker num anel fechado."""
    def dp(p):
        if len(p) < 3:
            return p
        (x0, y0), (x1, y1) = p[0], p[-1]
        c = math.hypot(x1 - x0, y1 - y0) or 1e-9
        d = [abs((x1 - x0) * (y0 - q[1]) - (x0 - q[0]) * (y1 - y0)) / c
             for q in p[1:-1]]
        m = max(d)
        if m <= tol:
            return [p[0], p[-1]]
        k = d.index(m) + 1
        return dp(p[:k + 1])[:-1] + dp(p[k:])
    a = min(range(len(pol)), key=lambda k: pol[k][0] + pol[k][1])
    pol = pol[a:] + pol[:a]
    b = max(range(len(pol)), key=lambda k: math.hypot(
        pol[k][0] - pol[0][0], pol[k][1] - pol[0][1]))
    return dp(pol[:b + 1])[:-1] + dp(pol[b:] + pol[:1])[:-1]


def _cruza_se(pol):
    n = len(pol)
    lado = lambda a, b, c: ((b[0] - a[0]) * (c[1] - a[1])
                            - (b[1] - a[1]) * (c[0] - a[0]))
    for i in range(n):
        a, b = pol[i], pol[(i + 1) % n]
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            c, d = pol[j], pol[(j + 1) % n]
            if (lado(a, b, c) * lado(a, b, d) < 0
                    and lado(c, d, a) * lado(c, d, b) < 0):
                return True
    return False


def ajustar(anel, paredes, tol=0.12):
    """
    Contorno limpo: cada lado passa para a face de parede mais próxima e os
    vértices são as interseções. Se correr mal, fica o contorno simples.
    """
    base = _simplificar(anel, 0.08)
    if len(base) < 3:
        return None
    lados = []
    for a, b in zip(base, base[1:] + base[:1]):
        c = math.hypot(b[0] - a[0], b[1] - a[1])
        if c < 1e-6:
            continue
        u = ((b[0] - a[0]) / c, (b[1] - a[1]) / c)
        m = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        melhor = None
        for w in paredes:
            v, cw = _uv(w)
            if abs(u[0] * v[1] - u[1] * v[0]) > (0.10 if c > 0.5 else 0.25):
                continue
            s = (m[0] - w["a"][0]) * v[0] + (m[1] - w["a"][1]) * v[1]
            if not -0.5 * c - 0.3 <= s <= cw + 0.5 * c + 0.3:
                continue
            d = -(m[0] - w["a"][0]) * v[1] + (m[1] - w["a"][1]) * v[0]
            for k in (-w["esp"] / 2, w["esp"] / 2):
                if abs(d - k) <= tol and (melhor is None
                                          or abs(d - k) < melhor[0]):
                    melhor = (abs(d - k), (w["a"][0] - v[1] * k,
                                           w["a"][1] + v[0] * k), v)
        if melhor:
            v = melhor[2]
            if u[0] * v[0] + u[1] * v[1] < 0:
                v = (-v[0], -v[1])
            lados.append((melhor[1], v, m, c))
        else:
            lados.append((a, u, m, c))
    # Lados seguidos na mesma linha: um só
    juntos = []
    for l in lados:
        if juntos and _mesma_linha(juntos[-1], l):
            if l[3] > juntos[-1][3]:
                juntos[-1] = l
            continue
        juntos.append(l)
    while len(juntos) > 1 and _mesma_linha(juntos[0], juntos[-1]):
        juntos.pop()
    pol = []
    for l, k in zip(juntos, juntos[1:] + juntos[:1]):
        x = cruzar(l[0], l[1], k[0], k[1])
        if x is None:                           # paralelos: degrau a direito
            m = ((l[2][0] + k[2][0]) / 2, (l[2][1] + k[2][1]) / 2)
            for z in (l, k):
                s = (m[0] - z[0][0]) * z[1][0] + (m[1] - z[0][1]) * z[1][1]
                pol.append((z[0][0] + z[1][0] * s, z[0][1] + z[1][1] * s))
        else:
            pol.append((l[0][0] + l[1][0] * x[0], l[0][1] + l[1][1] * x[0]))
    limpo = []
    for p in pol:
        if not limpo or math.hypot(p[0] - limpo[-1][0],
                                   p[1] - limpo[-1][1]) > 0.02:
            limpo.append(p)
    if len(limpo) > 1 and math.hypot(limpo[0][0] - limpo[-1][0],
                                     limpo[0][1] - limpo[-1][1]) <= 0.02:
        limpo.pop()
    a0 = abs(area(anel))
    for x in (limpo, base):
        if len(x) >= 3 and not _cruza_se(x) and (
                abs(abs(area(x)) - a0) <= 0.10 * a0 + 0.3):
            return x
    return None


def _mesma_linha(l, k):
    if l[1][0] * k[1][0] + l[1][1] * k[1][1] < 0.996:
        return False
    d = -(k[2][0] - l[0][0]) * l[1][1] + (k[2][1] - l[0][1]) * l[1][0]
    return abs(d) < 0.03


def _crescer(c, n):
    for p in ((1, 0), (0, 1)):
        c = set([(k[0] + v * p[0], k[1] + v * p[1])
                 for k in c for v in range(-n, n + 1)])
    return c


def _encolher(c, n):
    for p in ((1, 0), (0, 1)):
        c = set([k for k in c if not [1 for v in range(-n, n + 1) if (
            k[0] + v * p[0], k[1] + v * p[1]) not in c]])
    return c


def _abrir(c, n):
    """Tira o que tem menos de 2n células de largura."""
    return _crescer(_encolher(c, n), n)


def _fechar(c, n):
    """Tapa frestas com menos de 2n células."""
    return _encolher(_crescer(c, n), n)


def planta(paredes, teto, t):
    """
    (contornos do pavimento, salas). salas: [dict(pol, area, teto)].
    Marca em cada parede "exterior" e "fora", o lado de fora.
    """
    if not paredes:
        return [], []
    cheio = set()
    for w in paredes:
        a, b = local(w["a"], t), local(w["b"], t)
        c = math.hypot(b[0] - a[0], b[1] - a[1])
        u = ((b[0] - a[0]) / c, (b[1] - a[1]) / c)
        h = w["esp"] / 2
        # As pontas avançam meia espessura, para fechar os cantos
        xs = [a[0] - h, a[0] + h, b[0] - h, b[0] + h]
        ys = [a[1] - h, a[1] + h, b[1] - h, b[1] + h]
        for i in range(chao(min(xs) / CEL_P), chao(max(xs) / CEL_P) + 1):
            for j in range(chao(min(ys) / CEL_P), chao(max(ys) / CEL_P) + 1):
                x, y = (i + .5) * CEL_P - a[0], (j + .5) * CEL_P - a[1]
                if (-h <= x * u[0] + y * u[1] <= c + h
                        and abs(-x * u[1] + y * u[0]) <= max(h, 0.05)):
                    cheio.add((i, j))
    i0 = min([k[0] for k in cheio]) - 2
    i1 = max([k[0] for k in cheio]) + 2
    j0 = min([k[1] for k in cheio]) - 2
    j1 = max([k[1] for k in cheio]) + 2
    livre = set([(i, j) for i in range(i0, i1 + 1) for j in range(j0, j1 + 1)
                 if (i, j) not in cheio])
    # Teto passado para a malha da planta
    alt = {}
    for i, j in livre:
        p = mundo(((i + .5) * CEL_P, (j + .5) * CEL_P), t)
        z = teto.get((chao(p[0] / 0.10), chao(p[1] / 0.10)))
        if z is not None:
            alt[(i, j)] = z
    para_mundo = lambda anel: [mundo((x * CEL_P, y * CEL_P), t)
                               for x, y in anel]
    salas, dentro, aberto = [], set(cheio), set()
    for m in _manchas(livre):
        if [1 for k in m if k[0] in (i0, i1) or k[1] in (j0, j1)]:
            aberto.update(m)
            # Zona sem paredes a fechá-la: conta só onde há teto
            dentro.update(_abrir(set([k for k in m if k in alt]), 4))
            continue
        dentro.update(m)
        if len(m) * CEL_P ** 2 < SALA_MIN:
            continue
        zs = [alt[k] for k in m if k in alt]
        if len(zs) < 0.15 * len(m):
            continue
        aneis = sorted(_contornos(set(m)), key=lambda x: -abs(area(x)))
        pol = ajustar(para_mundo(aneis[0]), paredes)
        if pol:
            z = mediana(zs)
            salas.append({"pol": pol, "area": abs(area(pol)), "teto": z,
                          "plano": len([1 for v in zs if abs(v - z) < 0.05])
                          / float(len(zs))})
    # Fechar as frestas entre o teto e as paredes que faltam
    pavimentos = []
    for m in _manchas(_fechar(dentro, 4)):
        if len(m) * CEL_P ** 2 < 4.0:
            continue
        aneis = sorted(_contornos(set(m)), key=lambda x: -abs(area(x)))
        pol = ajustar(para_mundo(aneis[0]), paredes)
        if pol:
            pavimentos.append(pol)

    for w in paredes:
        u, c = _uv(w)
        n, fora = 9, [0, 0]
        for k in range(1, n + 1):
            for q, lado in enumerate((-1, 1)):
                d = lado * (w["esp"] / 2 + 0.12)
                p = local((w["a"][0] + u[0] * c * k / (n + 1.0) - u[1] * d,
                           w["a"][1] + u[1] * c * k / (n + 1.0) + u[0] * d), t)
                x = (chao(p[0] / CEL_P), chao(p[1] / CEL_P))
                if x in cheio or x in dentro:
                    continue
                fora[q] += 1
        w["exterior"] = max(fora) >= 0.5 * n
        w["fora"] = 1 if fora[1] >= fora[0] else -1     # 1: à esquerda
    return pavimentos, salas


# -------------------------------------------------------------- Piso inteiro
def analisar_piso(ler, caixa, piso, teto, esp_padrao=0.30, passo=None):
    """
    Tudo o que há num piso. caixa: (x0, y0, x1, y1) da nuvem.
    dict(paredes, pavimentos, salas, soltas, angulo); cada parede leva
    "vaos". passo(texto): aviso de progresso, facultativo.
    """
    passo = passo or (lambda texto: None)
    x0, y0, x1, y1 = caixa
    o, dx, dy = (x0, y0), x1 - x0, y1 - y0

    passo("tetos")
    mapa = mapa_teto(ler(o, 0.0, dx, dy, piso + PE_DIREITO_MIN, teto + 0.05,
                         0.04))
    passo("paredes")
    z0, z1 = piso + ALTURA_LIMPA, teto - 0.08
    # Com tetos baixos em boa parte do piso, descer o corte
    alturas = sorted(mapa.values())
    baixo = alturas[len(alturas) // 10] if alturas else teto
    if min(z1, baixo - 0.04) - z0 < 0.17:
        z0 = max(piso + 1.0, min(z1, baixo) - 0.35)
    corte = so_verticais(ler(o, 0.0, dx, dy, z0, z1, 0.02))
    paredes, t, soltas = detetar_paredes(corte, mapa, esp_padrao)
    paredes = fechar_cantos(paredes)
    passo("planta")
    pavimentos, salas = planta(paredes, mapa, t)

    for k, w in enumerate(paredes):
        passo("vãos {}/{}".format(k + 1, len(paredes)))
        dx_, dy_ = w["b0"][0] - w["a0"][0], w["b0"][1] - w["a0"][1]
        c, ang = math.hypot(dx_, dy_), math.atan2(dy_, dx_)
        h = w["esp"] / 2 + 0.03
        canto = (w["a0"][0] + math.sin(ang) * h, w["a0"][1]
                 - math.cos(ang) * h)
        base = local(w["a0"], ang)
        pts = []
        for p in ler(canto, ang, c, 2 * h, piso, teto, 0.025):
            q = local(p, ang)
            pts.append((q[0] - base[0], p[2], q[1] - base[1]))
        w["vaos"] = vaos(pts, c, piso, teto, w["esp"], w["lados"], w["face"])
        for v in w["vaos"]:
            f = v["s"] / c
            v["p"] = (w["a0"][0] + dx_ * f, w["a0"][1] + dy_ * f)
    return {"piso": piso, "teto": teto, "paredes": paredes, "angulo": t,
            "pavimentos": pavimentos, "salas": salas, "soltas": soltas}


def svg(r, largura=760):
    """Planta do que foi detetado, para conferir antes de modelar."""
    pts = [p for w in r["paredes"] for p in (w["a"], w["b"])]
    if not pts:
        return ""
    x0, x1 = min([p[0] for p in pts]) - .5, max([p[0] for p in pts]) + .5
    y0, y1 = min([p[1] for p in pts]) - .5, max([p[1] for p in pts]) + .5
    e = largura / (x1 - x0)
    f = lambda p: "{:.1f},{:.1f}".format((p[0] - x0) * e, (y1 - p[1]) * e)
    s = ['<svg xmlns="http://www.w3.org/2000/svg" width="{:.0f}" '
         'height="{:.0f}" style="background:#fff">'.format(
             largura, (y1 - y0) * e)]

    def linha(a, b, cor, esp, extra=""):
        (xa, ya), (xb, yb) = [f(p).split(",") for p in (a, b)]
        s.append('<line x1="{}" y1="{}" x2="{}" y2="{}" stroke="{}" '
                 'stroke-width="{:.1f}" {}/>'.format(xa, ya, xb, yb, cor,
                                                     esp, extra))
    for p in r["pavimentos"]:
        s.append('<polygon points="{}" fill="#eef3f7" stroke="#8aa" />'
                 .format(" ".join([f(q) for q in p])))
    for w in r["paredes"]:
        linha(w["a"], w["b"], "#444" if w["lados"] == 2 else "#c77f00",
              max(2, w["esp"] * e))
    for w in r["paredes"]:
        u, c = _uv(w)
        for v in w["vaos"]:
            h = v["larg"] / 2
            linha((v["p"][0] - u[0] * h, v["p"][1] - u[1] * h),
                  (v["p"][0] + u[0] * h, v["p"][1] + u[1] * h),
                  {"porta": "#2a9d4a", "janela": "#3a86ff"}.get(
                      v["tipo"], "#bbb"),
                  max(3, w["esp"] * e), "" if v["certo"]
                  else 'stroke-dasharray="4 3"')
    for a, b in r["soltas"]:
        linha(a, b, "#d62828", 1.5, 'stroke-dasharray="5 4"')
    for x in r["salas"]:
        n = float(len(x["pol"]))
        c = f((sum([p[0] for p in x["pol"]]) / n,
               sum([p[1] for p in x["pol"]]) / n)).split(",")
        s.append('<text x="{}" y="{}" font-size="11" text-anchor="middle" '
                 'fill="#333">{:.1f} m2 | {:.2f}</text>'.format(
                     c[0], c[1], x["area"], x["teto"] - r["piso"]))
    return "".join(s) + "</svg>"
