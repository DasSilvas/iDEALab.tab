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

> Os cinco botões já correram no Revit 2027, numa cópia de um modelo (moradia de dois pisos, 19 aparelhos). Falta experimentar noutros projetos: aí, começar por "Só marcar com linhas". Usar sempre uma cópia.

| Botão | O que faz | Altera |
|---|---|---|
| **1-Traçado Esgotos** | A partir dos aparelhos e da caixa de ramal, propõe tubos de queda, caixas e coletores. Depois de confirmar, só marca com linhas ou cria-os | Linhas; caixas e tubos, se confirmado |
| **2-Cálculo Esgotos** | Marca a rede (caixas, coletores, tubos de queda e RNI) e calcula caudal das caixas, `Qcal`, `Dcal`, `Velocidade`, `Tensao Arrastamento` e `h/d` | Parâmetros |
| **3-Diâmetros Esgotos** | Muda tubos, acessórios e o `Diâmetro` das caixas | **Geometria do modelo** |
| **4-Apagar Rede** | Apaga o que o botão 1 criou, para voltar a traçar. Pode manter as caixas, os tubos de queda ou ambos, e voltar a pôr as guias dos RNI | **Apaga elementos** |
| **5-Relatório Esgotos** | Exporta para Excel os RNI, os tubos de queda e os coletores, com o que chega a cada um | Nada |

**Ordem: 1 → acabar o que ficar em linhas → 2 → 5.** Os DN já saem certos do botão 1; o 3 (e outra vez o 2) só é preciso se a rede for alterada à mão.

**Rede modelada à mão: 2 → 3 → 2.** Não é preciso correr o botão 1. O 2 marca a rede pelas ligações, sem mexer na geometria:

- Coletor: do conector de saída de uma caixa até à caixa seguinte, com o nome da primeira.
- Tubo de queda: tubos a prumo com mais de 2 m e com aparelhos (ou já marcados), a parte de cima e o pé até à caixa. Pode ter desvios. Quem já tem TQ.nn no `Troço` fica com ele.
- RNI: tubos que servem dois ou mais aparelhos, até ao tubo de queda ou à caixa. Se já estiverem numerados de seguida, ficam como estão.
- Caixas: `Mark` de montante para jusante e as duas cotas. A caixa pública não é numerada.
- Um tubo marcado que afinal só serve um aparelho é desmarcado, e a lista diz quais.
- Avisa do que não chega a uma caixa, das caixas sem ligação à caixa de ramal e das prumadas sem aparelhos (ventilação).

**Relatório em Excel (botão 5)**

- Só exporta o que o botão 2 preencheu, sem voltar a calcular. Se a rede tiver mudado ou faltar o cálculo, pára e pede o botão 2.
- Uma folha por tipo: RNI, tubos de queda e coletores. Caudais em l/min.
- Cada elemento mostra os afluentes, com o compartimento e o caudal. Cada aparelho e cada elemento aparece uma só vez, onde entra primeiro: a retrete aparece no RNI, e o RNI no tubo de queda.
- Os valores são os do tubo com mais caudal do elemento, sem contar as descidas a 45°.
- Grava `Calculo_Esgotos.xlsx` em `03-DISCIPLINE_FOLDERS\PH-Aguas e Esgotos\DR - Esgoto Doméstico`. Se a pasta não existir, pergunta onde.
- Pinta a vermelho o que não cumpre: h/D, inclinação, velocidade e arrastamento dos coletores, e taxa de ocupação. Os limites estão por baixo de cada tabela.
- Avisa se os afluentes não somarem o Qacumulado e se houver aparelhos por ligar.

**Escolher por onde passa um RNI: desenhar uma guia → 1**

- A guia são tubos simples, sistema `Sanitary`, com `RNI` ligado e sem aparelhos ligados. A direito, sem inclinação nem DN certos. Nos de sanitas, ligar também `Aguas Negras` (Sim/Não nos tubos); desligado é de águas de sabão.
- Uma só linha por guia, sem os ramais dos aparelhos, com cantos de 45° ou 90°. Desenha-se perto da cota do piso que serve. A ponta a jusante fica a menos de 3 m do tubo de queda.
- O botão 1 junta-lhe os aparelhos do mesmo tipo e do mesmo piso, por ligar, a menos de 3 m, e troca a guia pelo RNI certo: DN, 2%, altura, forquilhas a 45°, bocas de limpeza e ligação ao tubo de queda.
- Se a guia correr por dentro de paredes, tenta primeiro a parede, com as mesmas regras; senão vai por baixo da laje, por esse percurso.
- O ramal começa no aparelho mais a montante: a guia é encurtada ou prolongada até ele. O último troço pode deslocar-se até 30 cm, para acertar no eixo do tubo de queda.
- Se a guia não servir, fica no modelo, os aparelhos dela ficam por ligar e a lista diz porquê.
- Um RNI com aparelhos ligados é rede feita: o botão 1 não lhe toca.
- Para mudar o percurso: botão 4, "Voltar a pôr as guias", mover a guia e correr o 1.

