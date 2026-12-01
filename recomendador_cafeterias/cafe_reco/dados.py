"""Carga e limpeza da base de cafeterias."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from .horarios import parse_funcionamento, parse_pico

# Centro de São Paulo (Praça da Sé) – usado para descartar registros fora da Grande SP.
CENTRO_SP = (-23.5505, -46.6333)

# Faixa de preço aproximada por `price_level` do Google (estimada a partir da própria base),
# usada quando preco_minimo/preco_maximo não estão preenchidos.
FAIXA_POR_PRICE_LEVEL = {1: (1, 30), 2: (20, 60), 3: (60, 120), 4: (150, 300)}

_BOOL = {"t": True, "f": False, "true": True, "false": False}


def haversine_km(lat1, lon1, lat2, lon2):
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 6371.0 * 2 * np.arcsin(np.sqrt(a))


def carregar_base(caminho: str | Path, raio_max_km: float = 35.0) -> pd.DataFrame:
    """Lê o CSV, limpa e cria colunas derivadas.

    Colunas criadas:
      - grade_aberto (7x24 bool) / grade_pico (7x24 float) por cafeteria
      - preco_ini / preco_fim (faixa efetiva, inferida do price_level quando necessário)
      - avaliacoes_ajust (winsorizada no p99 – evita que shoppings/mercadões dominem)
      - rating_bayes (rating suavizado pelo nº de avaliações)
    """
    df = pd.read_csv(caminho, sep=";")
    df = df.drop_duplicates("place_id")

    for col in ["tem_site", "faz_entrega", "para_viagem", "mesas_externas", "menu_infantil", "permite_cachorros"]:
        df[col] = df[col].astype(str).str.lower().map(_BOOL).fillna(False).astype(bool)

    # Fora da Grande SP (há registros na BA, MG e interior)
    dist = haversine_km(df.latitude, df.longitude, *CENTRO_SP)
    df = df[dist <= raio_max_km].copy()
    df["dist_centro_km"] = dist[dist <= raio_max_km]

    df["bairro"] = df["bairro"].fillna("").str.strip()
    df = df[df["bairro"] != ""]

    # Faixa de preço efetiva
    ini = df["preco_minimo"].mask(df["preco_minimo"] == 1, 0)  # "1" = faixa R$1–20
    fim = df["preco_maximo"].copy()
    fim = fim.where(~((df["preco_minimo"] >= 200) & (fim <= 200)), 300)  # "R$200+"
    pl_ini = df["price_level"].map(lambda p: FAIXA_POR_PRICE_LEVEL.get(p, (np.nan, np.nan))[0])
    pl_fim = df["price_level"].map(lambda p: FAIXA_POR_PRICE_LEVEL.get(p, (np.nan, np.nan))[1])
    df["preco_ini"] = ini.fillna(pl_ini)
    df["preco_fim"] = fim.fillna(pl_fim)
    df["preco_conhecido"] = df["preco_ini"].notna() & df["preco_fim"].notna()

    # Avaliações e rating
    df["total_avaliacoes"] = df["total_avaliacoes"].fillna(0)
    p99 = df["total_avaliacoes"].quantile(0.99)
    df["avaliacoes_ajust"] = df["total_avaliacoes"].clip(upper=p99)
    media_global = np.average(df["rating"].dropna(), weights=df.loc[df["rating"].notna(), "total_avaliacoes"] + 1)
    m = 30  # "avaliações fictícias" para o prior bayesiano
    n = df["total_avaliacoes"]
    df["rating_bayes"] = (n * df["rating"].fillna(media_global) + m * media_global) / (n + m)
    df["peso"] = np.log1p(df["avaliacoes_ajust"])  # peso de cada café nas médias regionais

    # Horários
    df["grade_aberto"] = df["horarios_funcionamento"].map(parse_funcionamento)
    df["grade_pico"] = df["horarios_pico"].map(parse_pico)
    df["tem_horario"] = df["grade_aberto"].notna()
    df["tem_pico"] = df["grade_pico"].notna()

    df.attrs["rating_global"] = media_global
    return df.reset_index(drop=True)


def criar_regioes(df: pd.DataFrame, nivel: str = "bairro", tamanho_celula_km: float = 1.0) -> pd.DataFrame:
    """Define a coluna `regiao`.

    nivel="bairro": usa o bairro informado.
    nivel="grade": divide a cidade em células de ~`tamanho_celula_km` (útil porque bairros
    têm tamanhos muito diferentes); o nome da célula é o bairro mais frequente nela.
    """
    df = df.copy()
    if nivel == "bairro":
        df["regiao"] = df["bairro"]
    elif nivel == "grade":
        dlat = tamanho_celula_km / 111.0
        dlon = tamanho_celula_km / (111.0 * np.cos(np.radians(CENTRO_SP[0])))
        cel = (np.floor(df.latitude / dlat).astype(int).astype(str) + "_" +
               np.floor(df.longitude / dlon).astype(int).astype(str))
        nome = df.groupby(cel)["bairro"].agg(lambda s: s.value_counts().index[0])
        contagem = nome.groupby(nome).cumcount()
        rotulo = nome + np.where(contagem > 0, " (" + (contagem + 1).astype(str) + ")", "")
        df["regiao"] = cel.map(rotulo)
    else:
        raise ValueError("nivel deve ser 'bairro' ou 'grade'")
    return df
