import { expect, test } from 'vitest'
import { FIELD_REASON, fieldReasonText } from './texts'

// Todos os códigos que o coletor grava em `reason` (validation/*.py e sources/*.py).
const COLLECTOR_CODES = [
  'unknown_metadata', 'asset_mismatch', 'metric_mismatch', 'unit_mismatch', 'not_comparable_metric',
  'single_source_metric', 'methodology_mismatch', 'period_mismatch', 'date_mismatch', 'reference_date_unknown',
  'uncalibrated', 'collected_at_in_future', 'selecao_exige_fundamentus',
  'sem_cnpj_cvm', 'sem_balanco_cvm', 'balanco_anual_desatualizado_cvm', 'conta_nao_encontrada_cvm',
  'numero_de_acoes_ausente_cvm', 'numero_de_acoes_inconsistente', 'sem_cotacao_brapi',
  'patrimonio_liquido_nao_positivo', 'lucro_12m_zero', 'erro_parser_cvm',
  'zero_marcador_fundamentus', 'traco_fundamentus', 'ausente_fundamentus', 'sem_negociacao_fundamentus',
  'valor_ilegivel_fundamentus',
]

test('cada código do coletor tem frase, e a frase não traz o código', () => {
  for (const code of COLLECTOR_CODES) {
    const text = fieldReasonText(code)
    expect(text, code).toBe(FIELD_REASON[code])
    expect(text, code).not.toContain('_')
  }
  expect(Object.keys(FIELD_REASON).sort()).toEqual([...COLLECTOR_CODES].sort())
})

test('sem motivo não há frase', () => {
  expect(fieldReasonText(null)).toBeNull()
  expect(fieldReasonText('')).toBeNull()
  expect(fieldReasonText(' ; ')).toBeNull()
})

test('código com detalhe: só a frase fixa, sem o detalhe técnico', () => {
  const text = fieldReasonText('uncalibrated: tolerância provisoria-1 ainda não calibrada')
  expect(text).toBe(FIELD_REASON.uncalibrated)
  expect(fieldReasonText('selecao_exige_fundamentus: sem observação do Fundamentus entre as duas fontes')).toBe(
    FIELD_REASON.selecao_exige_fundamentus,
  )
})

test('várias partes viram frases em sequência, sem repetir', () => {
  expect(fieldReasonText('ausente_fundamentus; sem_balanco_cvm; ausente_fundamentus')).toBe(
    `${FIELD_REASON.ausente_fundamentus} ${FIELD_REASON.sem_balanco_cvm}`,
  )
})

test('calibragem com data-base presumida: frase fixa e a nota com a data', () => {
  const text = fieldReasonText(
    'uncalibrated: tolerância provisoria-1 ainda não calibrada; data-base do Fundamentus presumida igual à do último balanço da CVM (30/06/2026)',
  )
  expect(text).toBe(
    `${FIELD_REASON.uncalibrated} Data-base do Fundamentus presumida igual à do último balanço da CVM (30/06/2026).`,
  )
})

test('falha de coleta mostra o nome das fontes', () => {
  expect(fieldReasonText('valor_ilegivel_fundamentus; falha de coleta em: cvm, fundamentus')).toBe(
    `${FIELD_REASON.valor_ilegivel_fundamentus} A coleta falhou em: CVM, Fundamentus.`,
  )
})

test('código desconhecido não aparece como se fosse frase', () => {
  expect(fieldReasonText('codigo_novo_qualquer')).toBe('Motivo técnico sem descrição (código codigo_novo_qualquer).')
})

test('frase livre em português segue como veio', () => {
  expect(fieldReasonText('observações repetidas por fonte ou mais de duas fontes')).toBe(
    'Observações repetidas por fonte ou mais de duas fontes.',
  )
  expect(fieldReasonText('Banco não usa este indicador')).toBe('Banco não usa este indicador.')
  // Nome de propriedade do objeto não vale como código.
  expect(fieldReasonText('constructor')).toBe('Constructor.')
})
