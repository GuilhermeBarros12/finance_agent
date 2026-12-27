import copy

import pytest
import yaml
from collector.settings import DEFAULT_METHODOLOGIES_PATH, Verdict, load_methodologies
from pydantic import ValidationError


def _raw() -> dict:
    return yaml.safe_load(DEFAULT_METHODOLOGIES_PATH.read_text(encoding="utf-8"))


def _write(tmp_path, data) -> object:
    p = tmp_path / "m.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    return p


def test_arquivo_real_carrega():
    m = load_methodologies()
    assert m.version == "provisoria-2"
    assert m.metrics["quote_price"].verdict is Verdict.SINGLE_SOURCE


def test_so_pl_pvp_e_roe_sao_comparaveis_com_a_cvm():
    m = load_methodologies()
    for name in ("price_to_book", "price_to_earnings", "roe"):
        metric = m.metrics[name]
        assert metric.verdict is Verdict.COMPARABLE
        fundamentus, cvm = metric.sources["fundamentus"], metric.sources["cvm"]
        assert (fundamentus.formula, fundamentus.window, fundamentus.basis) == (
            cvm.formula,
            cvm.window,
            cvm.basis,
        )
        assert cvm.formula and cvm.window == "ttm"
        # O Fundamentus não informa data-base: não é declarado como se informasse.
        assert fundamentus.reference_date_available is False
    assert m.metrics["dividend_yield"].verdict is Verdict.SINGLE_SOURCE
    assert set(m.metrics["dividend_yield"].sources) == {"fundamentus"}


def test_veredito_invalido_e_rejeitado(tmp_path):
    data = copy.deepcopy(_raw())
    data["metrics"]["roe"]["verdict"] = "quase_comparavel"
    with pytest.raises(ValidationError):
        load_methodologies(_write(tmp_path, data))


def test_metrica_ausente_e_rejeitada(tmp_path):
    data = copy.deepcopy(_raw())
    del data["metrics"]["roe"]
    with pytest.raises(ValidationError):
        load_methodologies(_write(tmp_path, data))


def test_campo_extra_e_rejeitado(tmp_path):
    data = copy.deepcopy(_raw())
    data["metrics"]["roe"]["sources"]["fundamentus"]["inventado"] = 1
    with pytest.raises(ValidationError):
        load_methodologies(_write(tmp_path, data))
