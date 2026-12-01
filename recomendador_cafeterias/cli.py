"""Linha de comando do recomendador.

Exemplos:
    python cli.py --abertura 07:00 --fechamento 19:00 --entrega sim --para-viagem sim \
                  --preco-min 20 --preco-max 60
    python cli.py --preco-min 40 --preco-max 100 --concorrencia nenhuma --dias seg,ter,qua,qui,sex
    python cli.py --nivel grade --top 5 --saida recomendacoes.csv
"""
from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from cafe_reco import PerfilCafeteria, Recomendador

DIAS_CURTOS = ["seg", "ter", "qua", "qui", "sex", "sab", "dom"]
BASE_PADRAO = Path(__file__).parent / "data" / "cafeterias.csv"


def _sim_nao(v: str):
    return {"sim": True, "nao": False, "não": False, "indiferente": None}[v.lower()]


def main():
    ap = argparse.ArgumentParser(description="Recomenda regiões para abrir uma cafeteria.")
    ap.add_argument("--base", default=str(BASE_PADRAO))
    ap.add_argument("--abertura", default="07:00", help="HH:MM")
    ap.add_argument("--fechamento", default="19:00", help="HH:MM")
    ap.add_argument("--dias", default="seg,ter,qua,qui,sex,sab,dom", help="ex.: seg,ter,qua,qui,sex")
    ap.add_argument("--entrega", default="indiferente", help="sim | nao | indiferente")
    ap.add_argument("--para-viagem", default="indiferente", help="sim | nao | indiferente")
    ap.add_argument("--preco-min", type=float, default=20)
    ap.add_argument("--preco-max", type=float, default=60)
    ap.add_argument("--concorrencia", default="indiferente", choices=["indiferente", "baixa", "nenhuma"])
    ap.add_argument("--max-concorrentes", type=int, default=None)
    ap.add_argument("--nivel", default="bairro", choices=["bairro", "grade"])
    ap.add_argument("--min-cafes", type=int, default=3)
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--detalhar", type=int, default=3, help="quantas regiões detalhar (dias/horários)")
    ap.add_argument("--saida", help="salvar ranking em CSV")
    a = ap.parse_args()

    perfil = PerfilCafeteria(
        abertura=a.abertura, fechamento=a.fechamento,
        dias_funcionamento=[DIAS_CURTOS.index(d.strip()[:3].lower()) for d in a.dias.split(",")],
        faz_entrega=_sim_nao(a.entrega), para_viagem=_sim_nao(a.para_viagem),
        preco_minimo=a.preco_min, preco_maximo=a.preco_max,
        concorrencia=a.concorrencia, max_concorrentes=a.max_concorrentes,
    )
    rec = Recomendador(a.base, nivel_regiao=a.nivel, min_cafes=a.min_cafes)
    ranking = rec.recomendar(perfil, top_n=a.top)

    pd.set_option("display.width", 200)
    if ranking.empty:
        print("Nenhuma região atende aos filtros. Tente concorrencia='baixa' ou ampliar a faixa de preço.")
        return
    cols = ["regiao", "score", "n_cafes", "n_concorrentes", "total_avaliacoes", "rating_regiao", "lotacao_regiao"]
    print("\n=== MELHORES REGIÕES ===\n")
    print(ranking[cols].round(2).to_string())

    for _, linha in ranking.head(a.detalhar).iterrows():
        md = rec.melhores_dias(linha.regiao, perfil)
        print(f"\n--- {linha.regiao} (score {linha.score}) ---")
        print(linha.motivos)
        print(f"Base de horários: {md['fonte']}")
        if "classificacao" in md["dias"]:
            print(md["dias"][["dia", "classificacao", "lotacao_media", "hora_pico", "melhores_horas",
                              "pct_cafes_abertos", "voce_abre"]].to_string())
        for s in md["sugestoes"]:
            print(" •", s)
        dif = rec.diferenciais(linha.regiao)
        raros = dif[dif.oportunidade == "Alta"].atributo.tolist()
        if raros:
            print(" • Diferenciais raros na região:", ", ".join(raros))

    if a.saida:
        ranking.to_csv(a.saida, sep=";", encoding="utf-8-sig")
        print(f"\nRanking salvo em {a.saida}")


if __name__ == "__main__":
    main()
