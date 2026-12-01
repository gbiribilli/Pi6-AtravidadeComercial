from pathlib import Path

import numpy as np
import pytest

from cafe_reco import PerfilCafeteria, Recomendador, carregar_base
from cafe_reco.horarios import janela_usuario, parse_funcionamento, parse_pico

BASE = Path(__file__).parents[1] / "data" / "cafeterias.csv"


def _fmt(*linhas):
    # reproduz o formato (com aspas quebradas) do CSV original
    return "[" + ", ".join(f"'\"{l}'\"" for l in linhas) + "]"


def test_parse_funcionamento_intervalos():
    g = parse_funcionamento(_fmt(
        "Monday: 7:00 AM – 7:00 PM",
        "Tuesday: 12:00 – 8:00 PM",
        "Wednesday: Closed",
        "Thursday: Open 24 hours",
        "Friday: 6:00 PM – 2:00 AM",
    ))
    assert g[0, 7] and g[0, 18] and not g[0, 19] and not g[0, 6]
    assert g[1, 12] and g[1, 19] and not g[1, 11]  # "12:00 – 8:00 PM" = meio-dia
    assert not g[2].any()
    assert g[3].all()
    assert g[4, 23] and g[5, 0] and g[5, 1] and not g[5, 2]  # atravessa a meia-noite


def test_parse_pico():
    txt = "{'dias'\": {'\"segunda'\": {'\"horas'\": {'\"8'\": 40, '\"9'\": 80}}}, '\"disponivel'\": true}"
    g = parse_pico(txt)
    assert g[0, 8] == 40 and g[0, 9] == 80 and np.isnan(g[1, 8])
    assert parse_pico("{'disponivel'\": false}") is None


def test_janela_usuario():
    j = janela_usuario("07:00", "19:00", [0, 1])
    assert j[0, 7] and j[0, 18] and not j[0, 19] and not j[2].any()


@pytest.fixture(scope="module")
def rec():
    return Recomendador(carregar_base(BASE))


def test_base_limpa(rec):
    assert (rec.base.dist_centro_km <= 35).all()
    assert rec.base.place_id.is_unique


def test_recomendar_ordenado(rec):
    r = rec.recomendar(PerfilCafeteria(), top_n=10)
    assert len(r) == 10
    assert r.score.is_monotonic_decreasing
    assert (r.n_cafes >= 3).all()


def test_sem_concorrencia(rec):
    r = rec.recomendar(PerfilCafeteria(concorrencia="nenhuma"), top_n=50)
    assert not r.empty and (r.n_concorrentes == 0).all()


def test_concorrencia_baixa(rec):
    r = rec.recomendar(PerfilCafeteria(concorrencia="baixa", max_concorrentes=1), top_n=50)
    assert (r.n_concorrentes <= 1).all()


def test_entrega_muda_concorrentes(rec):
    sem = rec.similaridade(PerfilCafeteria(faz_entrega=None)).concorrente_direto.sum()
    com = rec.similaridade(PerfilCafeteria(faz_entrega=True)).concorrente_direto.sum()
    assert com != sem


def test_melhores_dias(rec):
    p = PerfilCafeteria(dias_funcionamento=[0, 1, 2, 3, 4])
    regiao = rec.recomendar(p, top_n=1).regiao.iloc[0]
    md = rec.melhores_dias(regiao, p)
    assert len(md["dias"]) == 7
    assert md["dias"].indice_oportunidade.is_monotonic_decreasing
    assert md["sugestoes"]
    # o "seu dia mais forte" deve ser um dia em que a cafeteria abre
    assert not any(d in md["sugestoes"][0] for d in ("Sábado", "Domingo"))


def test_regiao_grade():
    r = Recomendador(carregar_base(BASE), nivel_regiao="grade").recomendar(PerfilCafeteria(), top_n=5)
    assert len(r) == 5
