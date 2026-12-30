# -*- coding: utf-8 -*-
""" Regras e fórmulas da rede predial de águas pluviais. Sem Revit.

Fontes: Decreto Regulamentar 23/95 e Vítor Pedroso, Manual dos Sistemas
Prediais [VP], cap. IV. Caudais em l/min, diâmetros em mm, alturas em m.
"""

import math

# ============================================================
# CRITÉRIOS (alterar aqui)
# ============================================================

REGIAO = "A"             # região pluviométrica
RETORNO = 10             # anos; o mínimo é 5 (art. 210.º)
DURACAO = 5              # minutos (art. 210.º)
ESCOAMENTO = 1.0         # coberturas (art. 211.º)

# Moradias e edifícios a meia secção, por política do gabinete. O art. 246.º
# permite secção cheia, usada em parques e espaços exteriores.
SECCAO_CHEIA = False

KS = 100                 # coletores e RNI
KS_CALEIRA = 100         # se o type da caleira não o disser
INCLINACAO_CALEIRA = 1.0     # %, se a família tiver 0
CALEIRA_MIN, CALEIRA_MAX = 0.2, 1.5     # % [VP p. 365]
LAMINA = 0.7             # altura de água na caleira (art. 227.º)

DN_MIN_TQ = 90           # critério do gabinete; o regulamento pede 50
DN_MIN_COLETOR = 125     # critério do gabinete; o regulamento pede 100
DN_MIN_PE = 110         # pé que conta como coletor: o do regulamento (100)
DIAMETROS_PE = 10       # quantos DN do tubo de queda até contar como coletor
DN_MIN_RNI = 50          # art. 215.º, com ralo de pinha

INCLINACAO = 0.02        # pretendida nos coletores
INCLINACAO_MIN = 0.01    # aconselhada [VP p. 374]
INCLINACAO_LIMITE = 0.005    # o mínimo do art. 246.º
INCLINACAO_MAX = 0.04

ALFA = 0.578             # entrada cónica no tubo de queda [VP p. 372]
BETA = 0.350
G = 9.81

# Curvas de precipitação I = a x t^b, em mm/h [VP p. 350, anexo IX]
CURVAS = {
    5: {"A": (259.26, -0.562), "B": (207.41, -0.562), "C": (311.11, -0.562)},
    10: {"A": (290.68, -0.549), "B": (232.21, -0.549), "C": (348.82, -0.549)},
    20: {"A": (317.74, -0.538), "B": (254.19, -0.538), "C": (381.29, -0.538)},
    50: {"A": (349.54, -0.524), "B": (279.63, -0.524), "C": (419.45, -0.524)},
    100: {"A": (365.62, -0.508), "B": (292.50, -0.508), "C": (438.75, -0.508)},
}


# ============================================================
# CAUDAIS
# ============================================================

def intensidade(regiao=REGIAO, retorno=RETORNO, duracao=DURACAO):
    """l/min por m2"""
    if retorno not in CURVAS:
        raise ValueError("Período de retorno {} sem curva. Há: {}".format(
            retorno, ", ".join([str(x) for x in sorted(CURVAS)])))
    if regiao not in CURVAS[retorno]:
        raise ValueError("Região pluviométrica {} desconhecida: A, B ou "
                         "C".format(regiao))
    a, b = CURVAS[retorno][regiao]
    return a * duracao ** b / 60.0


def caudal(area, chuva, escoamento=ESCOAMENTO):
    """l/min de uma área em planta, em m2. Fórmula 133"""
    return escoamento * chuva * area


# ============================================================
# CALEIRAS
# ============================================================

def limite_agua(largura, altura, diametro):
    """Altura máxima de água na caleira, em metros."""
    return LAMINA * (diametro / 2.0 if diametro > 0 else altura)


