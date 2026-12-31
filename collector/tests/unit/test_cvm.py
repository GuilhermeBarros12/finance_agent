"""Adaptador da CVM com ZIPs sintéticos montados no teste (T13).

Companhias, CNPJs e valores são inventados. DEMO3/DEMO4 são duas classes da mesma
companhia; TEST4 é outra, que informa ações em milhares e usa outros códigos de conta.
"""

from __future__ import annotations

import io
import json
import zipfile
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest
from collector.contracts import Metric, Unit
from collector.http import HttpClient
from collector.logs import JsonLogger
from collector.pipeline import Pipeline, RunOptions
from collector.settings import Company, load_settings
from collector.sources import cvm
from collector.sources.base import CollectResult
from collector.sources.brapi import BrapiAdapter, Quote
from collector.validation.comparability import BRT, check_comparability
from collector.validation.tolerance import load_tolerances
from pydantic import SecretStr, ValidationError

PL, PB, ROE = Metric.PRICE_TO_EARNINGS, Metric.PRICE_TO_BOOK, Metric.ROE
SETTINGS = load_settings({"SCRAPER_CONTACT": "t@example.test"})
DEMO = "11.111.111/0001-11"
TEST = "22.222.222/0001-22"
COMPANIES = {
    "DEMO3": Company(cnpj=DEMO),
    "DEMO4": Company(cnpj=DEMO),
    "TEST4": Company(cnpj=TEST, share_count_scale=1000),
}
ASSETS = list(COMPANIES)
NOW = datetime(2026, 12, 1, 12, tzinfo=UTC)

STATEMENT_HEADER = (
    "CNPJ_CIA;DT_REFER;VERSAO;DENOM_CIA;CD_CVM;GRUPO_DFP;MOEDA;ESCALA_MOEDA;ORDEM_EXERC;"
    "DT_INI_EXERC;DT_FIM_EXERC;CD_CONTA;DS_CONTA;VL_CONTA;ST_CONTA_FIXA"
)
BPP_HEADER = STATEMENT_HEADER.replace("DT_INI_EXERC;", "")
CAPITAL_HEADER = (
    "CNPJ_CIA;DT_REFER;VERSAO;DENOM_CIA;QT_ACAO_ORDIN_CAP_INTEGR;QT_ACAO_PREF_CAP_INTEGR;"
    "QT_ACAO_TOTAL_CAP_INTEGR;QT_ACAO_ORDIN_TESOURO;QT_ACAO_PREF_TESOURO;QT_ACAO_TOTAL_TESOURO"
)

# (cnpj, dt_refer, versão, ordem, início, fim, código, descrição, valor em MIL)
DEMO_PROFIT = "Lucro/Prejuízo do Período"
TEST_PROFIT = "Lucro ou Prejuízo Líquido do Período"


def dre(cnpj, refer, version, order, start, end, value, code="3.11", desc=DEMO_PROFIT, scale="MIL"):
    return (
        f"{cnpj};{refer};{version};FICTICIA;1;DF;REAL;{scale};{order};{start};{end};"
        f"{code};{desc};{value}.0000000000;S"
    )


def bpp(cnpj, refer, version, value, code="2.03", desc="Patrimônio Líquido", order="ÚLTIMO"):
    return (
        f"{cnpj};{refer};{version};FICTICIA;1;DF;REAL;MIL;{order};{refer};{code};{desc};"
        f"{value}.0000000000;S"
    )


def capital(cnpj, refer, version, total):
    return f"{cnpj};{refer};{version};FICTICIA;{total};0;{total};0;0;0"


def dfp_rows() -> dict[str, list[str]]:
    y = ("2025-01-01", "2025-12-31")
    return {
        "DRE_ind": [
            dre(DEMO, "2025-12-31", 1, "ÚLTIMO", *y, 1000),
            dre(DEMO, "2025-12-31", 1, "PENÚLTIMO", "2024-01-01", "2024-12-31", 555),
            # outras contas de resultado que não são o lucro do período
            dre(DEMO, "2025-12-31", 1, "ÚLTIMO", *y, 9999, "3.01", "Receita de Venda"),
            dre(DEMO, "2025-12-31", 1, "ÚLTIMO", *y, 8888, "3.11.01", DEMO_PROFIT),
            dre(TEST, "2025-12-31", 1, "ÚLTIMO", *y, 500, "3.13", TEST_PROFIT),
        ],
        "BPP_ind": [
            bpp(DEMO, "2025-12-31", 1, 4000),
            bpp(TEST, "2025-12-31", 1, 2500, "2.07"),
        ],
        "composicao_capital": [
            capital(DEMO, "2025-12-31", 1, 100000),
            capital(TEST, "2025-12-31", 1, 50),
        ],
    }