**Voltar a traçar: 4 → mover caixas ou tubos de queda, ou mudar a parede no link → 1**

- O botão 4 só apaga o que o botão 1 criou: cada elemento leva uma marca invisível. Ficam a caixa de ramal, a caixa pública, os aparelhos e o que foi colocado à mão. Redes criadas antes de 27/12/2026 não têm a marca: apagam-se à mão.
- Um tubo de queda mantido fica só com a prumada e a marca TQ.nn; o botão 1 volta a fazer-lhe o pé e as entradas.

**Preparar o modelo**

- Tubos com o tipo de sistema `Sanitary` e marcados como `Tubo de Queda`, `RNI` ou `Colector`. Os tubos de queda e RNI precisam de `Troço`.
- Em cada caixa, só o tubo de **saída** fica ligado ao conector. Os de entrada tocam na caixa, sem estarem ligados.
- O script 1 assume que o ponto de inserção da caixa está na tampa.
- Colocar a última caixa, com a altura certa e o conector virado para a rua, e ligar nela o parâmetro Sim/Não `Caixa de Ramal`.
- Se a caixa da rede pública também estiver modelada, ligar nela só `Caixa Publica`: recebe o tubo da caixa de ramal e não é numerada nem mexida.
- As caixas e os tubos de queda já colocados ficam onde estão: o script 1 propõe só o que falta.
- Tubo de queda modelado: se o DN for menor do que o do cálculo, o script 1 aumenta-o antes de ligar os ramais; se for maior, fica até DN125; acima disso passa para o do cálculo, porque não há forquilhas a 45°. Se já tiver ramais ligados, não lhe mexe e avisa: usar o 2 e o 3.
- Tubo de queda com desvio: ligar as prumadas com as curvas. Conta como um só; em cada piso, os ramais vão à prumada que lá passa.
- A arquitetura vem do link carregado: *Rooms* da última fase, paredes com *Function* = Exterior, vãos, lajes e toposolid. O que está demolido não conta.
- O caudal de cada aparelho vem do nome da família ou do type (sanita, lavatório, chuveiro, máquina...). O DN mínimo vem do conector.

**Regras**

- Mínimos: tubos de queda 110, coletores 125, ramais individuais pelo anexo XIV do DR 23/95.
- Ramais individuais verificados a meia secção (art. 214.º), por isso podem ficar acima do mínimo. Para usar secção cheia, pôr `RAMAL_MEIA_SECCAO = False`.
- O DN não diminui para jusante e é constante em cada tubo de queda. Os ramais individuais só aumentam, nunca reduzem.
- Traçado a 2%, com aviso acima de 4% e acima de 15 m entre caixas.
- A altura da caixa é arredondada para baixo, de 5 em 5 cm, para a inclinação nunca ficar abaixo da pretendida.

**Cálculo** (páginas de: Vítor Pedroso, *Manual dos Sistemas Prediais de Distribuição e Drenagem de Águas*)

- Caudal de cálculo (p. 272): até 2 aparelhos, igual ao acumulado. Com mais, a curva do regulamento.
- Uso simultâneo (p. 272): em balneários, internatos e quartéis, os aparelhos contam por inteiro. Os aparelhos num *Room* com "Balneário" no nome contam assim. O parâmetro Sim/Não `Uso Simultaneo`, no aparelho, vale mais do que o nome.
- Taxa de ocupação dos tubos de queda, só com ventilação primária (p. 279): 1/5 em DN90, 1/6 em DN110 e DN125, 1/7 acima. Se passar, o script avisa e propõe o DN que chega. O valor é gravado em `Taxa Ocupacao`, se o parâmetro existir (Número, facultativo).
- Autolimpeza dos coletores (p. 273): aviso abaixo de 2,45 Pa ou de 0,6 m/s.
- Tubo de queda até à face da caixa (p. 229-231): no máximo 10 x DN. O script 1 avisa.
- Mais prudente do que o livro: rugosidade 100 em vez de 120 no PVC. Os RNI contam com a inclinação que têm.

