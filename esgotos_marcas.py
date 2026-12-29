# -*- coding: utf-8 -*-
""" Identifica e marca uma rede de esgotos já modelada, pelas ligações:
coletores, tubos de queda, RNI e caixas. Não altera a geometria.
"""

from Autodesk.Revit.DB import *
from Autodesk.Revit.DB.Plumbing import Pipe

import esgotos as esg
import rpae_esgotos as regras
import rpae_proposta as proposta

PE = esg.PE
PRUMADA_MIN = 2.0        # um tubo a prumo com mais do que isto é prumada (m)
MESMA_PRUMADA = 0.10     # distância em planta (m)

COTA_TOPO = "Cota de Topo da Caixa"
COTA_FUNDO = "Cota de Fundo da Caixa"


def _planta(tubo):
    o = esg.conectores(tubo)[0].Origin
    return (o.X * PE, o.Y * PE)


def _z(tubo):
    return min([c.Origin.Z for c in esg.conectores(tubo)]) * PE


def _comprimento(tubo):
    return tubo.get_Parameter(
        BuiltInParameter.CURVE_ELEM_LENGTH).AsDouble() * PE


def _marca_valida(m, prefixo):
    return m.startswith(prefixo + ".") and m[len(prefixo) + 1:].isdigit()


def _lista(tubos):
    ids = [str(t.Id) for t in tubos]
    return ", ".join(ids[:8]) + (" e mais {}".format(len(ids) - 8)
                                 if len(ids) > 8 else "")


