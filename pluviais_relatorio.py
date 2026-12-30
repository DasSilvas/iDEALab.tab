# -*- coding: utf-8 -*-
""" Lê do modelo o que o botão 2 dos pluviais calculou e o que chega a cada
tubo de queda e coletor. Não altera nada nem volta a calcular.
"""


import esgotos as esg
import esgotos_relatorio as leitura
import pluviais_calculo as calculo


def ler(doc):

    """(dados para rpae_pluviais_relatorio.escrever, avisos)."""

    caleiras, avisos, opcoes, m = calculo.confirmar(doc)
    grupos = leitura._grupos(m)
    if not grupos:
        raise Exception("Não há tubos de queda nem coletores.")

    seus = {}
    for i in grupos:
        seus.setdefault(grupos[i], []).append(m.el[i])
    escolhido = dict([(g, leitura._mais_carregado(g[0], seus[g]))
                      for g in seus])
    chega = dict([(g, []) for g in seus])

    def caixa_de(g):
        """A marca da caixa onde o elemento descarrega."""
        if g[0] == "COL":
            c = [c for c in m.marca if m.marca[c] == g[1]][0]
            return m.marca.get(m.pai[c][0], "rede pública")
        raiz = m.raiz[escolhido[g].Id]
        return m.marca.get(m.entra[raiz], "terreno")

    for g in sorted(seus):
        t = max(seus[g], key=lambda t: m.conta[t.Id])
        x = leitura._a_seguir(m, grupos, t.Id, g)
        if x is not None:
            chega[x].append({"ordem": (g[0] != "COL", g[1]), "nome": g[1],
                             "m2": "-",
                             "q": round(esg.caudal(escolhido[g]), 1)})

    dele = {}
    dados = {"opcoes": opcoes, "CAL": [], "RNP": [], "TQ": [], "COL": []}

    def ordem(x):
        n = x["area"].Number if x["area"] is not None else "~"
        return (len(n), n)

    for x in sorted(caleiras, key=ordem):
        if x["area"] is None:
            continue
        nome = "Área {}".format(x["area"].Number)
        onde = m.queda_da_caleira(x["e"])
        dados["CAL"].append({
            "nome": nome, "tq": onde or "-", "m2": x["m2"], "q": x["q"],
            "tipo": x["nome"], "i": x["i"], "lado": x["q"] * x["parte"],
            "cap": x["capacidade"], "agua": x["agua"] * 1000,
            "limite": x["limite"] * 1000})
        dele.setdefault(onde, []).append(x)
        g = (leitura._a_seguir(m, grupos, x["e"].Id)
             if x["e"].Id in m.jus else None)
        if g is None:
            avisos.append("{}: a caleira não está ligada à rede".format(nome))
            continue
        chega[g].append({"ordem": (True, nome), "nome": nome, "m2": x["m2"],
                         "q": round(x["q"], 1)})

    def tubo(t):
        return {"qa": round(esg.caudal(t), 1),
                "dcal": t.LookupParameter("Dcal").AsDouble(),
                "dn": int(round(t.Diameter * 304.8)),
                "dint": calculo.interior(t), "i": esg.inclinacao(t) * 100}

    for g in sorted(seus):
        x = tubo(escolhido[g])
        x.update({"nome": g[1], "para": caixa_de(g),
                  "afluentes": sorted(chega[g], key=lambda a: a["ordem"])})
        if g[0] == "TQ":
            minhas = dele.get(g[1], [])
            x["agua"] = max([c["agua"] for c in minhas] or [0]) * 1000
            x["limite"] = min([c["limite"] for c in minhas] or [0]) * 1000
            pe = calculo.pe_coletor(m, seus[g])
            y = tubo(pe[0]) if pe else {}
            x["pe_l"] = pe[1] if pe else "-"
            for k in ("i", "dcal", "dn", "dint"):
                x["pe_" + k] = y.get(k, "-")
        soma = sum([a["q"] for a in x["afluentes"]])
        if abs(soma - x["qa"]) > 0.5:
            avisos.append("{}: os afluentes somam {:.0f} l/min e o "
                          "Qacumulado é {:.0f}. Correr o botão 2 outra "
                          "vez".format(g[1], soma, x["qa"]))
        dados["RNP" if g[0] == "RNI" else g[0]].append(x)

    return dados, avisos
