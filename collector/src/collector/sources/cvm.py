"""P/L, P/VP e ROE calculados a partir dos dados abertos da CVM (T13, ADR 0003).

Estrutura dos arquivos, contas e fórmulas conforme
`docs/source-methodologies/estrutura-paginas.md`, seção 4: demonstrações individuais,
contas localizadas pela descrição, maior `VERSAO`, acumulado do ano no ITR.

Os ZIPs são baixados uma vez por lote. A cotação (e o valor de mercado, para a verificação
de sanidade do número de ações) vem da brapi do mesmo lote, pelo argumento `quotes`.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
import zipfile
import zlib
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from collector.contracts import METRIC_UNIT, AssetClass, Metric, Observation, SourceFailure
from collector.http import FetchError, HttpClient
from collector.settings import Company, Methodologies, SourceConfig
from collector.sources.base import CollectResult, RawRecord, utc_now
from collector.sources.brapi import SOURCE_ID as BRAPI_ID
from collector.sources.brapi import Quote
from collector.validation.comparability import BRT

SOURCE_ID = "cvm"
PARSER_VERSION = "cvm-dfp-itr-0.1"
ENCODING = "iso-8859-1"
DFP, ITR, FCA = "dfp", "itr", "fca"
METRICS = (Metric.PRICE_TO_EARNINGS, Metric.PRICE_TO_BOOK, Metric.ROE)

# Códigos de motivo gravados nos campos `missing`.
REASON_NO_CNPJ = "sem_cnpj_cvm"
REASON_NO_STATEMENT = "sem_balanco_cvm"
REASON_OUTDATED = "balanco_anual_desatualizado_cvm"
REASON_NO_ACCOUNT = "conta_nao_encontrada_cvm"
REASON_NO_SHARES = "numero_de_acoes_ausente_cvm"
REASON_BAD_SHARES = "numero_de_acoes_inconsistente"
REASON_NO_QUOTE = "sem_cotacao_brapi"
REASON_EQUITY = "patrimonio_liquido_nao_positivo"
REASON_ZERO_PROFIT = "lucro_12m_zero"
REASON_PARSER = "erro_parser_cvm"

# Teto do CSV descompactado (proteção contra ZIP malicioso).
_MAX_CSV_BYTES = 512 * 1024 * 1024
_SCALES = {"MIL": Decimal(1000), "UNIDADE": Decimal(1)}
_CURRENT = "ÚLTIMO"
_PREVIOUS = "PENÚLTIMO"
_PROFIT_CODE = re.compile(r"3\.[0-9]{2}")
_EQUITY_CODE = re.compile(r"2\.0[0-9]")
_NUMBER = re.compile(r"-?[0-9]{1,18}(\.[0-9]{1,12})?")
_CENTS = Decimal("0.01")
_ROUNDING_NOTE = f"arredondamento={_CENTS} half_up"
# P/L e P/VP dependem da cotação desta outra fonte.
_PRICED_METRICS = frozenset({Metric.PRICE_TO_EARNINGS, Metric.PRICE_TO_BOOK})
# Faixa aceita para (marketCap / cotação) / total de ações.
_MIN_SHARE_RATIO, _MAX_SHARE_RATIO = Decimal("0.5"), Decimal(2)

_BASE_COLUMNS = ("CNPJ_CIA", "DT_REFER", "VERSAO")
_STATEMENT_COLUMNS = (
    *_BASE_COLUMNS,
    "MOEDA",
    "ESCALA_MOEDA",
    "ORDEM_EXERC",
    "DT_FIM_EXERC",
    "CD_CONTA",
    "DS_CONTA",
    "VL_CONTA",
)
# tabela -> (nome no arquivo, colunas exigidas)
_TABLES: dict[str, tuple[str, tuple[str, ...]]] = {
    "dre": ("DRE_ind", (*_STATEMENT_COLUMNS, "DT_INI_EXERC")),
    "bpp": ("BPP_ind", _STATEMENT_COLUMNS),
    "shares": ("composicao_capital", (*_BASE_COLUMNS, "QT_ACAO_TOTAL_CAP_INTEGR")),
}


class CvmParseError(ValueError):
    """Arquivo da CVM (ou dado de uma companhia) fora do formato esperado."""


class _NoData(Exception):
    """Falta um dado da companhia: vira `missing` com o código, nunca zero."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def zip_url(source: SourceConfig, doc: str, year: int) -> str:
    base = source.base_url.rstrip("/")
    return f"{base}/dados/CIA_ABERTA/DOC/{doc.upper()}/DADOS/{doc}_cia_aberta_{year}.zip"