def capacidade_caleira(largura, altura, diametro, inclinacao, ks=KS_CALEIRA):
    """
    l/min com a água a 7/10 da altura. Medidas em metros, inclinação em %.
    Com diâmetro é meia cana; sem ele, retangular [VP p. 366 e 367].
    """
    h = limite_agua(largura, altura, diametro)
    if h <= 0 or (diametro <= 0 and largura <= 0):
        raise ValueError("caleira sem dimensões")
    if diametro > 0:
        ang = 2 * math.acos(1 - 2 * h / diametro)
        seccao = diametro ** 2 / 8.0 * (ang - math.sin(ang))
        perimetro = diametro / 2.0 * ang
    else:
        seccao = largura * h
        perimetro = largura + 2 * h
    return (ks * seccao * (seccao / perimetro) ** (2 / 3.0)
            * math.sqrt(inclinacao / 100.0) * 60000)


# ============================================================
# TUBOS DE QUEDA
# ============================================================

def caudal_tq(d_interior, h):
    """l/min que entram com h metros de água por cima. Fórmula 144"""
    d = d_interior / 1000.0
    return ((ALFA + BETA * h / d) * math.pi * d * h
            * math.sqrt(2 * G * h) * 60000)


def altura_agua(q, d_interior):
    """Metros de água por cima do tubo para lá entrar o caudal q."""
    if q <= 0:
        return 0.0
    a, b = 0.0, 0.01
    while caudal_tq(d_interior, b) < q:
        b *= 2
    for n in range(60):
        m = (a + b) / 2.0
        if caudal_tq(d_interior, m) < q:
            a = m
        else:
            b = m
    return b


def d_cal_tq(q, limite):
    """
    O diâmetro interior mínimo, em mm, para lá entrar o caudal q sem a água
    passar do limite da caleira nem do próprio diâmetro, que é até onde vão
    as tabelas do VP (p. 373).
    """
    if q <= 0:
        return 0.0
    a, b = 1.0, 1000.0
    for n in range(60):
        m = (a + b) / 2.0
        if caudal_tq(m, min(limite, m / 1000.0)) < q:
            a = m
        else:
            b = m
    return b


# ============================================================
# COLETORES E RNI
# ============================================================

def d_cal(q, inclinacao, cheia=SECCAO_CHEIA, ks=KS):
    """Diâmetro interior, em mm, por Manning-Strickler."""
    i = max(inclinacao, 0.0001)
    k = 0.6459 if cheia else 0.4980
    return ((q / 60000.0) ** 0.375 / (k * ks ** 0.375 * i ** 0.1875)
            * 1000)


def escoamento(q, d_interior, inclinacao, ks=KS):
    """
    (h/D, velocidade em m/s, tensão de arrastamento em Pa). Se o caudal não
    couber no tubo cheio, h/D = 1.
    """
    d = d_interior / 1000.0
    i = max(inclinacao, 0.0001)
    q = q / 60000.0
    if q <= 0:
        return 0.0, 0.0, 0.0

    def seccao(ang):
        return (d ** 2 / 8.0 * (ang - math.sin(ang)),
                d / 4.0 * (1 - math.sin(ang) / ang))

    def passa(ang):
        s, r = seccao(ang)
        return ks * s * r ** (2 / 3.0) * math.sqrt(i)

    if q >= passa(2 * math.pi):
        ang = 2 * math.pi
    else:
        a, b = 0.001, 5.28      # daqui para cima o caudal já não cresce
        for n in range(80):
            m = (a + b) / 2.0
            if passa(m) < q:
                a = m
            else:
                b = m
        ang = b
    s, r = seccao(ang)
    return (1 - math.cos(ang / 2.0)) / 2.0, q / s, 9800 * r * i


# ============================================================
# ÁREAS E CALEIRAS, em planta. Pontos (x, y) em metros
# ============================================================

FORA_MAX = 1.0           # caleira fora do contorno: liga à área até aqui
BEIRADO_MAX = 1.5        # da caleira ao beirado, para saber os dois lados
ENCOSTO = 0.05           # duas áreas com uma linha comum


def area(pontos):
    return abs(sum([pontos[n - 1][0] * pontos[n][1]
                    - pontos[n][0] * pontos[n - 1][1]
                    for n in range(len(pontos))])) / 2.0


def dentro(p, pontos):
    r, j = False, len(pontos) - 1
    for i in range(len(pontos)):
        a, b = pontos[i], pontos[j]
        if ((a[1] > p[1]) != (b[1] > p[1])
                and p[0] < (b[0] - a[0]) * (p[1] - a[1])
                / (b[1] - a[1]) + a[0]):
            r = not r
        j = i
    return r


