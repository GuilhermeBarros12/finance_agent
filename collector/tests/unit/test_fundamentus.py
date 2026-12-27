"""Adaptador Fundamentus (T12). Fixture sintética; nenhuma rede."""

import io
import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from collector.cli import main
from collector.contracts import Metric, Unit
from collector.http import HttpClient
from collector.logs import JsonLogger
from collector.pipeline import Pipeline, RunOptions
from collector.settings import load_settings
from collector.sources.base import RawRecord
from collector.sources.fundamentus import FundamentusAdapter, FundamentusParseError
from collector.validation.tolerance import load_tolerances
from fakes import FakeIndicatorSource, FakeStore

PAGE = (
    Path(__file__).resolve().parents[1] / "fixtures" / "fundamentus" / "resultado.html"
).read_text(encoding="utf-8")
URL = "https://www.fundamentus.com.br/resultado.php"
PL, PVP, DY, ROE = (
    Metric.PRICE_TO_EARNINGS,
    Metric.PRICE_TO_BOOK,
    Metric.DIVIDEND_YIELD,
    Metric.ROE,
)
FOUR = {PL, PVP, DY, ROE}
SETTINGS = load_settings({"SCRAPER_CONTACT": "t@example.test"})


def _adapter(handler=None, settings=SETTINGS):
    http = HttpClient(
        settings.sources,
        "t@example.test",
        transport=httpx.MockTransport(handler or (lambda r: httpx.Response(200, text=PAGE))),
        sleep=lambda _us: None,
    )
    return FundamentusAdapter(
        http, settings.sources.get("fundamentus"), settings.methodologies, "run-1"
    )


def _raw(page: str = PAGE, encoding: str = "utf-8") -> RawRecord:
    return RawRecord("fundamentus", URL, page.encode(encoding), datetime.now(UTC))


def _values(result, asset):
    return {o.metric: o.value_decimal for o in result.observations if o.asset_id == asset}


def _missing(result, asset):
    return {m: reason for (a, m), reason in result.missing.items() if a == asset}


def _cell(old: str, new: str) -> str:
    assert f"<td>{old}</td>" in PAGE
    return PAGE.replace(f"<td>{old}</td>", f"<td>{new}</td>", 1)


def test_extrai_os_quatro_indicadores_sem_data_base():
    result = _adapter().parse_page(_raw(), ["DEMO3"])
    assert _values(result, "DEMO3") == {
        PL: Decimal("5.67"),
        PVP: Decimal("1.23"),
        DY: Decimal("7.89"),
        ROE: Decimal("15.40"),
    }
    assert not result.failures and not result.missing
    by_metric = {o.metric: o for o in result.observations}
    assert by_metric[DY].raw_value == "7,89%" and by_metric[DY].unit is Unit.PERCENT
    assert by_metric[PL].unit is Unit.RATIO
    for obs in result.observations:
        assert obs.reference_at is None and obs.currency is None
        assert obs.source_id == "fundamentus" and obs.source_url == URL
        expected = SETTINGS.methodologies.metrics[obs.metric.value].sources["fundamentus"]
        assert obs.methodology_id == expected.methodology_id


def test_methodology_id_vem_da_configuracao():
    methodologies = SETTINGS.methodologies.model_copy(deep=True)
    methodologies.metrics[PL.value].sources["fundamentus"].methodology_id = "m-teste"
    adapter = FundamentusAdapter(
        _adapter()._http, SETTINGS.sources.get("fundamentus"), methodologies, "r"
    )
    by_metric = {o.metric: o for o in adapter.parse_page(_raw(), ["DEMO3"]).observations}
    assert by_metric[PL].methodology_id == "m-teste"


def test_negativos_percentual_com_milhar_e_espacos():
    result = _adapter().parse_page(_raw(), ["TEST4", "DEMO8"])
    test4 = _values(result, "TEST4")
    assert test4[PL] == Decimal("-12.30") and test4[PVP] == Decimal("-0.75")
    assert test4[ROE] == Decimal("-6354.07")
    assert _values(result, "DEMO8") == {
        PL: Decimal("1045.20"),
        PVP: Decimal("2.50"),
        DY: Decimal("13821.20"),
        ROE: Decimal("12.00"),
    }
    assert {o.raw_value for o in result.observations if o.asset_id == "DEMO8"} >= {"1.045,20"}


@pytest.mark.parametrize("metric", [PL, PVP, ROE])
def test_zero_em_pl_pvp_roe_e_marcador_de_ausencia(metric):
    result = _adapter().parse_page(_raw(), ["DEMO5"])
    assert metric not in _values(result, "DEMO5")
    assert _missing(result, "DEMO5")[metric] == "zero_marcador_fundamentus"


def test_dy_zero_e_valor_valido():
    result = _adapter().parse_page(_raw(), ["TEST4"])
    assert _values(result, "TEST4")[DY] == Decimal("0.00")
    assert DY not in _missing(result, "TEST4")


@pytest.mark.parametrize("metric", [PL, PVP, DY, ROE])
def test_traco_e_sempre_missing(metric):
    result = _adapter().parse_page(_raw(), ["TEST6"])
    assert not result.observations and not result.failures
    assert _missing(result, "TEST6")[metric] == "traco_fundamentus"


def test_cotacao_zero_ignora_a_linha_como_sem_negociacao():
    result = _adapter().parse_page(_raw(), ["DEMO7"])
    assert not result.observations and not result.failures
    assert _missing(result, "DEMO7") == {m: "sem_negociacao_fundamentus" for m in FOUR}


@pytest.mark.parametrize("header", ["Papel", "Cotação", "P/L", "P/VP", "Div.Yield", "ROE"])
def test_cabecalho_ausente_e_erro_de_parser(header):
    page = PAGE.replace(f">{header}</a>", ">Outra</a>")
    with pytest.raises(FundamentusParseError, match="cabeçalho"):
        _adapter().parse(_raw(page))


