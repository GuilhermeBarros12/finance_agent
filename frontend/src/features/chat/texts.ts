// Textos fixos em português para códigos do servidor. Nenhum texto livre do servidor
// (mensagem de erro, aviso, resposta de LLM) é repetido na tela: só o código é lido,
// e só se estiver nesta tabela.
import { METRIC_LABEL, isMetric, type PayloadWarning } from './contracts'
import { isKnownSource, sourceName } from './safeLink'

export const NEEDS_SELECTION_REASON: Record<string, string> = {
  LLM_INVALID_OUTPUT: 'Não consegui interpretar a pergunta com segurança.',
  LLM_UNSUPPORTED: 'A pergunta pede algo que esta versão não cobre.',
  LLM_QUOTA_EXHAUSTED: 'O limite diário do modo por IA foi atingido.',
  LLM_QUOTA_UNAVAILABLE: 'Não foi possível conferir o limite diário do modo por IA.',
  LLM_PROVIDER_ERROR: 'O serviço de IA não respondeu como esperado.',
  LLM_TIMEOUT: 'O serviço de IA demorou demais para responder.',
  LLM_DISABLED: 'O modo por IA está desligado.',
  LLM_INPUT_TOO_LONG: 'A pergunta é longa demais para o modo por IA.',
  LLM_NO_UNIVERSE: 'Não há ações cadastradas para o modo por IA consultar.',
}
export const REASON_FALLBACK = 'A pergunta não pôde ser interpretada automaticamente.'

export function reasonText(code: string | null): string {
  return (code && NEEDS_SELECTION_REASON[code]) || REASON_FALLBACK
}

// Motivo de um campo (`FieldValidation.reason`, gravado pelo coletor). O texto pode juntar
// várias partes com "; ", e cada parte é um código (`reference_date_unknown`), um código com
// detalhe (`uncalibrated: tolerância ... ainda não calibrada`) ou uma frase já em português
// (a data-base presumida da T13b). Código conhecido vira a frase fixa abaixo; o detalhe
// técnico depois dos dois-pontos não aparece. Código desconhecido não aparece cru como se
// fosse frase. Texto livre em português segue como veio, sempre renderizado como texto.
// Origem dos códigos: collector/src/collector/validation/{comparability,engine}.py e os
// motivos de ausência de collector/src/collector/sources/{cvm,fundamentus}.py.
export const FIELD_REASON: Record<string, string> = {
  // Comparabilidade (comparability.py)
  unknown_metadata: 'Falta informação sobre como as fontes calculam este indicador.',
  asset_mismatch: 'As fontes se referem a ativos diferentes.',
  metric_mismatch: 'As fontes trazem indicadores diferentes.',
  unit_mismatch: 'As fontes usam unidades ou moedas diferentes.',
  not_comparable_metric: 'As fontes calculam este indicador de formas diferentes, que não podem ser comparadas.',
  single_source_metric: 'Este indicador é conferido em uma fonte só.',
  methodology_mismatch: 'As fontes usam fórmula, período de cálculo ou base diferentes.',
  period_mismatch: 'Os valores se referem a períodos diferentes.',
  date_mismatch: 'Os valores se referem a datas-base diferentes.',
  reference_date_unknown: 'Não se sabe a data-base de pelo menos uma das fontes, então os valores não foram comparados.',
  // Motor de validação (engine.py)
  uncalibrated:
    'A diferença entre as fontes foi calculada, mas a margem de tolerância ainda está em calibragem. Por isso o campo não foi marcado como conferido nem como divergente.',
  collected_at_in_future: 'A data da coleta registrada está no futuro, então não dá para saber se o dado está atualizado.',
  selecao_exige_fundamentus: 'O Fundamentus não trouxe este indicador, e o valor exibido precisa vir dele.',
  // Ausência declarada pela CVM (cvm.py)
  sem_cnpj_cvm: 'A empresa não foi encontrada no cadastro da CVM.',
  sem_balanco_cvm: 'A CVM não tem balanço anual publicado desta empresa.',
  balanco_anual_desatualizado_cvm: 'Falta na CVM o balanço anual que fecha os últimos 12 meses.',
  conta_nao_encontrada_cvm: 'Uma conta necessária para o cálculo não está no balanço da CVM.',
  numero_de_acoes_ausente_cvm: 'A CVM não informa o número de ações da empresa.',
  numero_de_acoes_inconsistente: 'O número de ações da CVM não é coerente com o valor de mercado da cotação, então o cálculo não foi feito.',
  sem_cotacao_brapi: 'Não há cotação da ação na brapi para fazer o cálculo.',
  patrimonio_liquido_nao_positivo: 'O patrimônio líquido da empresa é zero ou negativo, e o indicador perde o sentido.',
  lucro_12m_zero: 'O lucro dos últimos 12 meses é zero, e o P/L não pode ser calculado.',
  erro_parser_cvm: 'Os arquivos da CVM desta empresa não puderam ser lidos.',
  // Ausência declarada pelo Fundamentus (fundamentus.py)
  zero_marcador_fundamentus: 'O Fundamentus mostra zero, que ele usa quando não tem o dado.',
  traco_fundamentus: 'O Fundamentus mostra um traço no lugar do valor.',
  ausente_fundamentus: 'O Fundamentus não mostra valor para este indicador.',
  sem_negociacao_fundamentus: 'A ação está sem cotação no Fundamentus.',
  valor_ilegivel_fundamentus: 'O valor do Fundamentus não pôde ser lido.',
}

