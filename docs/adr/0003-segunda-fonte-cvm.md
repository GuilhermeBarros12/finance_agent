# ADR 0003 — Dados abertos da CVM como segunda fonte de indicadores

- **Data:** 2026-12-27
- **Estado:** aceito pelo autor do projeto
- **Complementa:** [`0001-primeira-fatia-acoes.md`](0001-primeira-fatia-acoes.md) e [`0002-execucao-autonoma.md`](0002-execucao-autonoma.md). Onde divergirem, vale este.
- **Evidências:** [`docs/source-methodologies/estrutura-paginas.md`](../source-methodologies/estrutura-paginas.md)

## Contexto

O desenho original comparava indicadores de ações entre Fundamentus e StatusInvest. Em 2026-12-27 o autor disparou o workflow "Teste de acesso às fontes" (pendência P-02), que fez uma requisição a cada fonte a partir do GitHub Actions:

| Fonte | URL | HTTP | Bytes | Desafio ou CAPTCHA |
| --- | --- | --- | --- | --- |
| Fundamentus | `https://www.fundamentus.com.br/resultado.php` | 200 | 764.749 | não |
| StatusInvest | `https://statusinvest.com.br/acoes/petr4` | 403 | 5.307 | sim |
| brapi (sem token) | `https://brapi.dev/api/v2/stocks/quote?symbols=PETR4` | 200 | 695 | não |

O StatusInvest responde com o desafio do Cloudflare ao ambiente onde o coletor roda. A regra do projeto (README 18.3) é não contornar bloqueio. Logo, o StatusInvest não pode ser fonte do coletor.

O autor comparou à mão os valores de PETR4 nas duas páginas, no navegador, no mesmo dia:

| PETR4 | Fundamentus | StatusInvest | Igual? |
| --- | --- | --- | --- |
| P/L | 3,77 | 3,77 | sim |
| P/VP | 1,05 | 1,05 | sim |
| ROE | 27,82% | 27,82% | sim |
| Dividend Yield | 9,53% | 12,43% | não |

P/L, P/VP e ROE batem nas duas casas decimais, o que indica que os dois sites calculam a partir dos mesmos balanços e com a mesma fórmula. O DY diverge em quase 3 pontos, o que indica janelas diferentes de dividendos. Um terceiro site consultado pelo autor (aparentemente o Investing.com) mostrava DY de 7,8% para o mesmo papel.

## Decisão

**A segunda fonte de indicadores passa a ser os dados abertos da CVM** (Portal de Dados Abertos, conjuntos DFP e ITR de companhias abertas). O sistema calcula P/L, P/VP e ROE a partir dos balanços oficiais e da cotação da brapi, com fórmula própria e documentada.

| Item | Escolha |
| --- | --- |
| Fonte | `dados.cvm.gov.br`, conjuntos "Cias Abertas: Documentos: DFP" (anual) e "ITR" (trimestral) |
| Indicadores calculados | P/L, P/VP e ROE |
| DY | **Fora do escopo do adaptador da CVM** nesta fatia. Continua só com o Fundamentus, em `single_source` |
| Cotação usada no cálculo | A da brapi, do mesmo lote |
| StatusInvest | Desabilitado em `config/sources.yaml`. A tarefa T13 é substituída pelo adaptador da CVM |

## Por que a CVM

- **Termos claros:** são dados abertos publicados pelo governo, sem bloqueio de robôs.
- **Metodologia conhecida:** a fórmula do lado da CVM é nossa, então metade da pendência P-04 se resolve por construção.
- **Data-base explícita:** cada demonstração traz a data de referência, o que a tabela do Fundamentus não traz.

## O que foi descartado

| Alternativa | Motivo |
| --- | --- |
| Rodar o coletor do computador do autor para escapar do bloqueio | Contornaria uma proteção deliberada (README 18.3) e dependeria do computador ligado |
| API da bolsai (200 consultas/dia grátis) | Termos de uso e origem dos dados não encontrados; DY parece estar no plano pago |
| Módulos de estatísticas da brapi | No plano gratuito só cobrem PETR4, MGLU3, VALE3 e ITUB4 sem token |
| Seguir só com o Fundamentus | Tudo sairia `single_source`; o projeto perderia a comparação entre fontes |

## Verificação (2026-12-27)

Os arquivos reais da CVM foram baixados e as fórmulas reproduziram os valores do Fundamentus com duas casas decimais para PETR4, ITUB4, BBAS3 e WEGE3 (P/L, P/VP e ROE), usando as demonstrações **individuais**. No BBDC4 o ROE bate, mas P/L e P/VP divergem 5,6% por diferença no número de ações, provavelmente um evento societário posterior ao último ITR. Detalhes na seção 4 de `docs/source-methodologies/estrutura-paginas.md`.

## Consequências e limitações

- **Independência parcial.** O Fundamentus provavelmente também calcula a partir dos balanços da CVM. A comparação vai detectar diferenças de fórmula, janela, data-base e de cotação, mas não um erro no balanço original.
- **Diferença de cotação.** O lado da CVM usa a cotação da brapi; o Fundamentus usa a dele. Pequenas diferenças de P/L e P/VP podem vir só do instante da cotação. A tolerância relativa e a calibragem (T17) precisam considerar isso.
- **Bancos.** Funcionam com as demonstrações individuais. As consolidadas divergem do Fundamentus para bancos, por isso o adaptador usa sempre as individuais.
- **Escala do número de ações.** Algumas companhias informam ações em milhares no arquivo de composição do capital, sem coluna de escala (ITUB4). O adaptador usa um fator por ticker em configuração e uma verificação de sanidade contra o valor de mercado da brapi.
- **Mais trabalho de implementação.** Ler os CSV, mapear ticker para companhia, somar trimestres para chegar aos últimos 12 meses e contar ações em circulação.
- **Data-base presumida (2026-12-31, P-23, T13b).** O Fundamentus não informa data-base. Na comparação, e só nela, presume-se a data-base do balanço usado pela CVM, e o motivo do campo registra a presunção com a data. **Risco conhecido:** logo depois da publicação de um balanço novo, o Fundamentus pode ainda estar no anterior (ou já no novo, antes de a CVM ser atualizada), e isso aparece como divergência.
- **Link de consulta manual.** A interface hoje monta o link de referência com o StatusInvest (README 7.8). Isso pode continuar: é só um link para o usuário abrir no navegador, não uma fonte de coleta.