**Traçado dos ramais**

- Piso mais baixo: até à caixa mais próxima. Outros pisos: pelo teto falso, até ao tubo de queda mais próximo.
- Em cada compartimento, um ramal para as águas de sabão e outro só para as sanitas. Com uma só sanita, o ramal é individual.
- Um aparelho de sabão sozinho, como uma máquina no corredor, junta-se ao ramal de sabão mais próximo, até 2,5 m.
- Ligações a 45°. Os ramais desviam-se uns dos outros e dos coletores; se não for possível, o script avisa. Afastamento mínimo entre eixos: 12 cm.
- Tudo o que chega a uma caixa (ramais, tubos de queda e coletores) entra pela metade de trás: nunca a menos de 90° da saída. Na última caixa, só é verificado se o tubo de saída já estiver modelado.
- No tubo de queda, sanitas e águas de sabão entram a alturas diferentes ou com forquilha até 45° (art. 218.º).

**Marcas e parâmetros que os scripts 1 e 2 preenchem**

| Elemento | `Mark` | `Troço` | Sim/Não | Outros |
|---|---|---|---|---|
| Caixa | ED.01 | - | - | `Cota de Topo da Caixa`, `Cota de Fundo da Caixa` |
| Tubo que sai da caixa | - | ED.01 | `Colector` | Tipo PVC, sistema Sanitary |
| Tubo de queda, toda a prumada e o pé até à caixa | - | TQ.01 | `Tubo de Queda` | Tipo PVC, sistema Sanitary |
| Ramal não individual, a partir da primeira junção | - | RNI.01 | `RNI`; nos de sanitas, `Aguas Negras`, se existir | Tipo PVC, sistema Sanitary |

- As caixas são numeradas de montante para jusante: a última tem o maior número. Com vários ramos, começa pelo que tem a caixa mais a norte.
- Um tubo de queda que já tenha TQ.nn no `Troço` fica com ele. Se só o tiver no `Mark`, passa para o `Troço` e o `Mark` fica vazio, para não repetir a informação.
- Se a rede não couber com a altura da caixa de ramal, ou se o tubo até à caixa pública passar de 4%, o script propõe a altura certa e, com um sim, troca o type da caixa no mesmo sítio.
- Um ramal que o Revit não consiga montar fica em linhas, com o motivo na lista.
- O topo do tubo de queda leva uma tampa: com as duas pontas abertas, o Revit não passa o caudal.

**Como escolhe os sítios**