class Marcas(object):

    """
    Primeiro lê e decide tudo (ler); só depois escreve (escrever). A rede
    pluvial usa a mesma leitura, com outros nomes: ver pluviais_marcas.py.
    """

    SISTEMA = esg.SISTEMA
    CAIXA, QUEDA, RAMAL = "ED", "TQ", "RNI"
    PRUMADA = PRUMADA_MIN

    def __init__(self, doc, tubos, caixas):
        self.doc = doc
        self.tubos = tubos
        self.publicas = [c.Id for c in esg.caixas_publicas(caixas)]
        self.caixas = dict([(c.Id, c) for c in caixas])
        self.jus = {}            # elemento -> elemento seguinte, a jusante
        self.el = {}
        self.raiz = {}           # elemento -> tubo onde acaba a sua árvore
        self.conta = {}          # elemento -> aparelhos a montante
        self.pai = {}            # caixa -> caixa a jusante
        self.entra = {}          # tubo final de uma árvore -> caixa
        self.col, self.tq, self.rni = {}, {}, {}     # tubo -> marca
        self.marca = {}          # caixa -> marca
        self.ordem = []          # caixas, de montante para jusante
        self.grupos_rni = {}     # marca do RNI -> onde entra
        self.avisos = []
        self.mudados = 0

    # -------------------------------------------------- leitura

    def ler(self):
        self._arvores()
        self._coletores()
        self._numerar()
        self._quedas()
        self._rni()

    def _arvore(self, tubo, caixa):
        """Segue a rede para montante, a partir do tubo onde ela acaba."""
        self.jus[tubo.Id] = None
        self.entra[tubo.Id] = caixa
        ordem = [tubo]
        for e in ordem:                 # a lista cresce durante o ciclo
            self.el[e.Id] = e
            self.raiz[e.Id] = tubo.Id
            self.conta[e.Id] = 0
            if esg.e_categoria(e, BuiltInCategory.OST_PlumbingFixtures):
                continue
            for v in esg._vizinhos(e):
                if v.Id in self.jus:
                    continue
                if v.Id in self.caixas:
                    if v.Id != caixa and v.Id not in self.pai:
                        self.pai[v.Id] = (caixa, e.Id)
                    continue
                self.jus[v.Id] = e.Id
                ordem.append(v)
        for e in reversed(ordem):
            if esg.e_categoria(e, BuiltInCategory.OST_PlumbingFixtures):
                self.conta[e.Id] = 1
            if self.jus[e.Id] is not None:
                self.conta[self.jus[e.Id]] += self.conta[e.Id]

    def _entradas(self, caixa):
        return esg.ligacoes_caixa(self.doc, caixa)[1]

    def _finais(self, caixas):
        """Caixas onde a rede pode acabar."""
        finais = esg.caixas_finais(caixas)
        if len(finais) > 1:
            raise Exception("Há {} caixas com {} ligado. Só pode haver "
                            "uma.".format(len(finais), esg.PARAM_FINAL))
        return finais

    def _aviso_solto(self, tubo):
        self.avisos.append(
            "o tubo {} acaba solto: o que lá chega não vai ter a "
            "nenhuma caixa".format(tubo.Id))

    def _arvores(self):
        for c in self.caixas.values():
            for t in self._entradas(c):
                if t.Id not in self.jus and esg.sistema(t) == self.SISTEMA:
                    self._arvore(t, c.Id)
        # O que não chega a uma caixa acaba na ponta livre mais baixa
        soltos = []
        for t in self.tubos:
            livres = [c.Origin.Z for c in esg.conectores(t)
                      if not c.IsConnected]
            if livres and t.Id not in self.jus:
                soltos.append((min(livres), t))
        for z, t in sorted(soltos, key=lambda x: x[0]):
            if t.Id in self.jus:
                continue
            self._arvore(t, None)
            deles = [c for c in self.pai if self.pai[c][0] is None
                     and self.raiz.get(self.pai[c][1]) == t.Id]
            if not deles:
                self._aviso_solto(t)
        presos = [t for t in self.tubos if t.Id not in self.jus]
        if presos:
            self.avisos.append("tubos que não consegui seguir, sem ponta livre "
                               "nem caixa: {}".format(_lista(presos)))

    def _para_jusante(self, i):
        """Tubos a jusante de um elemento, por ordem."""
        r, i = [], self.jus.get(i)
        while i is not None:
            if isinstance(self.el[i], Pipe):
                r.append(self.el[i])
            i = self.jus[i]
        return r

    def _coletores(self):
        for c in self.pai:
            if c in self.publicas:
                continue
            primeiro = self.pai[c][1]
            seus = ([self.el[primeiro]]
                    if isinstance(self.el[primeiro], Pipe) else []) \
                + self._para_jusante(primeiro)
            for t in seus:
                if t.Id in self.col:
                    self.avisos.append(
                        "dois coletores juntam-se fora de uma caixa, no tubo "
                        "{}".format(t.Id))
                    break
                self.col[t.Id] = c

    def _numerar(self):
        minhas = [c for c in self.caixas if c not in self.publicas]
        if not minhas:
            return
        pai = dict([(c, None) for c in minhas])
        for c in minhas:
            j = self.pai.get(c, (None, None))[0]
            if j in pai:
                pai[c] = j
        pontos = dict([(c, (self.caixas[c].Location.Point.X * PE,
                            self.caixas[c].Location.Point.Y * PE))
                       for c in minhas])
        finais = [c.Id for c in self._finais(
            [self.caixas[c] for c in minhas])]
        ultimas = sorted([c for c in minhas if pai[c] is None],
                         key=lambda c: (c in finais, -pontos[c][1]))
        ordem = []
        for c in ultimas:
            ordem += regras.numerar_caixas(pontos, pai, c)
        if len(ordem) < len(minhas):
            raise Exception("Há caixas ligadas em círculo: {}.".format(
                ", ".join([str(c) for c in minhas if c not in ordem])))
        self.ordem = ordem
        for n, c in enumerate(ordem):
            self.marca[c] = proposta.marca(self.CAIXA, n + 1)
        if finais and pai[finais[0]] is not None:
            self.avisos.append("a caixa de ramal, {}, descarrega na {}: não é "
                               "a última".format(self.marca[finais[0]],
                                                 self.marca[pai[finais[0]]]))
        elif not finais and len(ultimas) > 1:
            self.avisos.append("não há nenhuma caixa com {} ligado, e a rede "
                               "acaba em {} caixas".format(
                                   esg.PARAM_FINAL, len(ultimas)))
        for c in ultimas:
            if finais and c not in finais:
                self.avisos.append(
                    "a {} (id {}) não chega à caixa de ramal: falta o tubo de "
                    "saída, ou ele não acaba dentro da caixa seguinte".format(
                        self.marca[c], c))

    def _quedas(self):
        aprumo = [t for t in self.tubos
                  if t.Id in self.jus and t.Id not in self.col
                  and esg.a_prumo(t)]
        grupos = []
        for t in sorted(aprumo, key=lambda t: -self.conta[t.Id]):
            meu = esg.tipo_tubo(t) == "TQ"
            if not meu and _comprimento(t) < self.PRUMADA:
                continue
            p = _planta(t)
            if [g for g in grupos if g["raiz"] == self.raiz[t.Id]
                    and regras.distancia(g["p"], p) < MESMA_PRUMADA]:
                continue
            seus = [x for x in aprumo if self.raiz[x.Id] == self.raiz[t.Id]
                    and regras.distancia(_planta(x), p) < MESMA_PRUMADA]
            if not meu and not [x for x in seus if self.conta[x.Id]]:
                self.avisos.append(
                    "prumada sem aparelhos (id {}), não marcada: será "
                    "ventilação?".format(t.Id))
                continue
            grupos.append({"p": p, "raiz": self.raiz[t.Id], "tubos": seus})

        for g in grupos:
            com = [t for t in g["tubos"] if self.conta[t.Id]] or g["tubos"]
            g["base"] = max(com, key=lambda t: self.conta[t.Id])
            g["pe"] = [t for t in self._para_jusante(g["base"].Id)
                       if t.Id not in self.col]
            g["dono"] = g

        # Com desvio, o mesmo tubo de queda tem mais do que uma prumada
        for g in grupos:
            ids = set([t.Id for t in g["pe"]])
            for o in grupos:
                dele = [t for t in o["tubos"] if self.conta[t.Id]]
                if o is g or not [t for t in dele if t.Id in ids]:
                    continue
                if not [t for t in dele if t.Id not in ids]:
                    g["dono"] = o
        donos = []
        for g in grupos:
            d, passos = g, 0
            while d["dono"] is not d and passos < 50:
                d, passos = d["dono"], passos + 1
            g["fim"] = d
            if not [x for x in donos if x is d]:
                donos.append(d)

        # Se dois partilham o pé, fica para o que traz mais aparelhos
        for d in sorted(donos, key=lambda d: -self.conta[d["base"].Id]):
            d["todos"] = []
            vistos = set()
            for g in grupos:
                if g["fim"] is not d:
                    continue
                for t in g["tubos"] + g["pe"]:
                    if t.Id not in vistos and t.Id not in self.tq:
                        vistos.add(t.Id)
                        d["todos"].append(t)
            for t in d["todos"]:
                self.tq[t.Id] = None
            d["marca"] = esg.nome_queda(d["todos"], self.QUEDA)
            d["caixa"] = self.entra[d["raiz"]]

        def ordem(n):
            c = donos[n]["caixa"]
            return (self.ordem.index(c) if c in self.marca else 999,
                    -donos[n]["p"][1])

        chaves = sorted(range(len(donos)), key=ordem)
        marcas = proposta.numerar_quedas(
            dict([(n, donos[n]["marca"]) for n in chaves]), chaves,
            self.QUEDA)
        for n in chaves:
            for t in donos[n]["todos"]:
                self.tq[t.Id] = marcas[n]

    def _rni(self):
        meus = dict([(t.Id, t) for t in self.tubos
                     if self.conta.get(t.Id, 0) > 1
                     and t.Id not in self.col and t.Id not in self.tq])
        grupos = {}
        for i in meus:
            base = i
            for t in self._para_jusante(i):
                if t.Id not in meus:
                    break
                base = t.Id
            grupos.setdefault(base, []).append(meus[i])

        def destino(base):
            for t in self._para_jusante(base):
                if t.Id in self.tq:
                    return "TQ", self.tq[t.Id]
                break
            return "ED", self.marca.get(self.entra[self.raiz[base]], "")

        # Se já estiverem todos numerados, seguidos e sem repetir, ficam
        atuais = {}
        for b in grupos:
            nomes = set([esg.troco(t) for t in grupos[b]])
            if len(nomes) == 1 and _marca_valida(
                    list(nomes)[0], self.RAMAL):
                atuais[b] = list(nomes)[0]
        certos = sorted([proposta.marca(self.RAMAL, n + 1)
                         for n in range(len(grupos))])
        if sorted(atuais.values()) != certos:
            ordem = sorted(grupos, key=lambda b: (
                destino(b)[0] != "TQ", destino(b)[1], -_z(meus[b])))
            atuais = dict([(b, proposta.marca(self.RAMAL, n + 1))
                           for n, b in enumerate(ordem)])
        self.grupos_rni = dict([(atuais[b], destino(b)[1]) for b in grupos])
        for b in grupos:
            for t in grupos[b]:
                self.rni[t.Id] = atuais[b]

    # -------------------------------------------------- escrita

    def _por(self, e, nome, valor):
        p = (e.get_Parameter(BuiltInParameter.ALL_MODEL_MARK)
             if nome == "Mark" else e.LookupParameter(nome))
        if p is None:
            return False
        texto = p.StorageType == StorageType.String
        if (((p.AsString() or "") == valor) if texto
                else p.AsInteger() == valor):
            return True
        if p.IsReadOnly:
            raise Exception("Parâmetro bloqueado: {} (id {}).".format(
                nome, e.Id))
        p.Set(valor)
        self.mudados += 1
        return True

    def escrever(self):
        tirados = []
        for t in self.tubos:
            if t.Id in self.col:
                tipo, nome = "Colector", self.marca[self.col[t.Id]]
            elif t.Id in self.tq:
                tipo, nome = "Tubo de Queda", self.tq[t.Id]
                self.mudados += esg.limpar_mark(t)
            elif t.Id in self.rni:
                tipo, nome = "RNI", self.rni[t.Id]
            elif self.conta.get(t.Id, 0) and esg.tipo_tubo(t):
                # Estava marcado, mas só serve um aparelho
                tipo, nome = "", ""
                tirados.append(t)
            else:
                continue
            for x in ["Tubo de Queda", "Colector", "RNI"]:
                self._por(t, x, 1 if x == tipo else 0)
            self._por(t, "Troço", nome)
        if tirados:
            self.avisos.append("tubos que tinham marca e afinal são ramais "
                               "individuais, desmarcados: {}".format(
                                   _lista(tirados)))
        falta = set()
        for c in self.marca:
            e = self.caixas[c]
            topo = e.Location.Point.Z * PE
            self._por(e, "Mark", self.marca[c])
            for nome, z in [(COTA_TOPO, topo), (
                    COTA_FUNDO, topo - esg.altura_caixa(self.doc, e))]:
                p = e.LookupParameter(nome)
                if p is None or p.StorageType != StorageType.String:
                    falta.add(nome)
                else:
                    self._por(e, nome, "{:.2f}".format(z))
        for nome in sorted(falta):
            self.avisos.append("as caixas não têm o parâmetro de texto "
                               "{}".format(nome))

    def resumo(self):
        print("MARCAS DA REDE")
        print("Caixas: {}".format(", ".join(
            [self.marca[c] for c in self.ordem]) or "nenhuma"))
        print("Tubos de queda: {}".format(
            ", ".join(sorted(set(self.tq.values()))) or "nenhum"))
        print("RNI: {}".format(", ".join(
            ["{} (para {})".format(m, self.grupos_rni[m] or "ponta solta")
             for m in sorted(self.grupos_rni)]) or "nenhum"))
        print("{} parâmetros acertados".format(self.mudados) if self.mudados
              else "As marcas já estavam certas")
        print("")
