# Estrutura das fontes de indicadores

Registro da pendência P-01. Este documento é a referência para escrever os parsers e as fixtures sintéticas. **Os valores de exemplo abaixo são fictícios** (tickers `DEMO3` e `TEST4`), exceto na seção de conferência, que registra a leitura manual feita pelo autor.

Decisão sobre fontes: [ADR 0003](../adr/0003-segunda-fonte-cvm.md).

## 1. Fundamentus — tabela de resultados

- **URL:** `https://www.fundamentus.com.br/resultado.php`
- **Acesso a partir do GitHub Actions:** HTTP 200, sem desafio (teste de 2026-12-27).
- **Uma página traz todas as ações**, cerca de 765 KB. Baixar uma vez por lote e filtrar pelo universo.
- **Não há data-base** em nenhuma coluna. `reference_at` fica nulo (T12, passo 5).
- **A tabela inclui papéis antigos ou sem negociação** (por exemplo, OGXP3 e VVAR3), com valores parados.

### Marcação

```html
<table id="resultado" class="resultado rowstyle-par colstyle-col no-arrow" border="0" cellpadding="0" cellspacing="0">
  <thead>
    <tr>
      <th class="fd-column-0 sortable-text "><a href="#" class="fdTableSortTrigger" title="Sort on “Papel”">Papel</a></th>
      <th class="sortable-numeric fd-column-1"><a href="#" class="fdTableSortTrigger" title="Sort on “Cotação”">Cotação</a></th>
      <th class="sortable-numeric fd-column-2"><a href="#" class="fdTableSortTrigger" title="Sort on “P/L”">P/L</a></th>
      <th class="sortable-numeric fd-column-3"><a href="#" class="fdTableSortTrigger" title="Sort on “P/VP”">P/VP</a></th>
      ...
    </tr>
  </thead>
  <tbody>
    <tr class="">
      <td ckass="res_papel"><span class="tips"><a href="detalhes.php?papel=DEMO3">DEMO3</a></span></td>
      <td>12,34</td>
      ...
    </tr>
    <tr class="par">
      ...
    </tr>
  </tbody>
</table>
```

Observações sobre a marcação:

- A tabela tem `id="resultado"`. Use o id para localizá-la.
- O texto do cabeçalho fica dentro de um `<a>` no `<th>`. Leia o texto, não a posição (T12, passo 3).
- A primeira célula tem o atributo escrito `ckass="res_papel"` (com erro de digitação no próprio site). Não dependa desse atributo; o ticker é o texto do `<a>` dentro da primeira célula.
- As linhas alternam `class=""` e `class="par"`.
- A coluna `Dív.Líq/ Patrim.` vem com quebras de linha e tabulações em volta do valor. Aplique `strip()` em todas as células.

### Colunas, na ordem em que aparecem

| # | Texto do cabeçalho | Uso nesta fatia | Formato | Exemplo fictício |
| --- | --- | --- | --- | --- |
| 0 | `Papel` | ticker | texto | `DEMO3` |
| 1 | `Cotação` | não (a cotação vem da brapi) | decimal BR | `12,34` |
| 2 | `P/L` | **`price_to_earnings`** | decimal BR, pode ser negativo | `5,67` / `-12,30` |
| 3 | `P/VP` | **`price_to_book`** | decimal BR, pode ser negativo | `1,23` |
| 4 | `PSR` | não | decimal BR, 3 casas | `0,456` |
| 5 | `Div.Yield` | **`dividend_yield`** | percentual BR | `7,89%` |
| 6 | `P/Ativo` | não | decimal BR, 3 casas | `0,321` |
| 7 | `P/Cap.Giro` | não | decimal BR | |
| 8 | `P/EBIT` | não | decimal BR | |
| 9 | `P/Ativ Circ.Liq` | não | decimal BR | |
| 10 | `EV/EBIT` | não | decimal BR | |
| 11 | `EV/EBITDA` | não | decimal BR | |
| 12 | `Mrg Bruta` | não | percentual BR | |
| 13 | `Mrg Ebit` | não | percentual BR | |
| 14 | `Mrg. Líq.` | não | percentual BR | |
| 15 | `Liq. Corr.` | não | decimal BR | |
| 16 | `ROIC` | não | percentual BR | |
| 17 | `ROE` | **`roe`** | percentual BR, pode ser negativo | `15,40%` |
| 18 | `Liq.2meses` | não | decimal BR com milhar | `1.234.567,00` |
| 19 | `Patrim. Líq` | não | decimal BR com milhar, pode ser negativo | `-9.876.000,00` |
| 20 | `Dív.Líq/ Patrim.` | não | decimal BR, ou `-` | `0,59` |
| 21 | `Cresc. Rec.5a` | não | percentual BR | |