def check_access(http: HttpClient, source: SourceConfig) -> str | None:
    """Acesso mínimo para o `doctor --online`: o FCA, que é pequeno. `None` se está ok."""
    year = utc_now().astimezone(BRT).year
    try:
        response = http.get(SOURCE_ID, zip_url(source, FCA, year))
    except FetchError as exc:
        return str(exc)
    return None if zipfile.is_zipfile(io.BytesIO(response.content)) else "resposta não é um ZIP"


# --- Leitura dos arquivos ---------------------------------------------------------------


@dataclass
class Filing:
    """Um documento (DFP ou ITR) de uma companhia numa data-base, na maior versão."""

    doc: str
    dt_refer: date
    version: int
    url: str
    content_hash: str
    tables: dict[str, list[dict[str, str]]] = field(default_factory=dict)


@dataclass
class Document:
    """Conteúdo de um ZIP, só das companhias pedidas."""

    filings: dict[str, list[Filing]] = field(default_factory=dict)  # por CNPJ
    errors: dict[str, str] = field(default_factory=dict)  # por CNPJ


def _date(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise CvmParseError(f"data inválida: {text[:20]!r}") from None


def _number(text: str) -> Decimal:
    if not _NUMBER.fullmatch(text):
        raise CvmParseError(f"número inválido: {text[:30]!r}")
    return Decimal(text)


def _read_rows(
    archive: zipfile.ZipFile, name: str, required: tuple[str, ...]
) -> Iterator[tuple[dict[str, str], bool]]:
    """Linhas do CSV como (colunas, linha_completa)."""
    try:
        info = archive.getinfo(name)
    except KeyError:
        raise CvmParseError(f"arquivo ausente no ZIP: {name}") from None
    if info.file_size > _MAX_CSV_BYTES:
        raise CvmParseError(f"arquivo grande demais no ZIP: {name}")
    with archive.open(info) as raw:
        text = io.TextIOWrapper(raw, encoding=ENCODING, newline="")
        reader = csv.reader(text, delimiter=";", quoting=csv.QUOTE_NONE)
        header = next(reader, [])
        absent = [c for c in required if c not in header]
        if absent:
            raise CvmParseError(f"colunas ausentes em {name}: {', '.join(absent)}")
        for cells in reader:
            if cells:
                row = {k: v.strip() for k, v in zip(header, cells, strict=False)}
                yield row, len(cells) == len(header)


def read_document(raw: RawRecord, doc: str, year: int, cnpjs: set[str]) -> Document:
    """Lê DRE, BPP e composição do capital individuais de um ZIP de DFP ou ITR.

    Arquivo corrompido ou sem uma coluna lança `CvmParseError`; problema numa linha de uma
    companhia fica em `errors` só dela. Fica apenas a maior `VERSAO` de cada data-base.
    """
    document = Document()
    found: dict[tuple[str, date], dict[int, dict[str, list[dict[str, str]]]]] = {}
    rows_seen = 0
    try:
        with zipfile.ZipFile(io.BytesIO(raw.content)) as archive:
            for table, (label, required) in _TABLES.items():
                name = f"{doc}_cia_aberta_{label}_{year}.csv"
                for row, complete in _read_rows(archive, name, required):
                    rows_seen += 1
                    cnpj = row.get("CNPJ_CIA", "")
                    if cnpj not in cnpjs:
                        continue
                    try:
                        if not complete:
                            raise CvmParseError(f"linha incompleta em {name}")
                        key = (cnpj, _date(row["DT_REFER"]))
                        version = int(_number(row["VERSAO"]))
                    except CvmParseError as exc:
                        document.errors[cnpj] = str(exc)
                        continue
                    versions = found.setdefault(key, {})
                    versions.setdefault(version, {}).setdefault(table, []).append(row)
    except (zipfile.BadZipFile, zlib.error, EOFError, OSError, NotImplementedError, csv.Error):
        raise CvmParseError("ZIP da CVM corrompido ou ilegível") from None
    if not rows_seen:
        raise CvmParseError("ZIP da CVM sem nenhuma linha")
    for (cnpj, dt_refer), versions in found.items():
        version = max(versions)
        filing = Filing(doc, dt_refer, version, raw.url, raw.content_hash, versions[version])
        document.filings.setdefault(cnpj, []).append(filing)
    return document


# --- Contas e cálculo -------------------------------------------------------------------


def _account(
    rows: Sequence[dict[str, str]], code: re.Pattern[str], matches: Callable[[str], bool]
) -> Decimal:
    """Valor em reais da única conta que casa. Nenhuma é ausência; duas é erro."""
    found = [r for r in rows if code.fullmatch(r["CD_CONTA"]) and matches(r["DS_CONTA"])]
    if not found:
        raise _NoData(REASON_NO_ACCOUNT)
    if len(found) > 1:
        raise CvmParseError(f"conta encontrada {len(found)} vezes: {found[0]['DS_CONTA']}")
    row = found[0]
    scale = _SCALES.get(row["ESCALA_MOEDA"])
    if scale is None or row["MOEDA"] != "REAL":
        raise CvmParseError(f"moeda ou escala inesperada: {row['MOEDA']} {row['ESCALA_MOEDA']}")
    return _number(row["VL_CONTA"]) * scale


def _is_profit(description: str) -> bool:
    return description.startswith("Lucro") and description.lower().endswith("do período")


def _is_equity(description: str) -> bool:
    return description == "Patrimônio Líquido"


def _profit(filing: Filing, order: str) -> tuple[Decimal, date, date]:
    """(lucro, início, fim) do acumulado do ano na coluna `order` (atual ou comparativa)."""
    expected_year = filing.dt_refer.year - (1 if order == _PREVIOUS else 0)
    accumulated: list[dict[str, str]] = []
    period: tuple[date, date] | None = None
    for row in filing.tables.get("dre", []):
        if row["ORDEM_EXERC"] != order:
            continue
        start, end = _date(row["DT_INI_EXERC"]), _date(row["DT_FIM_EXERC"])
        # No ITR há o trimestre isolado e o acumulado; só o acumulado começa em 1º de janeiro.
        if start == date(expected_year, 1, 1) and end.year == expected_year:
            if period is not None and period != (start, end):
                raise CvmParseError("DRE com dois acumulados diferentes no mesmo documento")
            period = (start, end)
            accumulated.append(row)
    if period is None:
        raise _NoData(REASON_NO_ACCOUNT)
    return _account(accumulated, _PROFIT_CODE, _is_profit), period[0], period[1]


def _shares(filing: Filing, scale: int) -> Decimal:
    rows = filing.tables.get("shares", [])
    if not rows:
        raise _NoData(REASON_NO_SHARES)
    if len(rows) > 1:
        raise CvmParseError("composição do capital repetida")
    text = rows[0]["QT_ACAO_TOTAL_CAP_INTEGR"]
    if not text:
        raise _NoData(REASON_NO_SHARES)
    total = _number(text) * scale
    if total <= 0:
        raise _NoData(REASON_NO_SHARES)
    return total


def _plain(value: Decimal) -> str:
    """Texto sem expoente e sem zeros decimais à direita."""
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _round(value: Decimal) -> Decimal:
    return value.quantize(_CENTS, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class Figures:
    """Entradas de uma companhia, em reais e em número de ações."""

    profit_ttm: Decimal
    profit_inputs: str
    balance: Filing
    dfp: Filing

    @property
    def reference_at(self) -> datetime:
        day = self.balance.dt_refer
        return datetime(day.year, day.month, day.day, tzinfo=BRT)


def _figures(dfp_filings: Sequence[Filing], itr_filings: Sequence[Filing]) -> Figures:
    """Lucro dos últimos 12 meses e o documento do balanço mais recente."""
    if not dfp_filings:
        raise _NoData(REASON_NO_STATEMENT)
    dfp = max(dfp_filings, key=lambda f: f.dt_refer)
    annual, _, annual_end = _profit(dfp, _CURRENT)
    if annual_end != dfp.dt_refer:
        raise CvmParseError("DRE do DFP não termina na data-base")
    itr = max(itr_filings, key=lambda f: f.dt_refer, default=None)
    if itr is None or itr.dt_refer <= dfp.dt_refer:
        inputs = f"lucro_dfp={_plain(annual)}; dfp={dfp.dt_refer.isoformat()} v{dfp.version}"
        return Figures(annual, inputs, dfp, dfp)
    current, start, end = _profit(itr, _CURRENT)
    previous, _, previous_end = _profit(itr, _PREVIOUS)
    if start != dfp.dt_refer + timedelta(days=1):
        # Falta o DFP do exercício anterior ao do ITR: somar daria um período errado.
        raise _NoData(REASON_OUTDATED)
    if end != itr.dt_refer or (previous_end.month, previous_end.day) != (end.month, end.day):
        raise CvmParseError("períodos da DRE do ITR não correspondem à data-base")
    inputs = (
        f"lucro_dfp={_plain(annual)}; lucro_itr_atual={_plain(current)}; "
        f"lucro_itr_anterior={_plain(previous)}; dfp={dfp.dt_refer.isoformat()} v{dfp.version}; "
        f"itr={itr.dt_refer.isoformat()} v{itr.version}"
    )
    return Figures(annual + current - previous, inputs, itr, dfp)


def _share_count_ok(quote: Quote, shares: Decimal) -> bool:
    if quote.market_cap is None:
        return True
    ratio = quote.market_cap / quote.price / shares
    return _MIN_SHARE_RATIO <= ratio <= _MAX_SHARE_RATIO


class CvmAdapter:
    """Coletor `cvm`: implementa `SourceCollector`."""

    source_id = SOURCE_ID

    def __init__(
        self,
        http: HttpClient,
        source: SourceConfig,
        companies: Mapping[str, Company],
        methodologies: Methodologies,
        run_id: str,
        *,
        quotes: Callable[[], Mapping[str, Quote]],
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        if source.id != SOURCE_ID:
            raise ValueError("configuração de fonte não é da CVM")
        self._http = http
        self._source = source
        self._companies = companies
        self._methodologies = methodologies
        self._run_id = run_id
        self._quotes = quotes
        self._clock = clock

    # -- download ---------------------------------------------------------------------
    def _fetch_document(self, doc: str, year: int, cnpjs: set[str]) -> Document | None:
        """Baixa e lê um ZIP. `None` só quando o arquivo ainda não existe (404)."""
        url = zip_url(self._source, doc, year)
        try:
            response = self._http.get(SOURCE_ID, url)
        except FetchError as exc:
            if exc.status_code == 404:
                return None
            raise
        raw = RawRecord(
            source_id=SOURCE_ID, url=url, content=response.content, fetched_at=utc_now()
        )
        return read_document(raw, doc, year, cnpjs)

    def _load(self, cnpjs: set[str]) -> tuple[list[Document], list[Document]]:
        """DFP do último ano fechado e ITR do ano corrente; o ano anterior a cada um só se
        o arquivo não existir ou não trouxer alguma das companhias. Falha diferente de 404
        derruba a fonte: um balanço antigo nunca entra no lugar de um download que falhou.
        """
        year = self._clock().astimezone(BRT).year

        def load(doc: str, first: int, need_older: bool) -> tuple[list[Document], bool]:
            documents: list[Document] = []
            newest = self._fetch_document(doc, first, cnpjs)
            if newest is not None:
                documents.append(newest)
            incomplete = newest is None or not cnpjs <= newest.filings.keys()
            if incomplete or need_older:
                older = self._fetch_document(doc, first - 1, cnpjs)
                if older is not None:
                    documents.append(older)
            if not documents:
                raise FetchError(f"{SOURCE_ID}: nenhum arquivo {doc.upper()} disponível")
            return documents, incomplete

        dfp, dfp_incomplete = load(DFP, year - 1, False)
        # Com DFP de dois anos atrás, o ITR do ano passado é o que completa os 12 meses.
        itr, _ = load(ITR, year, dfp_incomplete)
        return dfp, itr

    # -- coleta ---------------------------------------------------------------------------
    def collect(self, assets: Sequence[str]) -> CollectResult:
        result = CollectResult()
        wanted = list(dict.fromkeys(assets))
        mapped: list[str] = []
        for asset in wanted:
            if asset in self._companies:
                mapped.append(asset)
            else:
                self._all_missing(result, asset, REASON_NO_CNPJ)
        if not mapped:
            return result
        try:
            dfp, itr = self._load({self._companies[a].cnpj for a in mapped})
        except (FetchError, CvmParseError) as exc:
            result.failures.extend(self._failure(a, str(exc)) for a in mapped)
            return result
        quotes = self._quotes()
        collected_at = self._clock()
        for asset in mapped:
            company = self._companies[asset]
            try:
                self._asset(result, asset, company, dfp, itr, quotes.get(asset), collected_at)
            except _NoData as exc:
                self._all_missing(result, asset, exc.reason)
            except (ValueError, ArithmeticError) as exc:
                self._all_missing(result, asset, REASON_PARSER)
                result.failures.append(self._failure(asset, str(exc)))
        return result

    def _asset(
        self,
        result: CollectResult,
        asset: str,
        company: Company,
        dfp: Sequence[Document],
        itr: Sequence[Document],
        quote: Quote | None,
        collected_at: datetime,
    ) -> None:
        for document in (*dfp, *itr):
            if company.cnpj in document.errors:
                raise CvmParseError(document.errors[company.cnpj])
        figures = _figures(
            [f for d in dfp for f in d.filings.get(company.cnpj, [])],
            [f for d in itr for f in d.filings.get(company.cnpj, [])],
        )
        profit = figures.profit_ttm
        values: dict[Metric, tuple[Decimal, str]] = {}
        missing: dict[Metric, str] = {}

        equity: Decimal | None = None
        try:
            equity = _account(
                [r for r in figures.balance.tables.get("bpp", []) if r["ORDEM_EXERC"] == _CURRENT],
                _EQUITY_CODE,
                _is_equity,
            )
        except _NoData as exc:
            missing[Metric.PRICE_TO_BOOK] = missing[Metric.ROE] = exc.reason
        if equity is not None and equity <= 0:
            missing[Metric.PRICE_TO_BOOK] = missing[Metric.ROE] = REASON_EQUITY
        elif equity is not None:
            values[Metric.ROE] = (
                profit * 100 / equity,
                (
                    f"lucro_12m={_plain(profit)}; patrimonio_liquido={_plain(equity)}; "
                    f"formula=lucro_12m/patrimonio_liquido*100; {figures.profit_inputs}"
                ),
            )

        per_share = [Metric.PRICE_TO_EARNINGS]
        if Metric.PRICE_TO_BOOK not in missing:
            per_share.append(Metric.PRICE_TO_BOOK)
        shares: Decimal | None = None
        blocked: str | None = None
        if quote is None:
            blocked = REASON_NO_QUOTE
        else:
            try:
                shares = _shares(figures.balance, company.share_count_scale)
            except _NoData as exc:
                blocked = exc.reason
            else:
                if not _share_count_ok(quote, shares):
                    blocked = REASON_BAD_SHARES
        if blocked is not None:
            missing.update(dict.fromkeys(per_share, blocked))
        elif quote is not None and shares is not None:
            common = f"acoes={_plain(shares)}; cotacao={_plain(quote.price)}"
            if profit == 0:
                missing[Metric.PRICE_TO_EARNINGS] = REASON_ZERO_PROFIT
            else:
                # cotacao / (lucro / acoes), com uma só divisão para não arredondar o LPA.
                values[Metric.PRICE_TO_EARNINGS] = (
                    quote.price * shares / profit,
                    (
                        f"lucro_12m={_plain(profit)}; {common}; "
                        f"formula=cotacao/(lucro_12m/acoes); {figures.profit_inputs}"
                    ),
                )
            if equity is not None and Metric.PRICE_TO_BOOK in per_share:
                values[Metric.PRICE_TO_BOOK] = (
                    quote.price * shares / equity,
                    (
                        f"patrimonio_liquido={_plain(equity)}; {common}; "
                        f"formula=cotacao/(patrimonio_liquido/acoes); "
                        f"balanco={figures.balance.dt_refer.isoformat()} "
                        f"v{figures.balance.version}"
                    ),
                )

        # Só grava depois de calcular tudo: erro de parser não deixa a companhia pela metade.
        for metric, reason in missing.items():
            result.missing[(asset, metric)] = reason
        for metric, (value, raw_value) in values.items():
            result.observations.append(
                self._observation(asset, metric, _round(value), raw_value, figures, collected_at)
            )

    # -- saída ------------------------------------------------------------------------
    def _methodology_id(self, metric: Metric) -> str:
        methodology = self._methodologies.metrics.get(metric.value)
        source = None if methodology is None else methodology.sources.get(SOURCE_ID)
        return "unknown" if source is None else source.methodology_id

    def _observation(
        self,
        asset: str,
        metric: Metric,
        value: Decimal,
        raw_value: str,
        figures: Figures,
        collected_at: datetime,
    ) -> Observation:
        hashes = f"{figures.dfp.content_hash}:{figures.balance.content_hash}"
        return Observation(
            observation_id=f"{self._run_id}:{SOURCE_ID}:{asset}:{metric.value}",
            asset_id=asset,
            asset_class=AssetClass.STOCK,
            metric=metric,
            raw_value=f"{raw_value}; {_ROUNDING_NOTE}",
            value_decimal=value,
            unit=METRIC_UNIT[metric],
            reference_at=figures.reference_at,
            collected_at=collected_at,
            source_id=SOURCE_ID,
            source_url=figures.balance.url,
            upstream_source=BRAPI_ID if metric in _PRICED_METRICS else None,
            methodology_id=self._methodology_id(metric),
            run_id=self._run_id,
            parser_version=PARSER_VERSION,
            raw_content_hash=hashlib.sha256(hashes.encode()).hexdigest(),
        )

    @staticmethod
    def _all_missing(result: CollectResult, asset: str, reason: str) -> None:
        for metric in METRICS:
            result.missing[(asset, metric)] = reason

    @staticmethod
    def _failure(asset: str, reason: str) -> SourceFailure:
        clean = "".join(c if c.isprintable() else " " for c in reason).strip()
        return SourceFailure(
            asset_id=asset or "?", source_id=SOURCE_ID, reason=clean[:200] or "falha"
        )
