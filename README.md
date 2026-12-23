# iDEALab.tab

Separador pyRevit para projetos de engenharia: estruturas, águas, esgotos e utilitários.

Este guia explica os **scripts de dimensionamento de águas** (painel `RPAE`, menu `Aguas`).

> Os scripts são uma ajuda ao cálculo. A verificação dos resultados e a responsabilidade do projeto são sempre do projetista.

## Resumo rápido

| Botão | O que faz | Altera |
|---|---|---|
| **1-Geral Nomenclatura** | Dá nome aos troços, conta dispositivos e soma caudais | Parâmetros |
| **2-Cálculo Águas** | Calcula caudal, diâmetro, velocidade e perdas de carga | Parâmetros |
| **3-Diâmetros Águas** | Coloca tubos, curvas, tês e válvulas no diâmetro certo | **Geometria do modelo** |
| **4-Exportar Cálculo Excel** | Cria o `Calculo_Aguas.xlsx` | Ficheiro Excel |

**Ordem de utilização: 1 → 2 → 3 → 2 → 4**

O 2 corre duas vezes: a primeira dá o diâmetro necessário; a segunda, depois do 3, dá as velocidades e perdas com os diâmetros finais.

## Instalação

1. Colocar a pasta `iDEALab.tab` dentro de uma pasta com nome terminado em `.extension`, por exemplo `IDL.extension`.
2. No pyRevit, em *Settings*, juntar a pasta que contém a `IDL.extension` às pastas de extensões.
3. Recarregar o pyRevit (*Reload*).

## Preparar o modelo

### 1. Nomes das redes

O nome do sistema (*System Name*) tem de começar por:

- `AF` para água fria, por exemplo `AF_Moradia`
- `AQ` para água quente, por exemplo `AQ_Moradia`

As outras redes são ignoradas. O texto depois do `_` dá o nome à folha do Excel. Redes `AF` e `AQ` com o mesmo texto ficam na mesma folha.

### 2. Parâmetros

Todos de instância. Os nomes têm de ser exatamente estes, com acentos.

**Tubos**

| Parâmetro | Tipo | Quem preenche |
|---|---|---|
| `Contador` | Sim/Não | **Utilizador** |
| `Zona` | Texto | Utilizador (pode ficar vazio) |
| `Troço` | Texto | Script 1 |
| `Nr Dispositivos` | Número | Script 1 |
| `Qacumulado` | Número | Script 1 (l/s) |
| `Qcal` | Número | Script 2 (l/s) |
| `Dcal` | Número | Script 2 (mm) |
| `D_interno` | Número | Script 2 (mm) |
| `Velocidade` | Número | Script 2 (m/s) |
| `J (m/m)` | Número | Script 2 |
| `JxL (m.c.a)` | Número | Script 2 |
| `Jacumulado (m.c.a)` | Número | Script 2 |

**Acessórios (Pipe Fittings)**

| Parâmetro | Tipo | Quem preenche |
|---|---|---|
| `No Principal` | Sim/Não | **Utilizador** |
| `Nó` | Texto | Script 1 (opcional) |

**Informações do projeto (Project Information)**, só para o script 4

| Parâmetro | Tipo |
|---|---|
| `Pressão Disponível (mca)` | Número |
| `Cota Abastecimento (m)` | Número |

### 3. O que marcar

- **Arranque da rede AF:** ativar `Contador` num único tubo de cada rede `AF`, o primeiro a seguir ao contador.
- **Nós principais:** ativar `No Principal` nos tês do percurso principal. Recebem letras (A, B, C...). Os restantes são derivações (A.1, A.2...).
- As redes `AQ` arrancam no termoacumulador e não precisam de `Contador`.

### 4. Famílias

- **Aparelhos:** cada conector de água tem o caudal instantâneo em **l/s** (valor fixo, *Preset*). Não usar *Fixture Units*, porque o Revit aplica a sua própria conversão.
- **Termoacumulador:** o nome do tipo tem de conter `Termoacumulador`. Tem um parâmetro de instância `Caudal`, associado ao conector de **água fria**. O script 1 preenche-o. Não o associar ao conector de água quente.
- **Curvas e tês:** precisam do parâmetro `Nominal Radius` editável, como o `M_Elbow - Generic` e o `M_Tee - Generic`.
- **Válvulas:** as famílias `Válvula Seccionamento` e `Válvula Retenção` precisam de um tipo por diâmetro, com o parâmetro de tipo `Connection Size`. Para juntar outras famílias, acrescentar o nome a `FAMILIAS_VALVULAS`, no script 3.

### 5. Verificar antes de correr

- A rede está toda ligada, sem pontas soltas.
- Cada rede `AQ` tem um só termoacumulador.
- A rede é ramificada. Redes em anel não são suportadas.