def test_colunas_sao_localizadas_pelo_texto_nao_pela_posicao():
    page = PAGE.replace(">P/L</a>", ">@</a>").replace(">P/VP</a>", ">P/L</a>")
    page = page.replace(">@</a>", ">P/VP</a>")
    values = _values(_adapter().parse_page(_raw(page), ["DEMO3"]), "DEMO3")
    assert values[PL] == Decimal("1.23") and values[PVP] == Decimal("5.67")


@pytest.mark.parametrize(
    "page",
    [
        "<html><body><h1>Erro</h1><p>Serviço indisponível</p></body></html>",
        "",
        PAGE.split("<tbody>")[0] + "<tbody></tbody></table>",
    ],
)
def test_pagina_de_erro_com_http_200_e_detectada(page):
    with pytest.raises(FundamentusParseError):
        _adapter().parse(_raw(page))
    result = _adapter(lambda r: httpx.Response(200, text=page)).collect(["DEMO3", "TEST4"])
    assert not result.observations and not result.missing
    assert [f.asset_id for f in result.failures] == ["DEMO3", "TEST4"]


def test_ticker_ausente_falha_so_aquele_ativo():
    result = _adapter().collect(["DEMO3", "FORA3", "TEST4"])
    assert [(f.asset_id, f.source_id) for f in result.failures] == [("FORA3", "fundamentus")]
    assert {o.asset_id for o in result.observations} == {"DEMO3", "TEST4"}
    assert not _values(result, "FORA3")


def test_linha_truncada_falha_o_ativo():
    page = PAGE[: PAGE.index("<td>13.821,20%</td>")]
    result = _adapter().parse_page(_raw(page), ["DEMO3", "DEMO8"])
    assert [f.asset_id for f in result.failures] == ["DEMO8"]
    assert not _values(result, "DEMO8") and len(_values(result, "DEMO3")) == 4


def test_celula_invalida_perde_so_o_campo():
    result = _adapter().parse_page(_raw(_cell("5,67", "5.67")), ["DEMO3"])
    assert set(_values(result, "DEMO3")) == FOUR - {PL}
    assert _missing(result, "DEMO3") == {PL: "valor_ilegivel_fundamentus"}
    assert [f.asset_id for f in result.failures] == ["DEMO3"]


def test_cotacao_ilegivel_falha_o_ativo():
    result = _adapter().parse_page(_raw(_cell("12,34", "abc")), ["DEMO3"])
    assert not result.observations and [f.asset_id for f in result.failures] == ["DEMO3"]


def test_pagina_em_iso_8859_1():
    page = PAGE.replace('charset="utf-8"', 'charset="iso-8859-1"').replace("“", '"')
    page = page.replace("”", '"')
    result = _adapter().parse_page(_raw(page, "iso-8859-1"), ["DEMO3"])
    assert len(result.observations) == 4


def test_parse_sem_filtro_traz_todos_os_papeis_e_aceita_ticker_com_digito():
    assert {o.asset_id for o in _adapter().parse(_raw())} == {"DEMO3", "TEST4", "DEMO5", "DEMO8"}
    page = PAGE.replace("DEMO3", "B3SA3")
    assert len(_adapter().parse_page(_raw(page), ["B3SA3"]).observations) == 4


def test_uma_requisicao_por_lote():
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(200, text=PAGE)

    _adapter(handler).collect(["DEMO3", "TEST4", "DEMO5", "TEST6"])
    assert seen == [URL]


@pytest.mark.parametrize("status", [403, 500])
def test_falha_http_vira_falha_de_cada_ativo(status):
    result = _adapter(lambda r: httpx.Response(status)).collect(["DEMO3", "TEST4"])
    assert not result.observations and not result.missing
    assert [f.asset_id for f in result.failures] == ["DEMO3", "TEST4"]


def test_pipeline_grava_o_motivo_no_campo_missing():
    store = FakeStore()

    def outra(run_id):
        return FakeIndicatorSource("cvm", run_id, only_assets=["DEMO3"])

    Pipeline(
        settings=SETTINGS,
        tolerances=load_tolerances(),
        universe=["DEMO3", "DEMO5", "FORA3"],
        universe_version="u-1",
        build_adapters=lambda run_id: [_adapter(), outra(run_id)],
        store=store,
        log=JsonLogger(io.StringIO()),
    ).run(RunOptions())
    fields = {(v.asset_id, v.metric): v for v in store.staged.validations}
    assert fields[("DEMO5", PL)].status.value == "missing"
    # o motivo do campo vem antes da falha do ativo registrada por outra fonte
    assert fields[("DEMO5", PL)].reason == "zero_marcador_fundamentus; falha de coleta em: cvm"
    assert fields[("DEMO5", DY)].status.value == "single_source"
    assert fields[("FORA3", PL)].reason == "falha de coleta em: cvm, fundamentus"


def test_cli_registra_o_adaptador_no_lote_real(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _seconds: None)  # intervalo entre requisições

    def handler(request):
        if request.url.host == "www.fundamentus.com.br":
            return httpx.Response(200, text=PAGE.replace("DEMO3", "PETR4"))
        return httpx.Response(404)

    out, err = io.StringIO(), io.StringIO()
    code = main(
        ["run", "--dry-run"],
        environ={"SCRAPER_CONTACT": "t@example.test", "BRAPI_TOKEN": "tok-teste"},
        stdout=out,
        stderr=err,
        transport=httpx.MockTransport(handler),
    )
    assert code == 0, err.getvalue()
    assert json.loads(out.getvalue())["observations_collected"] == 4
