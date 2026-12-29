# -*- coding: utf-8 -*-
""" Marcas da rede pluvial: EP nas caixas e coletores, TQP nos tubos de queda
e RNP nos ramais não individuais. A leitura é a dos esgotos domésticos.
"""

import esgotos as esg
import esgotos_marcas
import pluviais as plu


class Marcas(esgotos_marcas.Marcas):

    SISTEMA = plu.SISTEMA
    CAIXA, QUEDA, RAMAL = "EP", "TQP", "RNP"
    PRUMADA = 1.0        # um tubo de queda pluvial pode ser curto

    def _entradas(self, caixa):
        return plu.ligacoes_caixa(self.doc, caixa)[1]

    def _finais(self, caixas):
        """Uma caixa de ramal e as que descarregam no terreno."""
        esgotos_marcas.Marcas._finais(self, caixas)
        return plu.caixas_finais(caixas)

    def _aviso_solto(self, tubo):
        """Um tubo de queda direto ao terreno acaba mesmo solto."""
        dele = self.caleiras_de(tubo)
        if not dele or [c for c in dele
                        if not esg.marcado(c, plu.PARAM_TERRENO)]:
            esgotos_marcas.Marcas._aviso_solto(self, tubo)

    def caleiras_de(self, raiz):
        return [self.el[i] for i in self.raiz if self.raiz[i] == raiz.Id
                and plu.e_caleira(self.el[i])]

    def _quedas(self):
        """O troço entre a caleira e a prumada também é tubo de queda."""
        esgotos_marcas.Marcas._quedas(self)
        for t in self.tubos:
            if (self.conta.get(t.Id, 0) != 1 or t.Id in self.tq
                    or t.Id in self.col):
                continue
            for j in self._para_jusante(t.Id):
                if self.conta[j.Id] != 1 or j.Id in self.col:
                    break
                if j.Id in self.tq:
                    self.tq[t.Id] = self.tq[j.Id]
                    break

    def queda_da_caleira(self, caleira):
        """TQP.nn onde a caleira descarrega; "" se ainda não houver."""
        if caleira.Id not in self.jus:
            return ""
        for t in self._para_jusante(caleira.Id):
            if t.Id in self.tq:
                return self.tq[t.Id]
        return ""