const REASON_CODE = /^[a-z][a-z0-9_]{0,59}$/
const COLLECT_FAILURE = /^falha de coleta em: ([a-z0-9_]+(?:, [a-z0-9_]+)*)$/

function reasonPart(part: string): string {
  const colon = part.indexOf(':')
  const head = (colon === -1 ? part : part.slice(0, colon)).trim()
  if (Object.hasOwn(FIELD_REASON, head)) return FIELD_REASON[head]
  if (REASON_CODE.test(head) && head.includes('_')) return `Motivo técnico sem descrição (código ${head}).`
  const failed = COLLECT_FAILURE.exec(part)
  if (failed) {
    const names = failed[1].split(', ').map((id) => (isKnownSource(id) ? sourceName(id) : id))
    return `A coleta falhou em: ${names.join(', ')}.`
  }
  // Frase livre: só a primeira letra maiúscula e o ponto final, para ler junto das outras.
  const sentence = part.charAt(0).toUpperCase() + part.slice(1)
  return /[.!?]$/.test(sentence) ? sentence : `${sentence}.`
}

// Frase para a tela, ou null quando não há motivo.
export function fieldReasonText(reason: string | null): string | null {
  if (!reason) return null
  const parts = reason
    .split(';')
    .map((p) => p.trim())
    .filter((p) => p.length > 0)
    .map(reasonPart)
  const unique = [...new Set(parts)]
  return unique.length > 0 ? unique.join(' ') : null
}

const TICKER = /^[A-Z0-9]{1,12}$/

// Aviso do payload: texto fixo por código; só o ticker (se tiver o formato) e o indicador
// (se for um dos cinco) entram como prefixo.
export function warningText(w: PayloadWarning): string {
  const who = w.asset_id && TICKER.test(w.asset_id) ? w.asset_id : null
  const what = w.metric && isMetric(w.metric) ? METRIC_LABEL[w.metric] : null
  const prefix = [who, what].filter(Boolean).join(', ')
  const lead = prefix ? `${prefix}: ` : ''
  switch (w.code) {
    case 'FIELD_NOT_IN_SNAPSHOT':
      return `${lead}este indicador não consta no lote publicado.`
    case 'STALE_DATA':
      return `${lead}o dado está desatualizado.`
    case 'UNKNOWN_REFERENCE_DATE':
      return `${lead}a data-base do dado não é conhecida.`
    case 'PARTIAL_COVERAGE':
      return 'O lote não atualizou todos os ativos.'
    default:
      return `${lead}aviso do sistema (código ${/^[A-Z_]{1,40}$/.test(w.code) ? w.code : 'desconhecido'}).`
  }
}

export interface AgentErrorView {
  title: string
  message: string
  retry: boolean // "Tentar de novo" com o mesmo request_id faz sentido
  selector?: boolean // oferecer o seletor manual
}

export function errorView(kind: 'network' | 'timeout' | 'bad_response' | 'processing' | number, code?: string): AgentErrorView {
  if (kind === 'network') {
    return { title: 'Sem conexão com o servidor', message: 'A pergunta não foi confirmada. Confira a conexão e tente de novo: o pedido não será duplicado.', retry: true }
  }
  if (kind === 'timeout') {
    return { title: 'O servidor demorou demais', message: 'A pergunta pode ou não ter sido processada. Tente de novo: o pedido não será duplicado.', retry: true }
  }
  if (kind === 'processing') {
    return { title: 'Ainda processando', message: 'O servidor ainda está processando esta pergunta. Tente de novo em instantes: o pedido não será duplicado.', retry: true }
  }
  if (kind === 'bad_response') {
    return { title: 'Resposta não reconhecida', message: 'O servidor respondeu em um formato inesperado. Nada foi exibido como dado.', retry: true }
  }
  if (kind === 409) {
    return { title: 'Pedido em conflito', message: 'Este pedido conflita com outro já enviado. Envie a pergunta de novo.', retry: false }
  }
  if (kind === 422) {
    return { title: 'Ação não reconhecida', message: 'Uma das ações não consta no catálogo. Escolha as ações no seletor manual.', retry: false, selector: true }
  }
  if (kind === 503 && code === 'DATA_UNAVAILABLE') {
    return { title: 'Dados ainda não coletados', message: 'Ainda não há um lote de dados publicado. Tente de novo depois da primeira coleta.', retry: true }
  }
  if (kind === 503) {
    return { title: 'Serviço indisponível', message: 'O serviço de autenticação não respondeu. Tente de novo em instantes.', retry: true }
  }
  if (kind === 404) {
    return { title: 'Conversa não encontrada', message: 'Esta conversa não existe ou não é sua.', retry: false }
  }
  if (kind === 400 || kind === 413) {
    return { title: 'Pedido inválido', message: 'A pergunta ou a seleção não foi aceita (tamanho ou formato). Revise e envie de novo.', retry: false }
  }
  if (kind === 401 || kind === 403) {
    return { title: 'Acesso negado', message: 'O servidor não autorizou este acesso.', retry: false }
  }
  return { title: 'Erro no servidor', message: 'Algo falhou do lado do servidor. Nada foi exibido como dado. Tente de novo.', retry: true }
}