Formatos encontrados: separador de milhar `.`, decimal `,`, sinal `-` à esquerda, percentual com `%` colado, milhar também em percentuais (`6.354,07%`, `-13.821,20%`).

### Regra de valores zerados e ausentes

O Fundamentus usa `0,00` para indicar dado ausente. Exemplos reais: bancos aparecem com margens `0,00%`; papéis sem negociação aparecem com `P/L 0,00` e `P/VP 0,00`. Ler isso como zero violaria a regra "falha nunca vira zero". Regra adotada para o adaptador (revisável pelo autor):

| Coluna | `0,00` / `0,00%` | `-` | Motivo |
| --- | --- | --- | --- |
| `P/L` | `missing`, motivo `zero_marcador_fundamentus` | `missing` | Um P/L exatamente zero é impossível com preço positivo |
| `P/VP` | `missing`, mesmo motivo | `missing` | Idem |
| `ROE` | `missing`, mesmo motivo | `missing` | ROE exatamente zero é implausível; o site usa zero como marcador |
| `Div.Yield` | **valor 0 válido** | `missing` | Empresas que não pagam dividendos têm DY zero de verdade |
| `Cotação` | ignorar a linha inteira como sem negociação | — | Papel sem cotação não tem indicador atual |

Guarde sempre o texto original em `raw_value`.

## 2. StatusInvest — registro, sem coleta

O StatusInvest **não é coletado** (HTTP 403 com desafio do Cloudflare a partir do GitHub Actions; ADR 0003). Fica registrado aqui o que a página mostra, como referência para a pendência P-04 e para o link de consulta manual.

- Bloco `<div class="indicator-today-container">`, grupos `data-group` com títulos "Indicadores de Valuation", "Indicadores de Endividamento", "Indicadores de Eficiência", "Indicadores de Rentabilidade" e "Indicadores de Crescimento".
- Cada indicador: `<h3 class="title">` com o nome (`D.Y`, `P/L`, `P/VP`, `ROE`...), `<strong class="value">` com o valor e um tooltip com a fórmula.
- Fórmulas declaradas pelo site (sem informar a janela de tempo):

| Indicador | Fórmula declarada |
| --- | --- |
| D.Y | Dividendos pagos no período / Preço ação |
| P/L | Preço atual / Lucro por ação (LPA) |
| P/VP | Preço atual / Valor patrimonial por ação (VPA) |
| ROE | Lucro líquido / Patrimônio líquido |
| LPA | Lucro líquido / Nº de ações |
| VPA | Patrimônio líquido / Nº de ações |

O texto do PEG Ratio diz que o "LPA Atual" usa os últimos 4 trimestres, o que sugere que P/L e LPA também usam os últimos 12 meses.

## 3. Conferência manual de PETR4 (2026-12-27)

Valores lidos pelo autor no navegador. São dados reais e ficam só neste documento, como evidência; não viram fixture.