- Tubos de queda: um por zona de águas, embebido no eixo de uma parede exterior que exista em todos os pisos, a 20 cm ou mais de janelas e portas. De preferência num canto, fora de quartos e salas. Se um que já modelaste ficar longe de mais do exterior (10 x DN), a caixa dele vai para dentro de casa, ao lado, longe de paredes e aparelhos e de preferência fora de quartos, salas e cozinha.
- Saída na cobertura (art. 233.º, n.º 5): 0,60 m acima da cobertura ou da platibanda (o mínimo é 0,50); 2,00 m se for terraço; e 1,00 m acima das vergas de portas e janelas a menos de 4 m. Um tubo de queda modelado que fique abaixo é prolongado; mais alto, fica. As chaminés não se leem: confirmar à mão.
- Terraço: um *Room* com "Terraço" ou "Varanda" no nome, no link ou no modelo, à cota da cobertura (tolerância de 0,60 m) e com o tubo de queda dentro ou até 0,60 m do limite. Sem *Room*, conta como cobertura normal. Estes *Rooms* não contam como casa.
- O script 2 verifica as saídas, também numa rede modelada à mão, e avisa quanto falta e qual a regra. Aí conta o mínimo do regulamento, 0,50 m.
- Lavatórios, máquinas, lava-louças e bidés dos pisos de cima: pela parede do próprio piso, até DN75, com 2% e, se não chegar, 3 ou 4%. Só vão pelo teto se a parede for fina de mais, se já levar outro ramal ou se não houver percurso; a lista diz o motivo. Os que ficam lado a lado vão todos pela parede ou nenhum.
- Sanitas dos pisos de cima: também pela parede, se a espessura chegar. Uma sozinha entra na parede do tubo de queda; várias levam um ramal reto por trás, com as entradas a 45° na horizontal (cerca de 27 cm para DN110). Se não couberem, a lista diz a espessura que falta e quanto o ramal das águas de sabão podia subir. O script nunca altera a parede.
- Restantes ramais dos pisos de cima: por baixo da laje, com junções a 45°. No mesmo tubo de queda, as sanitas entram 28 cm acima das águas de sabão.
- Bocas de limpeza: em cada RNI, uma na ponta a montante e uma em cada mudança de direção. A curva dá lugar a uma forquilha a 45° com tampão, alinhada com o troço a jusante. Se não houver espaço, o script diz.
- Altura para o teto falso: por compartimento, a parte de baixo do tubo mais baixo e, se houver teto no link, se cabe.
- Todos os ramais entram no tubo de queda a descer a 45°. As distâncias entre peças são as medidas da Plimat (`FORQUILHAS`, `CURVA_45` e `CURVA_90` no `rpae_esgotos.py`).
- Aparelhos com saída na parede: se o tubo descer logo atrás, a primeira curva é a `M_Elbow - Generic`, porque a boca da Plimat ficava de fora. Nas quantidades, conta como uma curva de 90° do mesmo DN. Sem essa família no modelo, usa a da Plimat.
- Não se usa DN63, porque não há acessórios: passa a DN75. Os diâmetros interiores são os da Série B (EN 1329), com parede de 3,0 a 3,2 mm; o tipo de tubo do modelo deve ter esse segmento.
- Caixas: a inclinação é a do tubo, de face a face, e não a distância entre centros. Se os degraus de 5 cm a fizerem passar de 4%, aceita-se menos de 2%, nunca menos de 1%.
- Caixas: fora da casa, a 10 x DN no máximo do tubo de queda, com entradas a 90° ou mais e troços retos até 15 m. Procuram-se até 3 m de cada fachada e no prolongamento dessa faixa até à caixa de ramal. Os coletores vão de preferência paralelos às fachadas e afastados da casa; só o último troço pode ir enviesado. Os pesos estão no início do `rpae_proposta.py`.
- As caixas já no modelo ficam onde estão e o script liga-as; só põe outra se for preciso (mais de 15 m ou ângulo inferior a 90°).
- Ao correr outra vez, as caixas são renumeradas de montante para jusante, com o `Mark`, as cotas e o `Troço` do tubo de saída. Os RNI também; um tubo de queda que já tenha TQ.nn no `Troço` fica com ele.
- Na janela, antes de criar, aparecem os avisos que obrigam a decidir: tubo de queda a mais de 10 x DN da caixa, entrada a menos de 90°, coletor que já não chega à caixa seguinte e caixa que não recebe nada.
- Depois de mover ou apagar caixas numa rede já criada: botão 4 a manter as caixas, e só depois o botão 1.
- Sem toposolid, a tampa das caixas novas fica 0,02 m abaixo do piso 0.
- Coletores: nascem com o DN calculado, no mínimo 125.
- Piso térreo: cada aparelho vai a direito até à caixa, sem curvas. As guias de RNI não se aplicam aqui.
- Não vê sapatas, vigas, nem redes existentes.

**Ainda não faz:** bocas de limpeza nos tubos de queda, caixas de pavimento, cruzamento com vigas e sapatas.

Os critérios estão no início do `rpae_esgotos.py` e do `rpae_proposta.py`; os nomes de famílias e parâmetros, no início do `esgotos.py`.

## Pluviais (menu `Pluviais`)

> Testado num só modelo, no Revit 2027. Usar primeiro numa cópia.

| Botão | O que faz | Altera |
|---|---|---|
| **1-Traçado Pluviais** | Das caleiras à última caixa: cria logo tubos de queda, caixas e coletores, já dimensionados, e faz o cálculo do 2 | **Cria caixas e tubos** |
| **2-Cálculo Pluviais** | Lê as áreas, calcula as caleiras, marca a rede e preenche os parâmetros. Sem tubos, só as caleiras | Parâmetros |
| **3-Diâmetros Pluviais** | Acerta os diâmetros pelo cálculo e pelos mínimos e volta a calcular. Só é preciso numa rede feita ou mudada à mão | **Tubos, peças, caixas e caleiras** |
| **4-Apagar Rede Pluvial** | Apaga só o que o 1 criou; pode manter as caixas. Caleiras, áreas e última caixa ficam | **Apaga elementos** |
| **5-Relatório Pluviais** | Exporta `Calculo_Pluviais.xlsx`: dados da chuva, caleiras, tubos de queda e coletores | Nada |

**Ordem:** 1 → 5. Para refazer: 4 → mover caleiras ou caixas → 1. Rede feita ou mudada à mão: 2 → 3 → 5. O 1 leva cerca de 1 minuto.

