# Pendências do autor

Tudo o que depende de uma ação ou decisão do autor do projeto. Os agentes não resolvem estes itens: eles pulam a tarefa presa e seguem (ADR 0002, E11).

Quando resolver um item, marque a caixa e, se ele liberar uma tarefa, mude o estado dela em `docs/status-tarefas.md` de `bloqueada` para `pendente`.

## Seguram tarefas da leva autônoma

- [x] **P-01 — Estrutura das páginas das fontes.** Resolvida em 2026-12-27 para o Fundamentus (`docs/source-methodologies/estrutura-paginas.md`, seção 1). O StatusInvest ficou só registrado, porque bloqueia o coletor. **Liberou:** T12.
- [x] **P-02 — Disparar o teste de bloqueio.** Feito em 2026-12-27: Fundamentus 200, StatusInvest 403 com desafio do Cloudflare, brapi 200 sem token. Resultado registrado no ADR 0003.
- [x] **P-03 — Decidir o que fazer com o `403`.** Resolvida em 2026-12-27: o autor escolheu os dados abertos da CVM como segunda fonte no lugar do StatusInvest (`docs/adr/0003-segunda-fonte-cvm.md`). A T13 virou o adaptador da CVM.
- [x] **P-22 — Confirmar a estrutura dos arquivos da CVM.** Resolvida em 2026-12-27: arquivos baixados e conferidos; as fórmulas reproduzem o Fundamentus para PETR4, ITUB4, BBAS3 e WEGE3 (`docs/source-methodologies/estrutura-paginas.md`, seção 4). **Liberou:** T13.

## Seguram o uso com dados reais

- [ ] **P-04 — Metodologia dos indicadores.** Parcialmente resolvida em 2026-12-27: P/L, P/VP e ROE do Fundamentus seguem a mesma fórmula da CVM (12 meses, demonstrações individuais, total de ações; seção 4 de `docs/source-methodologies/estrutura-paginas.md`). Falta o DY: Fundamentus, StatusInvest e um terceiro site deram 9,53%, 12,43% e 7,8% para PETR4, o que indica janelas diferentes.
- [x] **P-23 — Fundamentus sem data-base impede a comparação.** Resolvida em 2026-12-31: o autor escolheu presumir para o Fundamentus a data-base do último balanço da CVM, só na comparação e sempre registrada no motivo do campo. A observação do Fundamentus continua sem data. **Implementada** na T13b (`reference_date_from` em `config/methodologies.yaml`). Risco conhecido: logo depois de um balanço novo, o Fundamentus pode ainda estar no anterior, e isso aparece como divergência.
- [ ] **P-05 — Parte hospedada.** Criar o projeto Supabase, configurar o Google OAuth, cadastrar segredos, publicar funções e frontend (T22a, T22b), ligar a coleta diária (T16), calibrar as tolerâncias (T17), avaliar o modelo (T20) e fazer a conferência manual (T24). Nenhuma migration insere fontes: o banco hospedado precisa das linhas de `data_sources` para `fundamentus`, `brapi`, `cvm` (sem elas a publicação recusa o lote) e `statusinvest` (só o link de consulta).

## Revisão e aceite

- [ ] **P-06 — Validar o visual** pelas capturas de tela em `docs/relatorio-execucao.md`, ao final da leva.
- [ ] **P-07 — Revisar e mesclar** o pull request de `fatia-acoes` para `main`.

## Repositório