| PETR4 | Fundamentus | StatusInvest | Terceiro site | Observação |
| --- | --- | --- | --- | --- |
| Cotação | 41,04 | — | — | |
| P/L | 3,77 | 3,77 | 3,77 | bate |
| P/VP | 1,05 | 1,05 | — | bate |
| ROE | 27,82% | 27,82% | — | bate |
| DY | 9,53% | 12,43% | 7,8% | três janelas diferentes |
| LPA | — | 10,89 | — | 41,04 / 3,77 = 10,89: o P/L usa o LPA total da companhia e a cotação da classe |
| VPA | — | 39,16 | — | 41,04 / 1,05 = 39,09: coerente com arredondamento |

No Fundamentus, PETR3 tem P/L 4,25 com cotação 46,35: 46,35 / 4,25 = 10,9. O LPA é o mesmo para as duas classes; muda só a cotação.

## 4. CVM — dados abertos (confirmado em 2026-12-27)

Estrutura conferida com os arquivos reais (`dfp_cia_aberta_2025.zip`, `itr_cia_aberta_2026.zip`, `fca_cia_aberta_2026.zip`), baixados em 2026-12-27. Fecha a pendência P-22.

### Arquivos

| Conjunto | URL do diretório | Arquivo | Tamanho aproximado |
| --- | --- | --- | --- |
| DFP (anual) | `https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC/DFP/DADOS/` | `dfp_cia_aberta_{ANO}.zip` | 13 MB |
| ITR (trimestral) | `https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC/ITR/DADOS/` | `itr_cia_aberta_{ANO}.zip` | 30 MB |
| FCA (cadastro) | `https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC/FCA/DADOS/` | `fca_cia_aberta_{ANO}.zip` | 0,4 MB |

Os ZIPs são atualizados semanalmente (o servidor informa `last-modified`). Cada ZIP de DFP e ITR traz um CSV por demonstração e visão: `{doc}_cia_aberta_{DEMO}_{con|ind}_{ANO}.csv`, com `DEMO` em `BPA`, `BPP`, `DRE`, `DRA`, `DFC_MD`, `DFC_MI`, `DMPL`, `DVA`; mais `{doc}_cia_aberta_composicao_capital_{ANO}.csv`, `{doc}_cia_aberta_parecer_{ANO}.csv` e o índice `{doc}_cia_aberta_{ANO}.csv`.

### Formato

- Separador `;`, codificação **ISO-8859-1**, decimal com ponto (`35331000.0000000000`).
- Demonstrações (`BPP`, `DRE` e as demais): `CNPJ_CIA;DT_REFER;VERSAO;DENOM_CIA;CD_CVM;GRUPO_DFP;MOEDA;ESCALA_MOEDA;ORDEM_EXERC;DT_INI_EXERC;DT_FIM_EXERC;CD_CONTA;DS_CONTA;VL_CONTA;ST_CONTA_FIXA`.
- `ESCALA_MOEDA` é `MIL` nos casos vistos: multiplique `VL_CONTA` por 1.000. Trate `UNIDADE` também.
- `ORDEM_EXERC` é `ÚLTIMO` (período atual) ou `PENÚLTIMO` (comparativo do ano anterior).
- No ITR, a DRE traz duas janelas por período: o trimestre isolado (`DT_INI_EXERC` no início do trimestre) e o acumulado do ano (`DT_INI_EXERC` em 1º de janeiro). Use o acumulado.
- **Reapresentações:** a mesma `DT_REFER` pode aparecer com `VERSAO` 1 e 2 (exemplo real: PETR4 em 2026-03-31). Use sempre a maior versão.
- Composição do capital: `CNPJ_CIA;DT_REFER;VERSAO;DENOM_CIA;QT_ACAO_ORDIN_CAP_INTEGR;QT_ACAO_PREF_CAP_INTEGR;QT_ACAO_TOTAL_CAP_INTEGR;QT_ACAO_ORDIN_TESOURO;QT_ACAO_PREF_TESOURO;QT_ACAO_TOTAL_TESOURO`.
- **Cuidado com a escala das ações:** o arquivo de composição não tem coluna de escala, e há companhias que informam em milhares. Exemplo real: ITUB4 aparece com `11026869` ações no total, quando o número real é cerca de 11 bilhões. PETR4, BBAS3, BBDC4 e WEGE3 informam em unidades.
- Cadastro de ticker: `fca_cia_aberta_valor_mobiliario_{ANO}.csv`, colunas `CNPJ_Companhia`, `Codigo_Negociacao`, `Mercado`, `Data_Fim_Negociacao`. Os 12 tickers do universo foram encontrados, cada um com um único CNPJ.