**Como o botão 1 traça**

- O tubo de queda nasce na caleira. Se ela já estiver na parede exterior, desce a direito; se estiver no beirado, desce 0,15 m e vai quase na horizontal, a 2%, até ao eixo da parede (até 0,90 m, 10 x DN).
- Se o tubo passar numa porta ou janela, muda a descarga ao longo da caleira para o sítio livre mais próximo, e diz quanto. Se não houver, deixa-a onde está e avisa. O botão 4 não a repõe.
- Caixas fora de casa, até 15 m, com altura de 5 em 5 cm e no mínimo 0,40 m. Desvia-se das caixas e dos tubos domésticos já modelados.
- Coletores entre 1 e 4%, o mais perto possível de 2%. Se for preciso para caber, ou por causa dos cruzamentos, a última caixa sobe ou desce até 0,60 m, e avisa.
- **Pluviais por cima dos domésticos, sempre que possível.** É critério do gabinete: o DR 23/95 não fixa a ordem. Pode traçar-se primeiro uma rede ou a outra: a segunda adapta-se à primeira. O 1 dos pluviais pode encurtar percursos, passando mais por baixo da casa; o 1 dos esgotos pode propor uma caixa de ramal mais funda. O que não der fica nos avisos.
- **Em planta, pluviais por fora e domésticos junto à casa, sempre que possível.** Também é critério do gabinete: para redes prediais não se encontrou regra. A regra do doméstico à direita do pluvial (DR 23/95, art. 136.º, n.º 5) é das redes públicas. Se os pluviais forem traçados primeiro, deixam 2,40 m junto à casa para os domésticos. Um coletor com mais de 3 m do lado errado aparece nos avisos.
- `Descarga Terreno` ligado na caleira: o tubo sai da parede 0,20 m acima do solo, sem caixa.
- Os critérios estão no início do `rpae_pluviais_tracado.py`.

**Como o botão 3 muda os diâmetros**

- Precisa do cálculo em dia: se a rede mudou, pede o botão 2.
- Um tubo de queda com o DN errado é refeito pelos mesmos pontos, com as curvas e a redução certas. Se receber mais do que uma caleira, muda no sítio.
- O tubo de queda nunca fica abaixo do DN da caleira. Para o aumentar, mudar o `Diâmetro` da caleira e correr 2 → 3.
- Se alguma ligação se perder, desfaz tudo.

**Relatório (botão 5)**

- Só exporta o que está no modelo. Se o cálculo não estiver em dia, pede o botão 2.
- Os pés que contam como coletor vão nas últimas colunas dos tubos de queda. A folha RNP só aparece se houver.
- Grava na pasta dos pluviais do projeto (`SR - Esgoto Pluvial`, em `PH-Aguas e Esgotos`); se não existir, pergunta onde.

**O que o modelo precisa**

| O quê | Como |
|---|---|
| Áreas | Area Plan com nome a começar por `EP_Drenar`; uma área por caleira, até ao beirado |
| Caleira | Família `EP FVPS - Descarga Caleira`, uma dentro de cada área, onde nasce o tubo de queda |
| Type da caleira | `Caleira_Diametro` (meia cana) ou `Caleira_Largura` e `Caleira_Altura` (retangular, com diâmetro 0), e `Ks` |
| Instância da caleira | `Caudal` (associado aos Fixture Units do conector), `Area Drenada`, `Altura Água`, `Capacidade` e `Inclinacao` em % (0 conta como 1%) |
| Caixas | As dos esgotos, com `Pluvial` ligado. A última tem `Caixa de Ramal` ou `Descarga Terreno` |
| Tubo direto ao terreno | `Descarga Terreno` ligado na caleira |
| Tubos | Sistema `Pluvial`, com `Troço`, `Tubo de Queda`, `RNI`, `Colector`, `Qcal` e `Dcal` |

**Marcas:** EP.nn nas caixas e no `Troço` dos coletores, TQP.nn nos tubos de queda e no nome da área, RNP.nn nos ramais não individuais.

**Contas** (Vítor Pedroso, cap. IV, e DR 23/95)