## Como funciona cada script

### 1-Geral Nomenclatura

1. Agrupa os elementos por rede e segue as ligações a partir da origem.
2. Conta os aparelhos a jusante de cada tubo e soma os caudais.
3. Dá nome aos troços no formato **jusante-montante**.

Exemplo: `A-CONTADOR` → `A.1-A` → `LV-A.1`. O último é o ramal do lavatório ligado ao nó A.1.

| Prefixo | Aparelho | Prefixo | Aparelho |
|---|---|---|---|
| `LV` | Lavatório | `BD` | Bidé |
| `LL` | Lava-louça | `MQ` | Máquina |
| `BA` | Banheira | `BDR` | Boca de rega |
| `CH` | Chuveiro | `P` | Piscina |
| `BR` | Sanita / autoclismo | `TA` | Termoacumulador |

`XX` indica um aparelho que o script não reconheceu pelo nome.

**Aparelhos iguais no mesmo nó:** quando dois ou mais aparelhos do mesmo tipo saem do mesmo tê, são numerados, por exemplo `BR1-G` e `BR2-G`. Assim cada ramal é um troço, com o seu comprimento e a sua perda. Com um só aparelho, o nome fica sem número.

**Água fria e quente no mesmo tubo:** cada aparelho entra **uma só vez** no caudal acumulado, com o maior valor entre fria e quente. Um lavatório de 0,10 l/s conta 0,10 no troço do contador, e não 0,20. Por isso, `Qacumulado` pode ser menor do que o `Flow` do Revit nos troços comuns. O termoacumulador conta como 1 dispositivo.

### 2-Cálculo Águas

**Caudal de cálculo**

- 1 dispositivo: `Qcal = Qacumulado`
- 2 ou mais, para nível de conforto médio, sem ultrapassar o `Qacumulado`:

| Qacumulado (l/s) | Qcal (l/s) |
|---|---|
| até 3,5 | 0,5469 × Qa^0,5137 |
| 3,5 a 25 | 0,5226 × Qa^0,5364 |
| 25 a 500 | 0,2525 × Qa^0,7587 |

**Diâmetro de cálculo:** `Dcal = √(1,273 × Q / v)`, com Q em m³/s e:

- v = 2,0 m/s nos ramais de 1 dispositivo
- v = 1,5 m/s nos troços comuns

**Perda de carga (Flamant):** `J = 4 × b × v^1,75 × D^-1,25`, com b = 0,000134 (plástico) e D em metros.

**Comprimento do tubo (L):** é medido pelo eixo e inclui o percurso dentro das curvas, tês, reduções e válvulas. É ligeiramente maior do que o `Length` do Revit, que termina na face do acessório. Nos tês, conta até ao centro (o nó).

**Perda no tubo:** `JxL = 1,5 × J × L`. O fator 1,5 junta 50% para perdas localizadas.

**Perdas fixas em equipamentos**

| Equipamento | Perda | Constante no `rpae.py` |
|---|---|---|
| Contador | 2,04 m.c.a (20 kPa) | `PERDA_CONTADOR` |
| Termoacumulador | 2,04 m.c.a (20 kPa) | `PERDA_TERMOACUMULADOR` |

São valores correntes. Se o fabricante ou a entidade gestora indicar outros, alterar no início do `rpae.py` e correr outra vez o script 2.

**Perda acumulada (`Jacumulado`):** soma de todas as perdas desde o contador até ao troço.

- Rede `AF`: contador + troços da AF
- Rede `AQ`: contador + troços da AF até ao termoacumulador + termoacumulador + troços da AQ

O script descobre sozinho que troço da AF alimenta cada termoacumulador, pelas ligações do modelo.

As fórmulas estão no ficheiro `rpae.py`.

### 3-Diâmetros Águas

1. Escolhe o menor DN disponível no próprio tipo de tubo com diâmetro interior igual ou superior ao `Dcal`, sem tolerância. Tanto aumenta como reduz.
2. Mostra a lista de alterações e pede confirmação.
3. Muda os tubos, depois as curvas e os tês (pelo maior tubo ligado) e por fim o tipo das válvulas.
4. Confirma que não se perderam ligações. Se algo falhar, desfaz tudo.

As reduções são colocadas pelo Revit. O acessório `Contador` não é alterado e tem de ser escolhido pelo projetista.

### 4-Exportar Cálculo Excel

Grava o ficheiro `Calculo_Aguas.xlsx`, substituindo o anterior. O ficheiro tem de estar fechado no Excel. Não altera o modelo.