def itr_rows() -> dict[str, list[str]]:
    q3, ytd, quarter = "2026-09-30", ("2026-01-01", "2026-09-30"), ("2026-07-01", "2026-09-30")
    prev, prev_q = ("2025-01-01", "2025-09-30"), ("2025-07-01", "2025-09-30")
    rows = {"DRE_ind": [], "BPP_ind": [], "composicao_capital": []}
    # DEMO: versão 1 (valores errados) e versão 2 do mesmo período; vale a 2.
    for version, current, previous, equity in ((1, 7, 3, 111), (2, 900, 700, 5000)):
        rows["DRE_ind"] += [
            dre(DEMO, q3, version, "ÚLTIMO", *ytd, current),
            dre(DEMO, q3, version, "ÚLTIMO", *quarter, 333),
            dre(DEMO, q3, version, "PENÚLTIMO", *prev, previous),
            dre(DEMO, q3, version, "PENÚLTIMO", *prev_q, 222),
        ]
        rows["BPP_ind"] += [
            bpp(DEMO, q3, version, equity),
            bpp(DEMO, q3, version, 1, order="PENÚLTIMO"),
        ]
        rows["composicao_capital"].append(capital(DEMO, q3, version, 100000))
    rows["DRE_ind"] += [
        dre(TEST, q3, 1, "ÚLTIMO", *ytd, 400, "3.13", TEST_PROFIT),
        dre(TEST, q3, 1, "PENÚLTIMO", *prev, 300, "3.13", TEST_PROFIT),
    ]
    rows["BPP_ind"].append(bpp(TEST, q3, 1, 3000, "2.07"))
    rows["composicao_capital"].append(capital(TEST, q3, 1, 50))
    return rows