- Região A, 10 anos, 5 minutos e meia secção. Para mudar num projeto, usar o botão `Dados do Projeto` ou preencher em *Project Information* (parâmetros no `IDL_SHARED_PARAMETERS.txt`) `Pluvial Regiao` (A, B ou C), `Pluvial Retorno` (anos) ou `Pluvial Seccao Cheia` (Sim/Não).
- Caleira: água até 7/10 da altura. A área é cortada na posição da família, e conta o lado que traz mais água.
- Tubo de queda: DN90 no mínimo. `Altura Água` é a que se forma por cima da boca, com entrada cónica; não pode passar dos 7/10 da caleira. `Dcal` é o diâmetro que as contas pedem.
- Pé do tubo de queda: com mais de 10 x DN, da prumada à face da caixa, conta como coletor. Leva DN110 no mínimo (o regulamento pede 100, que não há em PVC) e nunca menos do que o tubo de queda. O botão 2 calcula-o como coletor.
- Sem velocidade, arrastamento nem h/D: nem o DR 23/95 nem o VP os pedem nos pluviais. Esses três parâmetros ficam a 0. A secção verifica-se comparando o `Dcal` com o diâmetro interior do tubo.
- Coletores que saem das caixas: DN125 no mínimo, Ks 100, 1 a 4%.

**Os botões dos esgotos ignoram a rede pluvial:** as famílias com nome começado por `EP ` e as caixas com `Pluvial` ligado. Só o 1-Traçado a lê, para passar por baixo dela.

Os critérios estão no início do `rpae_pluviais.py`; os nomes, no início do `pluviais.py`.

## Dados do projeto (botão `Dados do Projeto`)

Uma janela para preencher os dados do projeto e do cliente, os campos do Revit para os carimbos, a cota e a pressão de abastecimento e os três dados dos pluviais. Ficam em *Project Information*, onde também se podem mudar à mão. Só grava o que mudou. Um parâmetro que falte no modelo aparece como "não existe neste modelo".

Os campos estão na lista `GRUPOS`, no início do `dados_projeto.py`.

## Nuvem de pontos (painel `WIP`, botão `Nuvem de Pontos`)

> Em desenvolvimento. Testado só com um edifício simulado, fora do Revit. Falta correr no Revit com uma nuvem real: usar sempre uma cópia do modelo.

Lê a nuvem RCP/RCS colocada no modelo, mostra o que encontrou e só depois pergunta o que modelar: níveis, paredes, pavimentos, tetos, portas e janelas.

1. Colocar a nuvem no modelo, com a cota 0 certa.
2. Numa vista 3D, ligar a *Section Box* à volta do edifício e deixar essa vista ativa. É facultativo, mas muito mais rápido em nuvens grandes.
3. Carregar uma família de portas e uma de janelas, com largura e altura no tipo.
4. Correr o botão. Sem escolher nada na última janela, fica só a deteção e o modelo não é alterado.

**Como deteta**

- Níveis: planos horizontais com área. Um nível que já exista a menos de 5 cm é aproveitado.
- Paredes: pares de faces paralelas a 7 a 60 cm, num corte acima de 2,15 m, para fugir a portas e móveis. Também paredes oblíquas. Com uma só face lida, usa a espessura que se indicar.
- Portas e janelas: aberturas no alçado de cada parede. Uma abertura vista só numa face, sem ombreiras, fica "a confirmar", porque pode ser a sombra de um móvel.
- Pavimentos: um por piso, pela face exterior das paredes. Tetos: um por compartimento, à altura lida.

**O que cria**

- Tipos com o prefixo `NP_` quando não há um com a mesma espessura ou medidas. Portas e janelas são arredondadas a 5 cm e paredes a 1 cm.
- Todos os elementos, menos os níveis, levam `Nuvem de Pontos` nos *Comments*. Ao correr outra vez, o botão pergunta se os apaga. Um só Ctrl+Z desfaz tudo.

**Ainda não faz:** paredes curvas, com espessura variável ou inclinadas, tetos inclinados, aberturas de escadas nas lajes, coberturas, pilares e vigas, vãos até ao teto (só os lista) e o sentido de abertura das portas.

Os critérios estão no início do `nuvem_detecao.py`, que não depende do Revit.

## Para quem mexe no código

| Ficheiro | Conteúdo |
|---|---|
| `pluviais.py`, `pluviais_marcas.py`, `pluviais_calculo.py`, `pluviais_criar.py`, `pluviais_diametros.py`, `pluviais_relatorio.py` | Pluviais: leitura do modelo, marcas da rede, cálculo, criação de caixas e tubos, diâmetros e leitura para o Excel |
| `rpae_pluviais.py`, `rpae_pluviais_tracado.py`, `rpae_pluviais_relatorio.py` | Pluviais, sem Revit: regras e fórmulas, traçado e Excel |
| `dados_projeto.py` | Janela dos dados do projeto |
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