- Uma folha por conjunto de redes (o texto depois do `_` no nome do sistema).
- **Uma linha por troço**, mesmo que tenha vários tubos: o `Ltroço` e o `JxL` são a soma de todos.
- Se um troço passar por mais do que um piso, usa a cota mais alta, que é a mais desfavorável.

O modelo tem de estar gravado nesta estrutura de pastas:

```
<pasta mãe>/
├── 02-BIM_MODELS/
│   └── modelo.rvt
└── 03-DISCIPLINE_FOLDERS/
    └── PH-Aguas e Esgotos/
        └── WS - Abastecimento Água/
            └── Calculo_Aguas.xlsx
```

**Pressão verificada** = pressão disponível − (perda acumulada + diferença de cota)

A perda acumulada já inclui o contador e, na água quente, a rede AF e o termoacumulador. A diferença de cota é a cota do piso menos a cota de abastecimento, mais 2 m para a altura do dispositivo.

## Problemas frequentes

| Mensagem ou sintoma | Causa provável |
|---|---|
| `Faltam parâmetros nos tubos` | Criar no Revit os parâmetros indicados |
| `tubos sem Troço, Nr Dispositivos ou Qacumulado` | Correr o script 1 e verificar as ligações |
| `tubos sem Troço ou sem Dcal` | Correr os scripts 1 e 2 |
| `AVISO: tubos sem ligação à origem` | Há uma parte da rede desligada |
| Troços com nomes estranhos na AF | Falta marcar `Contador` ou `No Principal` |
| Caudal errado | Conector do aparelho em *Fixture Units* ou com caudal 0 |
| `não tem tipo de ... mm` | Criar esse diâmetro na família da válvula |
| `Não foi encontrada a rede AF que alimenta o termoacumulador` | Ligar a entrada de água fria do termoacumulador a uma rede `AF` |
| `Não foi possível gravar ... Fechar o ficheiro no Excel` | O `Calculo_Aguas.xlsx` está aberto, ou falta a pasta de destino |
| O script 4 falha no início | Faltam os parâmetros em *Project Information* |

Para anular um script, usar Ctrl+Z no Revit.

## Limitações conhecidas

- **Curvas, tês e válvulas:** as perdas localizadas são estimadas em 50% das contínuas, e não peça a peça. Em percursos curtos com muitas curvas podem ser superiores.
- **Outros equipamentos:** válvulas redutoras, filtros ou tratamento de água não estão incluídos.
- **Produção de água quente:** só são reconhecidos aparelhos com `Termoacumulador` no nome do tipo.
- **Pressão mínima:** o Excel calcula a pressão, mas não avisa se for insuficiente.
- **Dim Esgotos** (botão antigo, fora do menu): a velocidade, a tensão de arrastamento e o h/D saem errados por um problema de unidades, e pode parar com erro nos acessórios. Usar o menu `Esgotos`.
- Os botões `Dim Aguas` e `Relatorio Aguas`, sem número, são versões antigas. Não usar.

## Esgotos (menu `Esgotos`)

> Primeira versão, testada só com uma rede simulada, fora do Revit. Experimentar numa cópia do modelo.

| Botão | O que faz | Altera |
|---|---|---|
| **1-Traçado Esgotos** | Liga as caixas já colocadas à última, calcula as cotas, traça os ramais por compartimento e desenha os eixos | Só linhas de modelo |
| **2-Cálculo Esgotos** | Caudal das caixas, `Qcal`, `Dcal`, `Velocidade`, `Tensao Arrastamento` e `h/d` | Parâmetros |
| **3-Diâmetros Esgotos** | Muda tubos, acessórios e o `Diâmetro` das caixas | **Geometria do modelo** |

**Ordem: 1 → modelar os tubos → 2 → 3 → 2**

**Preparar o modelo**

- Tubos com o tipo de sistema `Sanitary` e marcados como `Tubo de Queda`, `RNI` ou `Colector`. Os tubos de queda e RNI precisam de `Troço`.
- Em cada caixa, só o tubo de **saída** fica ligado ao conector. Os de entrada tocam na caixa, sem estarem ligados.
- O script 1 assume que o ponto de inserção da caixa está na tampa.
- As caixas e os tubos de queda são colocados pelo projetista antes do script 1.
- Os compartimentos vêm do *Room* ou do *Space* de cada aparelho. Sem eles, os aparelhos são agrupados pela distância (2 m) e o script avisa.
- O caudal e o DN de cada aparelho vêm do nome da família ou do type (sanita, lavatório, chuveiro, máquina...).

**Regras**