def dist_lado(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    l2 = dx * dx + dy * dy
    t = 0.0
    if l2 > 0:
        t = max(0.0, min(1.0, ((p[0] - a[0]) * dx
                               + (p[1] - a[1]) * dy) / l2))
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def lados(pontos):
    return [(pontos[n - 1], pontos[n]) for n in range(len(pontos))
            if math.hypot(pontos[n][0] - pontos[n - 1][0],
                          pontos[n][1] - pontos[n - 1][1]) > 0.001]


def dist_contorno(p, pontos):
    return min([dist_lado(p, a, b) for a, b in lados(pontos)])


def _exterior(lado, outras):
    """Parte do lado que não encosta a outra área, de 0 a 1."""
    a, b = lado
    livres = 0
    for n in range(10):
        t = (n + 0.5) / 10
        p = (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
        if not [o for o in outras if dist_contorno(p, o) < ENCOSTO]:
            livres += 1
    return livres / 10.0


def _de_um_lado(pontos, p, d):
    """Área da parte do contorno que fica para lá de p, na direção d."""
    r = []
    for n in range(len(pontos)):
        a, b = pontos[n - 1], pontos[n]
        sa = (a[0] - p[0]) * d[0] + (a[1] - p[1]) * d[1]
        sb = (b[0] - p[0]) * d[0] + (b[1] - p[1]) * d[1]
        if (sa >= 0) != (sb >= 0):
            t = sa / (sa - sb)
            r.append((a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])))
        if sb >= 0:
            r.append(b)
    return area(r) if len(r) > 2 else 0.0


def beirado(p, contornos, outras):
    """
    O lado (a, b) da área por onde corre a caleira: o exterior, sem outra
    área encostada, mais próximo de p. None se não houver.
    """
    candidatos = sorted([(dist_lado(p, a, b), a, b)
                         for a, b in lados(contornos[0])],
                        key=lambda x: x[0])
    for dist, a, b in candidatos:
        if dist > BEIRADO_MAX:
            return None
        if _exterior((a, b), outras) >= 0.5:
            return a, b
    return None


def lado_maior(p, contornos, outras):
    """
    (parte da área que chega à caleira pelo lado com mais água, de 0,5 a 1;
    aviso ou ""). A área corta-se em p, na perpendicular ao beirado.
    contornos: o de fora e, se houver, os buracos. outras: contornos das
    outras áreas.
    """
    x = beirado(p, contornos, outras)
    if x is None:
        return 1.0, ("sem beirado a menos de {:.2f} m: caleira verificada com "
                     "a água toda de um só lado".format(BEIRADO_MAX))
    a, b = x
    c = math.hypot(b[0] - a[0], b[1] - a[1])
    d = ((b[0] - a[0]) / c, (b[1] - a[1]) / c)
    total = area(contornos[0]) - sum([area(x) for x in contornos[1:]])
    parte = (_de_um_lado(contornos[0], p, d)
             - sum([_de_um_lado(x, p, d) for x in contornos[1:]])) / total
    return min(1.0, max(parte, 1 - parte)), ""


def associar(caleiras, areas):
    """
    caleiras: {id: (x, y, z)}; areas: {id: (contornos, z)}.
    Devolve ({caleira: área}, avisos). Cada área tem uma só caleira.
    """
    escolha, avisos = {}, []
    for c in sorted(caleiras, key=str):
        x, y, z = caleiras[c]
        p = (x, y)
        la = [a for a in areas if dentro(p, areas[a][0][0])
              and not [b for b in areas[a][0][1:] if dentro(p, b)]]
        if la:
            escolha[c] = min(la, key=lambda a: (abs(areas[a][1] - z), str(a)))
            continue
        perto = sorted([(dist_contorno(p, areas[a][0][0]), str(a), a)
                        for a in areas], key=lambda k: k[:2])
        if perto and perto[0][0] <= FORA_MAX:
            escolha[c] = perto[0][2]
        else:
            avisos.append((c, "caleira sem área: não está dentro de nenhuma, "
                              "nem a menos de {:.2f} m".format(FORA_MAX)))
    return escolha, avisos