def make_zip(doc: str, year: int, tables: dict[str, list[str]]) -> bytes:
    headers = {
        "DRE_ind": STATEMENT_HEADER,
        "BPP_ind": BPP_HEADER,
        "composicao_capital": CAPITAL_HEADER,
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for label, lines in tables.items():
            text = "\r\n".join([headers[label], *lines]) + "\r\n"
            archive.writestr(f"{doc}_cia_aberta_{label}_{year}.csv", text.encode("iso-8859-1"))
    return buffer.getvalue()


def files(dfp=None, itr=None) -> dict[str, bytes]:
    return {
        "dfp_cia_aberta_2025.zip": make_zip("dfp", 2025, dfp or dfp_rows()),
        "itr_cia_aberta_2026.zip": make_zip("itr", 2026, itr or itr_rows()),
    }


# P/L de DEMO3: 24,00 × 100.000 / 1.200.000 = 2,00
QUOTES = {
    "DEMO3": Quote(Decimal("24.00")),
    "DEMO4": Quote(Decimal("30.00")),
    "TEST4": Quote(Decimal("12.00")),
}


def collect(
    content: dict[str, bytes] | None = None,
    *,
    quotes=QUOTES,
    assets: Sequence[str] = ASSETS,
    status: dict[str, int] | None = None,
    requests: list[str] | None = None,
    now: datetime = NOW,
    companies=COMPANIES,
) -> CollectResult:
    content = files() if content is None else content

    def handler(request: httpx.Request) -> httpx.Response:
        name = request.url.path.rsplit("/", 1)[-1]
        if requests is not None:
            requests.append(name)
        if status and name in status:
            return httpx.Response(status[name])
        if name not in content:
            return httpx.Response(404)
        return httpx.Response(200, content=content[name])

    with HttpClient(
        SETTINGS.sources,
        "t@example.test",
        transport=httpx.MockTransport(handler),
        sleep=lambda _us: None,
    ) as http:
        adapter = cvm.CvmAdapter(
            http,
            SETTINGS.sources.get("cvm"),
            companies,
            SETTINGS.methodologies,
            "run-1",
            quotes=lambda: quotes,
            clock=lambda: now,
        )
        return adapter.collect(assets)


def values(result: CollectResult) -> dict[tuple[str, Metric], Decimal]:
    return {(o.asset_id, o.metric): o.value_decimal for o in result.observations}


def obs(result: CollectResult, asset: str, metric: Metric):
    [found] = [o for o in result.observations if o.asset_id == asset and o.metric == metric]
    return found


def reasons(result: CollectResult, asset: str) -> dict[Metric, str]:
    return {m: r for (a, m), r in result.missing.items() if a == asset}


def test_lucro_12m_versao_mais_alta_e_indicadores_por_classe():
    result = collect()
    assert not result.failures and not result.missing
    v = values(result)
    # DEMO: lucro 12m = 1000 + 900 - 700 (mil) = 1.200.000; PL 5.000.000; 100.000 ações.
    # A versão 1 do ITR (7, 3, 111) e o trimestre isolado (333, 222) não entram.
    assert v["DEMO3", PL] == Decimal("2.00")
    assert v["DEMO4", PL] == Decimal("2.50")  # mesma companhia, outra cotação
    assert v["DEMO3", PB] == Decimal("0.48")
    assert v["DEMO4", PB] == Decimal("0.60")
    assert v["DEMO3", ROE] == v["DEMO4", ROE] == Decimal("24.00")
    # TEST: conta por descrição (3.13 e 2.07), lucro 600.000, PL 3.000.000, 50 mil ações.
    assert v["TEST4", PL] == Decimal("1.00")
    assert v["TEST4", PB] == Decimal("0.20")
    assert v["TEST4", ROE] == Decimal("20.00")
    assert all(isinstance(o.value_decimal, Decimal) for o in result.observations)


def test_observacao_traz_data_base_fonte_entradas_e_formula():
    result = collect()
    pl = obs(result, "DEMO3", PL)
    assert pl.reference_at == datetime(2026, 9, 30, tzinfo=BRT)
    assert (pl.source_id, pl.unit, pl.methodology_id) == ("cvm", Unit.RATIO, "cvm_dfp_itr_ind")
    assert pl.source_url.endswith("/ITR/DADOS/itr_cia_aberta_2026.zip")
    assert pl.period_start is None and pl.period_end is None
    assert pl.raw_value == (
        "lucro_12m=1200000; acoes=100000; cotacao=24; formula=cotacao/(lucro_12m/acoes); "
        "lucro_dfp=1000000; lucro_itr_atual=900000; lucro_itr_anterior=700000; "
        "dfp=2025-12-31 v1; itr=2026-09-30 v2; arredondamento=0.01 half_up"
    )
    assert pl.upstream_source == obs(result, "DEMO3", PB).upstream_source == "brapi"
    assert obs(result, "DEMO3", ROE).upstream_source is None
    assert pl.collected_at == NOW
    assert "patrimonio_liquido=5000000; acoes=100000" in obs(result, "DEMO3", PB).raw_value
    roe = obs(result, "DEMO3", ROE)
    assert roe.unit is Unit.PERCENT
    assert "formula=lucro_12m/patrimonio_liquido*100" in roe.raw_value
    assert obs(result, "TEST4", PL).raw_value.startswith("lucro_12m=600000; acoes=50000;")


def test_escala_unidade_nao_multiplica():
    dfp = dfp_rows()
    dfp["DRE_ind"][0] = dre(
        DEMO, "2025-12-31", 1, "ÚLTIMO", "2025-01-01", "2025-12-31", 1000000, scale="UNIDADE"
    )
    assert values(collect(files(dfp=dfp)))["DEMO3", PL] == Decimal("2.00")


def test_sem_itr_posterior_usa_o_dfp():
    empty = {
        "DRE_ind": [dre("9", "2026-03-31", 1, "ÚLTIMO", "2026-01-01", "2026-03-31", 1)],
        "BPP_ind": [],
        "composicao_capital": [],
    }
    result = collect(files(itr=empty))
    assert values(result)["DEMO3", ROE] == Decimal("25.00")  # 1.000.000 / 4.000.000
    pl = obs(result, "DEMO3", PL)
    assert pl.reference_at == datetime(2025, 12, 31, tzinfo=BRT)
    assert "/DFP/" in pl.source_url and "lucro_itr" not in pl.raw_value


def test_sem_cotacao_so_o_roe():
    result = collect(quotes={})
    assert set(values(result)) == {(a, ROE) for a in ASSETS}
    assert reasons(result, "DEMO3") == {PL: "sem_cotacao_brapi", PB: "sem_cotacao_brapi"}
    assert not result.failures


@pytest.mark.parametrize(
    ("factor", "ok"),
    [("0.49", False), ("0.5", True), ("1", True), ("2", True), ("2.01", False), ("1000", False)],
)
def test_sanidade_do_numero_de_acoes(factor, ok):
    # marketCap / cotação = 100.000 × fator, contra 100.000 ações informadas.
    cap = Decimal("24.00") * 100000 * Decimal(factor)
    result = collect(quotes={"DEMO3": Quote(Decimal("24.00"), cap)}, assets=["DEMO3"])
    if ok:
        assert set(values(result)) == {("DEMO3", PL), ("DEMO3", PB), ("DEMO3", ROE)}
    else:
        assert set(values(result)) == {("DEMO3", ROE)}
        assert reasons(result, "DEMO3") == {
            PL: "numero_de_acoes_inconsistente",
            PB: "numero_de_acoes_inconsistente",
        }


def test_sanidade_pega_escala_errada():
    # Sem share_count_scale, TEST4 teria 50 ações contra 50 mil do valor de mercado.
    result = collect(
        quotes={"TEST4": Quote(Decimal("12.00"), Decimal(600000))},
        assets=["TEST4"],
        companies={"TEST4": Company(cnpj=TEST)},
    )
    assert reasons(result, "TEST4")[PL] == "numero_de_acoes_inconsistente"
    assert set(values(result)) == {("TEST4", ROE)}


def test_sem_balanco_e_sem_cnpj():
    result = collect(
        assets=["DEMO3", "ZZZZ3", "NOPE3"],
        companies={**COMPANIES, "NOPE3": Company(cnpj="33.333.333/0001-33")},
    )
    assert set(reasons(result, "ZZZZ3").values()) == {"sem_cnpj_cvm"}
    assert set(reasons(result, "NOPE3").values()) == {"sem_balanco_cvm"}
    assert len(reasons(result, "NOPE3")) == 3
    assert {a for a, _ in values(result)} == {"DEMO3"}
    assert not result.failures


@pytest.mark.parametrize("value", [0, -5000])
def test_patrimonio_liquido_zero_ou_negativo(value):
    itr = itr_rows()
    itr["BPP_ind"] = [bpp(DEMO, "2026-09-30", 2, value)]
    result = collect(files(itr=itr), assets=["DEMO3"])
    assert reasons(result, "DEMO3") == {
        PB: "patrimonio_liquido_nao_positivo",
        ROE: "patrimonio_liquido_nao_positivo",
    }
    assert set(values(result)) == {("DEMO3", PL)}


def test_lucro_12m_zero_nao_divide():
    itr = itr_rows()
    itr["DRE_ind"] = [
        dre(DEMO, "2026-09-30", 2, "ÚLTIMO", "2026-01-01", "2026-09-30", 0),
        dre(DEMO, "2026-09-30", 2, "PENÚLTIMO", "2025-01-01", "2025-09-30", 1000),
    ]
    result = collect(files(itr=itr), assets=["DEMO3"])
    assert reasons(result, "DEMO3") == {PL: "lucro_12m_zero"}


@pytest.mark.parametrize(
    ("table", "expected"),
    [
        ("DRE_ind", {PL, PB, ROE}),
        ("BPP_ind", {PB, ROE}),
        ("composicao_capital", {PL, PB}),
    ],
)
def test_conta_ou_composicao_ausente(table, expected):
    itr = itr_rows()
    itr[table] = [line for line in itr[table] if not line.startswith(DEMO)]
    # o documento continua existindo para a companhia por outra tabela
    result = collect(files(itr=itr), assets=["DEMO3"])
    reason = (
        "numero_de_acoes_ausente_cvm"
        if table == "composicao_capital"
        else "conta_nao_encontrada_cvm"
    )
    assert reasons(result, "DEMO3") == dict.fromkeys(expected, reason)
    assert {m for _, m in values(result)} == {PL, PB, ROE} - expected


def test_descricao_parecida_nao_vale_como_conta():
    itr = itr_rows()
    itr["BPP_ind"] = [bpp(DEMO, "2026-09-30", 2, 5, desc="Patrimônio Líquido Consolidado")]
    assert reasons(collect(files(itr=itr)), "DEMO3")[ROE] == "conta_nao_encontrada_cvm"


@pytest.mark.parametrize(
    "extra",
    [
        ("DRE_ind", dre(DEMO, "2026-09-30", 2, "ÚLTIMO", "2026-01-01", "2026-09-30", 1, "3.09")),
        ("BPP_ind", bpp(DEMO, "2026-09-30", 2, 1, "2.08")),
        ("composicao_capital", capital(DEMO, "2026-09-30", 2, 1)),
        ("BPP_ind", f"{DEMO};2026-09-30;2"),  # linha truncada
    ],
)
def test_conta_repetida_ou_linha_quebrada_e_erro_so_da_companhia(extra):
    itr = itr_rows()
    itr[extra[0]].append(extra[1])
    result = collect(files(itr=itr))
    assert set(reasons(result, "DEMO3").values()) == {"erro_parser_cvm"}
    assert {f.asset_id for f in result.failures} == {"DEMO3", "DEMO4"}
    assert {a for a, _ in values(result)} == {"TEST4"}


def test_dfp_de_dois_anos_atras_com_itr_de_outro_exercicio_nao_soma():
    old = dfp_rows()
    old = {k: [x.replace("2025-", "2024-") for x in v] for k, v in old.items()}
    result = collect(
        {
            "dfp_cia_aberta_2024.zip": make_zip("dfp", 2024, old),
            "itr_cia_aberta_2026.zip": make_zip("itr", 2026, itr_rows()),
        }
    )
    assert set(reasons(result, "DEMO3").values()) == {"balanco_anual_desatualizado_cvm"}
    assert not result.observations


def test_downloads_uma_vez_por_lote_e_so_o_necessario():
    requests: list[str] = []
    collect(requests=requests)
    assert requests == ["dfp_cia_aberta_2025.zip", "itr_cia_aberta_2026.zip"]


def test_comeco_do_ano_usa_dfp_e_itr_anteriores():
    old = {k: [x.replace("2025-", "2024-") for x in v] for k, v in dfp_rows().items()}
    previous = {
        k: [x.replace("2025-", "2024-").replace("2026-", "2025-") for x in v]
        for k, v in itr_rows().items()
    }
    requests: list[str] = []
    result = collect(
        {
            "dfp_cia_aberta_2024.zip": make_zip("dfp", 2024, old),
            "itr_cia_aberta_2025.zip": make_zip("itr", 2025, previous),
        },
        requests=requests,
        now=datetime(2026, 1, 15, tzinfo=UTC),
    )
    assert requests == [
        "dfp_cia_aberta_2025.zip",
        "dfp_cia_aberta_2024.zip",
        "itr_cia_aberta_2026.zip",
        "itr_cia_aberta_2025.zip",
    ]
    assert values(result)["DEMO3", PL] == Decimal("2.00")
    assert obs(result, "DEMO3", PL).reference_at == datetime(2025, 9, 30, tzinfo=BRT)


@pytest.mark.parametrize("name", ["dfp_cia_aberta_2025.zip", "itr_cia_aberta_2026.zip"])
def test_falha_de_download_nao_cai_para_balanco_antigo(name):
    requests: list[str] = []
    result = collect(status={name: 403}, requests=requests)
    assert not result.observations and not result.missing
    assert {f.asset_id for f in result.failures} == set(ASSETS)
    assert all("HTTP 403" in f.reason for f in result.failures)
    assert not any("2024" in r or "itr_cia_aberta_2025" in r for r in requests)


@pytest.mark.parametrize(
    "bad",
    [
        b"<html>erro</html>",
        make_zip("itr", 2026, {"DRE_ind": []}),
        make_zip("itr", 2026, {"DRE_ind": [], "BPP_ind": [], "composicao_capital": []}),
    ],
)
def test_arquivo_invalido_derruba_a_fonte_sem_zero(bad):
    result = collect({**files(), "itr_cia_aberta_2026.zip": bad})
    assert not result.observations and not result.missing
    assert {f.asset_id for f in result.failures} == set(ASSETS)


def test_teto_de_resposta_da_fonte_e_configuravel():
    assert SETTINGS.sources.get("cvm").max_response_bytes == 64 * 1024 * 1024
    small = SETTINGS.sources.get("cvm").model_copy(update={"max_response_bytes": 100})
    sources = SETTINGS.sources.model_copy(update={"sources": [small]})
    transport = httpx.MockTransport(lambda _r: httpx.Response(200, content=b"x" * 101))
    with HttpClient(sources, "t@example.test", transport=transport, sleep=lambda _u: None) as http:
        assert "grande demais" in cvm.check_access(http, small)


def test_universo_real_tem_cnpj_para_todos():
    universe = SETTINGS.universe
    assert set(universe.companies) == set(universe.stocks)
    assert universe.companies["ITUB4"].share_count_scale == 1000
    assert universe.companies["PETR4"].share_count_scale == 1
    with pytest.raises(ValidationError):
        Company(cnpj="123")
    with pytest.raises(ValidationError):
        Company(cnpj=DEMO, share_count_scale=10)


def test_brapi_entrega_cotacao_e_valor_de_mercado_do_mesmo_lote():
    """O caminho real: brapi e CVM no pipeline, com a mesma instância da brapi."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "brapi.dev":
            symbol = request.url.params["symbols"]
            data = {"regularMarketPrice": 24.0, "regularMarketTime": "2026-11-30T20:00:00Z"}
            if symbol == "DEMO4":
                data["marketCap"] = 1  # incompatível com 100.000 ações
            body = {"results": [{"symbol": symbol, "data": data}]}
            return httpx.Response(200, content=json.dumps(body).encode())
        return httpx.Response(200, content=files()[request.url.path.rsplit("/", 1)[-1]])

    transport = httpx.MockTransport(handler)
    assets = ["DEMO3", "DEMO4"]
    with HttpClient(
        SETTINGS.sources, "t@example.test", transport=transport, sleep=lambda _u: None
    ) as http:

        def build(run_id: str):
            brapi = BrapiAdapter(http, SETTINGS.sources.get("brapi"), SecretStr("x"), run_id)
            return [
                brapi,
                cvm.CvmAdapter(
                    http,
                    SETTINGS.sources.get("cvm"),
                    COMPANIES,
                    SETTINGS.methodologies,
                    run_id,
                    quotes=lambda: brapi.quotes,
                    clock=lambda: NOW,
                ),
            ]

        report = Pipeline(
            settings=SETTINGS,
            tolerances=load_tolerances(),
            universe=assets,
            universe_version="t",
            build_adapters=build,
            store=None,
            log=JsonLogger(io.StringIO()),
        ).run(RunOptions(dry_run=True))
    # 2 cotações + 3 indicadores de DEMO3 + só o ROE de DEMO4.
    assert report.observations_collected == 6
    assert report.failures == []


def test_brapi_aceita_ticker_com_digito_no_meio():
    def handler(request: httpx.Request) -> httpx.Response:
        body = {
            "results": [
                {
                    "symbol": request.url.params["symbols"],
                    "data": {
                        "regularMarketPrice": 10,
                        "regularMarketTime": "2026-11-30T20:00:00Z",
                    },
                }
            ]
        }
        return httpx.Response(200, content=json.dumps(body).encode())

    with HttpClient(
        SETTINGS.sources,
        "t@example.test",
        transport=httpx.MockTransport(handler),
        sleep=lambda _u: None,
    ) as http:
        adapter = BrapiAdapter(http, SETTINGS.sources.get("brapi"), SecretStr("x"), "r")
        result = adapter.collect(["B3SA3", "3BSA3", "B3S3"])
    assert [o.asset_id for o in result.observations] == ["B3SA3"]
    assert {f.asset_id for f in result.failures} == {"3BSA3", "B3S3"}
    assert adapter.quotes["B3SA3"].price == Decimal(10)


def test_contra_o_fundamentus_sem_data_base_presume_a_data_da_cvm():
    """T13b: com a configuração real, o par é comparado com a data-base da CVM presumida."""
    ours = obs(collect(), "DEMO3", PL)
    theirs = ours.model_copy(
        update={
            "source_id": "fundamentus",
            "methodology_id": "fundamentus_resultado",
            "reference_at": None,
        }
    )
    verdict = check_comparability(theirs, ours, SETTINGS.methodologies.metrics[PL.value])
    assert (verdict.comparable, verdict.reason) == (True, None)
    assert verdict.presumption is not None and verdict.presumption.from_source == "cvm"
    assert theirs.reference_at is None