- Mínimos: tubos de queda 110, coletores 125, ramais individuais pelo anexo XIV do DR 23/95.
- Ramais individuais verificados a meia secção (art. 214.º), por isso podem ficar acima do mínimo. Para usar secção cheia, pôr `RAMAL_MEIA_SECCAO = False`.
- O DN não diminui para jusante e é constante em cada tubo de queda. Os ramais individuais só aumentam, nunca reduzem.
- Traçado a 2%, com aviso acima de 4% e acima de 15 m entre caixas.
- A altura da caixa é arredondada para baixo, de 5 em 5 cm, para a inclinação nunca ficar abaixo da pretendida.

**Cálculo** (páginas de: Vítor Pedroso, *Manual dos Sistemas Prediais de Distribuição e Drenagem de Águas*)

- Caudal de cálculo (p. 272): até 2 aparelhos, igual ao acumulado. Com mais, a curva do regulamento.
- Uso simultâneo (p. 272): em balneários, internatos e quartéis, os aparelhos contam por inteiro. Ligar o parâmetro Sim/Não `Uso Simultaneo` no aparelho ou no *Room* (o do aparelho vale mais). Sem ele, conta como habitação, e o script avisa se o *Room* tiver "Balneário" no nome.
- Taxa de ocupação dos tubos de queda, só com ventilação primária (p. 279): 1/5 em DN90, 1/6 em DN110 e DN125, 1/7 acima. Se passar, o script avisa e propõe o DN que chega. O valor é gravado em `Taxa Ocupacao`, se o parâmetro existir (Número, facultativo).
- Autolimpeza dos coletores (p. 273): aviso abaixo de 2,45 Pa ou de 0,6 m/s.
- Tubo de queda até à face da caixa (p. 229-231): no máximo 10 x DN. O script 1 avisa.
- Mais prudente do que o livro: rugosidade 100 em vez de 120 no PVC, e RNI calculados sempre a 1%.

**Traçado dos ramais**

- Piso mais baixo: até à caixa mais próxima. Outros pisos: pelo teto falso, até ao tubo de queda mais próximo.
- Em cada compartimento, um ramal para as águas de sabão e outro só para as sanitas. Com uma só sanita, o ramal é individual.
- Um aparelho de sabão sozinho, como uma máquina no corredor, junta-se ao ramal de sabão mais próximo, até 2,5 m.
- Ligações a 45°. Os ramais desviam-se uns dos outros e dos coletores; se não for possível, o script avisa. Afastamento mínimo entre eixos: 12 cm.
- Tudo o que chega a uma caixa (ramais, tubos de queda e coletores) entra pela metade de trás: nunca a menos de 90° da saída. Na última caixa, só é verificado se o tubo de saída já estiver modelado.
- No tubo de queda, sanitas e águas de sabão entram a alturas diferentes ou com forquilha até 45° (art. 218.º).

**Numeração das caixas**

- De montante para jusante: C1 é a primeira e a última caixa tem o maior número. Nenhuma caixa descarrega numa com número menor.
- Com vários ramos, começa pelo que tem a caixa mais a norte (Y do modelo) e numera-o até ao fim antes de passar ao seguinte.

**Critérios para colocar caixas e tubos de queda** (ainda à mão)

- Tubos de queda: um por zona de águas, junto à parede exterior e o mais perto possível das sanitas; a descer por um canto do piso de baixo, fora de vãos, bancadas e circulação.
- Caixas: no exterior, em frente a cada zona de águas ou tubo de queda, e em cada mudança de direção. Colocá-las um pouco a jusante dos aparelhos que servem, para os ramais entrarem pela metade de trás.
- Coletores: à volta do edifício, afastados de paredes, pilares e alpendres, com 15 m no máximo entre caixas.

**Ainda não faz:** criar os tubos, criar os types das caixas por altura, propor a posição das caixas e dos tubos de queda, desviar de paredes, vigas e sapatas, e pluviais.

Os critérios estão no início do `rpae_esgotos.py`; os nomes de famílias e parâmetros, no início do `esgotos.py`.

## Para quem mexe no código

| Ficheiro | Conteúdo |
|---|---|
| `classes.py` | Classes comuns: `Pipes`, `WaterPipes` (águas), `SewagePipes` (esgotos), etc. |
| `rpae.py` | Fórmulas de cálculo, sem dependência do Revit |
| `RPAE.Panel/Aguas.pulldown/` | Um botão por pasta |
| `_backup/` | Versões anteriores dos scripts, por data |

- Os scripts passam dados entre si através dos parâmetros dos tubos. Cada parâmetro é escrito por um só script (ver a tabela de parâmetros).
- Antes de substituir um script, guardar a versão anterior em `_backup/AAAA-MM-DD/`.
- Testar sempre numa cópia do modelo.

## Referências

- Decreto Regulamentar n.º 23/95, de 23 de agosto. Confirmar a redação em vigor antes de cada projeto.

Autor dos scripts: João Ferreira, OE n.º 86233
