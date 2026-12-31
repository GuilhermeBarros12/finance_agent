"""Adaptador do Fundamentus para P/L, P/VP, DY e ROE (T12).

A tabela de resultados traz todas as ações numa página: uma requisição por lote, filtrada
pelos ativos pedidos. Estrutura e regra de zerados e ausentes conforme
`docs/source-methodologies/estrutura-paginas.md`, seção 1. A tabela é localizada pelo `id`
e as colunas pelo texto do cabeçalho, nunca pela posição.

A página não informa data-base: `reference_at` fica nulo.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from decimal import Decimal

from bs4 import BeautifulSoup, Tag

from collector.contracts import METRIC_UNIT, AssetClass, Metric, Observation, SourceFailure
from collector.http import FetchError, HttpClient
from collector.normalization.numbers import (
    MissingKind,
    NormalizationError,
    parse_br_decimal,
    parse_missing,
    parse_percent,
)
from collector.settings import Methodologies, SourceConfig
from collector.sources.base import CollectResult, RawRecord, SourceAdapter, utc_now

SOURCE_ID = "fundamentus"
PARSER_VERSION = "fundamentus-resultado-0.1"
RESULT_PATH = "/resultado.php"
TABLE_ID = "resultado"
TICKER_HEADER = "Papel"
PRICE_HEADER = "Cotação"  # só para detectar papel sem negociação; a cotação vem da brapi
METRIC_HEADERS: dict[Metric, str] = {
    Metric.PRICE_TO_EARNINGS: "P/L",
    Metric.PRICE_TO_BOOK: "P/VP",
    Metric.DIVIDEND_YIELD: "Div.Yield",
    Metric.ROE: "ROE",
}
_PERCENT_METRICS = frozenset({Metric.DIVIDEND_YIELD, Metric.ROE})
# Métricas em que o site usa zero como marcador de dado ausente. DY zero é valor válido.
_ZERO_IS_MISSING = frozenset({Metric.PRICE_TO_EARNINGS, Metric.PRICE_TO_BOOK, Metric.ROE})

# Códigos de motivo gravados nos campos `missing`.
REASON_ZERO = "zero_marcador_fundamentus"
REASON_DASH = "traco_fundamentus"
REASON_EMPTY = "ausente_fundamentus"
REASON_NOT_TRADED = "sem_negociacao_fundamentus"
REASON_UNREADABLE = "valor_ilegivel_fundamentus"

# O quarto caractere pode ser dígito (B3SA3).
_TICKER = re.compile(r"[A-Z][A-Z0-9]{3}[0-9]{1,2}")
_MAX_BODY_BYTES = 5 * 1024 * 1024  # a página real tem cerca de 765 KB


class FundamentusParseError(ValueError):
    """Página fora do formato esperado (inclui página de erro com HTTP 200)."""


def _decode(content: bytes) -> str:
    """UTF-8 estrito; se não for, Windows-1252 (superconjunto prático do ISO-8859-1)."""
    try:
        return content.decode("utf-8")
    except UnicodeDecodeError:
        return content.decode("cp1252", errors="replace")


def _text(cell: Tag) -> str:
    return cell.get_text().strip()


def _read_table(content: bytes) -> tuple[dict[str, int], int, list[list[Tag]]]:
    """Devolve (posição de cada cabeçalho, total de colunas, células de cada linha)."""
    soup = BeautifulSoup(_decode(content), "html.parser")
    table = soup.find("table", id=TABLE_ID)
    if table is None:
        raise FundamentusParseError(
            f"tabela id={TABLE_ID!r} não encontrada (página de erro ou layout mudou)"
        )
    head, body = table.find("thead"), table.find("tbody")
    if head is None or body is None:
        raise FundamentusParseError("tabela sem thead ou tbody")
    names = [" ".join(th.get_text().split()) for th in head.find_all("th")]
    columns: dict[str, int] = {}
    for header in (TICKER_HEADER, PRICE_HEADER, *METRIC_HEADERS.values()):
        found = [i for i, name in enumerate(names) if name == header]
        if len(found) != 1:
            problem = "ausente" if not found else "repetido"
            raise FundamentusParseError(f"cabeçalho {header!r} {problem}")
        columns[header] = found[0]
    rows = [tr.find_all("td", recursive=False) for tr in body.find_all("tr", recursive=False)]
    if not rows:
        raise FundamentusParseError("tabela sem linhas")
    # Linhas com número errado de células são tratadas por ativo, em `parse_page`.
    return columns, len(names), rows


def _ticker_of(cells: list[Tag], column: int) -> str | None:
    if len(cells) <= column:
        return None
    link = cells[column].find("a")
    if link is None:
        return None
    ticker = _text(link)
    return ticker if _TICKER.fullmatch(ticker) else None


def _parse_value(metric: Metric, text: str) -> Decimal | str:
    """Valor do campo, ou o código do motivo de ausência. Texto inválido lança erro."""
    absent = parse_missing(text)
    if absent is not None:
        return REASON_DASH if absent is MissingKind.DASH else REASON_EMPTY
    value = parse_percent(text) if metric in _PERCENT_METRICS else parse_br_decimal(text)
    if value == 0 and metric in _ZERO_IS_MISSING:
        return REASON_ZERO
    return value


class FundamentusAdapter(SourceAdapter):
    source_id = SOURCE_ID

    def __init__(
        self,
        http: HttpClient,
        source: SourceConfig,
        methodologies: Methodologies,
        run_id: str,
    ) -> None:
        if source.id != SOURCE_ID:
            raise ValueError("configuração de fonte não é do Fundamentus")
        self._http = http
        self._source = source
        self._methodologies = methodologies
        self._run_id = run_id

    def _url(self) -> str:
        return f"{self._source.base_url.rstrip('/')}{RESULT_PATH}"

    def fetch(self, assets: Sequence[str]) -> list[RawRecord]:
        """Uma única requisição, qualquer que seja o número de ativos."""
        response = self._http.get(SOURCE_ID, self._url())
        if len(response.content) > _MAX_BODY_BYTES:
            raise FetchError(f"{SOURCE_ID}: resposta grande demais")
        return [
            RawRecord(
                source_id=SOURCE_ID,
                url=self._url(),
                content=response.content,
                fetched_at=utc_now(),
            )
        ]

    def parse(self, raw: RawRecord) -> list[Observation]:
        """Observações de todos os papéis da tabela."""
        return self.parse_page(raw).observations

    def parse_page(self, raw: RawRecord, assets: Sequence[str] | None = None) -> CollectResult:
        """Interpreta a página, filtrando `assets` (todos os papéis, se `None`).

        Problema na página inteira lança `FundamentusParseError`. Problema num ativo vira
        `SourceFailure` só dele; campo sem dado vai para `missing`, nunca vira zero.
        """
        columns, width, rows = _read_table(raw.content)
        by_ticker: dict[str, list[list[Tag]]] = {}
        for cells in rows:
            ticker = _ticker_of(cells, columns[TICKER_HEADER])
            if ticker is not None:
                by_ticker.setdefault(ticker, []).append(cells)
        if not by_ticker:
            raise FundamentusParseError("nenhuma linha com ticker na tabela")

        result = CollectResult()
        for asset in dict.fromkeys(by_ticker if assets is None else assets):
            found = by_ticker.get(asset, [])
            if len(found) != 1:
                reason = "ticker ausente na tabela" if not found else "ticker repetido na tabela"
                result.failures.append(self._failure(asset, reason))
            elif len(found[0]) != width:
                result.failures.append(self._failure(asset, "linha com número errado de células"))
            else:
                self._parse_row(raw, asset, found[0], columns, result)
        return result

    def _parse_row(
        self,
        raw: RawRecord,
        asset: str,
        cells: list[Tag],
        columns: dict[str, int],
        result: CollectResult,
    ) -> None:
        price = _text(cells[columns[PRICE_HEADER]])
        try:
            not_traded = parse_missing(price) is not None or parse_br_decimal(price) == 0
        except NormalizationError:
            result.failures.append(self._failure(asset, f"{PRICE_HEADER} ilegível"))
            return
        if not_traded:
            for metric in METRIC_HEADERS:
                result.missing[(asset, metric)] = REASON_NOT_TRADED
            return
        unreadable: list[str] = []
        for metric, header in METRIC_HEADERS.items():
            text = _text(cells[columns[header]])
            try:
                value = _parse_value(metric, text)
                if isinstance(value, str):
                    result.missing[(asset, metric)] = value
                else:
                    result.observations.append(self._observation(raw, asset, metric, text, value))
            except (ValueError, ArithmeticError):
                # Só este campo se perde; os demais da linha continuam válidos.
                result.missing[(asset, metric)] = REASON_UNREADABLE
                unreadable.append(header)
        if unreadable:
            result.failures.append(
                self._failure(asset, f"valor ilegível em: {', '.join(unreadable)}")
            )

    def _methodology_id(self, metric: Metric) -> str:
        methodology = self._methodologies.metrics.get(metric.value)
        source = None if methodology is None else methodology.sources.get(SOURCE_ID)
        return "unknown" if source is None else source.methodology_id

    def _observation(
        self, raw: RawRecord, asset: str, metric: Metric, text: str, value: Decimal
    ) -> Observation:
        return Observation(
            observation_id=f"{self._run_id}:{SOURCE_ID}:{asset}:{metric.value}",
            asset_id=asset,
            asset_class=AssetClass.STOCK,
            metric=metric,
            raw_value=text,
            value_decimal=value,
            unit=METRIC_UNIT[metric],
            reference_at=None,  # a fonte não informa data-base
            collected_at=raw.fetched_at,
            source_id=SOURCE_ID,
            source_url=raw.url,
            methodology_id=self._methodology_id(metric),
            run_id=self._run_id,
            parser_version=PARSER_VERSION,
            raw_content_hash=raw.content_hash,
        )

    @staticmethod
    def _failure(asset: str, reason: str) -> SourceFailure:
        return SourceFailure(asset_id=asset or "?", source_id=SOURCE_ID, reason=reason)

    def collect(self, assets: Sequence[str]) -> CollectResult:
        """Busca e interpreta. Falha da página inteira vira falha de cada ativo pedido."""
        try:
            return self.parse_page(self.fetch(assets)[0], assets)
        except (FetchError, FundamentusParseError) as exc:
            reason = str(exc)
            return CollectResult(
                failures=[self._failure(asset, reason) for asset in dict.fromkeys(assets)]
            )