- [ ] **P-08 — Proteger a `main`.** Settings, Rules, Rulesets: exigir pull request e o check `CI ok`.
- [ ] **P-09 — Conferir a licença e o contato de segurança.** A T02 usa "Guilherme" como titular da licença MIT e o recurso "Report a vulnerability" do GitHub como canal do `SECURITY.md`. Ative esse recurso em Settings, Advanced Security, "Private vulnerability reporting", ou troque o canal.
- [ ] **P-10 — Benchmark do PDF.** O branch `claude/happy-edison-uqdci8` tem o protótipo, sem pull request. Decidir se roda o benchmark agora ou junto da fatia de PDF.
- [x] **P-11 — Destravar a T06.** Liberada em 2026-11-14 para uma terceira rodada de correção (ver a nota em `docs/bloqueios.md`). Três correções pequenas (offset de fuso, substituto UTF-16, contagens em `docs/tarefas/T06.md`) em `tarefa/T06`; ver `docs/bloqueios.md`. **Libera:** T08, T10 e a cadeia seguinte.
- [x] **P-12 — Decidir o guarda do bundle.** Resolvida em 2026-11-14: o autor aprovou trocar `sb_secret_` por `sb_secret_[A-Za-z0-9_-]{20,}` em `scripts/ci/check_bundle.sh`, e a troca foi feita em `fatia-acoes`. **Libera:** o PR da T21a (branch `tarefa/T21a`).
- [x] **P-16 — Confirmar o contrato da brapi.** Resolvida em 2026-12-27 com a resposta real de `GET /api/v2/stocks/quote?symbols=PETR4`: os campos de mercado (`currency`, `regularMarketPrice`, `regularMarketTime`) vêm dentro de `results[].data`, não no topo do item. O adaptador e as fixtures foram corrigidos. O caminho `/api/quote/{ticker}` (v1) traz os mesmos campos no topo.
- [x] **P-17 — Decidir a calibragem da T14.** Resolvida em 2026-11-16, com aprovação do autor: no modo de calibragem o campo é gravado como `incomparable`, com as duas observações, sem escolher lado, e com a comparação em colunas próprias (`delta_abs`, `limit_value`, `atol`, `rtol`, `tolerance_version`). A segunda fonte deixou de ser descartada e a T17 lê números, não texto. Ver a seção "Atualização" de `docs/tarefas/T14.md` e a migration `20261116000003_calibration_comparison.sql`.
- [x] **P-18 — Limitação de feriados.** Resolvida em 2026-12-27: o autor aceitou a limitação. Um feriado conta como dia útil e pode marcar um dado como `stale` um dia antes da hora. Registrada no código (`collector/src/collector/validation/engine.py`) e em `docs/tarefas/T14.md`.
- [ ] **P-19 — Documentar `LLM_DAILY_LIMIT` no README 12.3 e confirmar o retry em timeout.** A T19 acrescentou `LLM_DAILY_LIMIT` (limite diário global de chamadas ao LLM; padrão 200; `0` desliga o LLM) em `supabase/.env.functions.example`, mas o README 12.3 não o cita. O README 9.3 prevê retry em timeout; a T19 não repete em timeout nem em `Retry-After` acima de 5 s (conservador, documentado em `docs/tarefas/T19.md`). Confirmar se aceita. Validar o modelo e o formato de saída na T20.
- [ ] **P-20 — Acompanhamento da T21c (acessibilidade e testes).** Não bloqueantes, apontados na revisão: (1) o espaçamento de texto da WCAG 1.4.12 ainda estoura em 320 a 340 px (valores de 18 caracteres) e na tabela de 1300 a 1400 px, e o `html { font-size: 16px }` fixo (T21b) impede que a preferência de fonte do usuário chegue à página; sugestão: limiar da tabela em `rem` e colunas de valor com largura mínima pelo conteúdo; (2) o `ResizeObserver` de `useWideLayout` dispara o erro "loop completed with undelivered notifications" na `window` a cada troca entre cartões e tabela (sem laço real); (3) faltam testes para o "R$" preso à cabeça do valor longo, para o `disconnect()` e para a barra inferior a 320 px; (4) a lista de domínios de link está fixa em `safeLink.ts` (fonte nova precisa entrar lá); (5) as colunas da tabela não se alinham entre os indicadores.
- [x] **P-21 — Decidir como o front acessa o uuid dos ativos para a carteira (T21d).** Resolvida em 2026-11-24: o autor aprovou a opção A (`GET /catalog` passa a devolver também `assets[].id`, o uuid). Texto original do problema: `portfolio_items.asset_id` é `uuid` (FK para `assets.id`), mas `GET /catalog` devolve só o símbolo e o navegador não lê `assets`. Opção A (recomendada): `GET /catalog` passa a devolver também `assets[].id` (uuid) — muda só a função `catalog` e `docs/api.md`. Opção B: dar ao `authenticated` leitura de `assets (id, symbol)` (abre tabela de mercado ao navegador; não recomendada). Opção C: função SQL/RPC que devolve a carteira com o símbolo. Detalhes em `docs/bloqueios.md`. **Libera:** T21d e, depois dela, a T21f.

- [ ] **P-24 — Motivos técnicos na tela.** Apontado na revisão da T13b: a tabela mostra o `reason` cru, como "Motivo: reference_date_unknown" (desde a T21c) e agora "Nota: ..." em campos `verified` e `divergent`. Códigos conhecidos (`uncalibrated`, `reference_date_unknown`, `future_collected_at`) deveriam virar frases fixas em `texts.ts`. Também: no seed e nas fixtures do chat, o divergente traz o motivo "Diferença acima da tolerância", que passa a aparecer como nota e repete o aviso "As fontes divergem."; trocar ou tirar esse texto.

## Para o futuro

- [ ] **P-14 — Carteira com ações fora do universo.** Hoje a carteira só aceita ações já coletadas (ADR 0002, E14).
- [ ] **P-15 — Segundo provedor de LLM.** Escolher por teste, sem Gemini presumido (ADR 0001, D6).
- [ ] **P-13 — Redistribuição dos dados da brapi.** Os termos proíbem. Reavaliar antes de abrir a aplicação a outras pessoas.