### Contas usadas

Use as demonstrações **individuais** (`_ind_`). Elas reproduziram os números do Fundamentus inclusive para bancos; as consolidadas divergem para bancos. Localize as contas pela **descrição**, não pelo código, porque o código muda entre companhias (exemplo real: o lucro é `3.11` na PETR4 e `3.13` no ITUB4).

| Dado | Demonstração | Conta |
| --- | --- | --- |
| Lucro do período | DRE individual | Conta de primeiro nível (código `3.xx`) cuja descrição começa com "Lucro" e termina em "do Período" (variações reais: "Lucro/Prejuízo do Período", "Lucro ou Prejuízo Líquido do Período") |
| Patrimônio líquido | BPP individual | Conta de primeiro nível (código `2.0x`) com descrição "Patrimônio Líquido" |
| Ações | Composição do capital | `QT_ACAO_TOTAL_CAP_INTEGR` |

### Fórmulas que reproduzem o Fundamentus

- **Lucro dos últimos 12 meses** = lucro do último DFP + acumulado do ano no último ITR (`ÚLTIMO`) − acumulado do mesmo período do ano anterior (`PENÚLTIMO` do mesmo ITR).
- **LPA** = lucro 12 meses / total de ações (sem descontar tesouraria; conferido com WEGE3, que tem ações em tesouraria).
- **VPA** = patrimônio líquido do último ITR / total de ações.
- **P/L** = cotação da classe / LPA; **P/VP** = cotação da classe / VPA. O LPA e o VPA são os mesmos para todas as classes da companhia.
- **ROE** = lucro 12 meses / patrimônio líquido do último ITR × 100.

### Conferência com o Fundamentus (2026-12-27)

Dados de 2026-09-30 (último ITR) e 2025-12-31 (último DFP), cotações da tabela do Fundamentus (a brapi deu a mesma cotação de PETR4, 41,04, com instante 2026-12-23T21:00Z). Os valores são reais e ficam só neste documento, como evidência; não viram fixture.

| Ticker | ROE CVM | ROE Fund. | P/L CVM | P/L Fund. | P/VP CVM | P/VP Fund. |
| --- | --- | --- | --- | --- | --- | --- |
| PETR4 | 27,82% | 27,82% | 3,77 | 3,77 | 1,05 | 1,05 |
| ITUB4 | 21,37% | 21,37% | 9,25 | 9,25 | 1,98 | 1,98 |
| BBAS3 | 6,99% | 6,99% | 6,53 | 6,53 | 0,46 | 0,46 |
| WEGE3 | 31,41% | 31,41% | 31,53 | 31,53 | 9,90 | 9,90 |
| BBDC4 | 13,62% | 13,62% | **5,87** | **6,20** | **0,80** | **0,84** |

No BBDC4 o ROE bate, mas P/L e P/VP divergem 5,6%. O Fundamentus usa cerca de 11,19 bilhões de ações; o ITR de setembro informa 10,59 bilhões. A causa provável é um evento societário depois de 30 de setembro (bonificação ou desdobramento) já refletido no Fundamentus. **É exatamente o tipo de divergência que o sistema deve mostrar, com as duas fontes, sem escolher um lado.**

Conclusão: com as contas individuais e as fórmulas acima, a CVM e o Fundamentus seguem a mesma metodologia para P/L, P/VP e ROE. As diferenças esperadas vêm de cotação (instante diferente), de número de ações (eventos societários) e de atraso na atualização dos balanços.
