"""Parsing de horários de funcionamento e de lotação ("popular times").

Representação interna: matriz booleana/float 7 x 24 (linhas = dias, segunda=0).
"""
from __future__ import annotations

import ast
import json
import re

import numpy as np

DIAS = ["segunda", "terca", "quarta", "quinta", "sexta", "sabado", "domingo"]
DIAS_LABEL = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"]
DIAS_EN = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
HORAS_PICO = list(range(6, 24))  # horas presentes no "popular times"

_HORA_RE = re.compile(r"(\d{1,2}):(\d{2})\s*([AP]M)?", re.I)
_ESPACOS = str.maketrans({" ": " ", " ": " ", "\xa0": " "})


def _limpar_aspas(s: str) -> str:
    """O CSV veio com aspas duplicadas de forma irregular ('"chave'")."""
    return s.replace('"', "")


def _para_hora(h: int, m: int, meridiano: str | None) -> float:
    if meridiano:
        meridiano = meridiano.upper()
        if meridiano == "AM" and h == 12:
            h = 0
        elif meridiano == "PM" and h != 12:
            h += 12
    return h + m / 60


def _intervalo(texto: str) -> tuple[float, float] | None:
    partes = _HORA_RE.findall(texto)
    if len(partes) != 2:
        return None
    (h1, m1, mer1), (h2, m2, mer2) = partes
    # O Google omite AM/PM do início quando é igual ao do fim ("12:00 – 8:00 PM").
    ini = _para_hora(int(h1), int(m1), mer1 or mer2)
    fim = _para_hora(int(h2), int(m2), mer2 or mer1)
    if fim <= ini:  # atravessa a meia-noite (ou termina às 00:00)
        fim += 24
    return ini, fim


def parse_funcionamento(valor) -> np.ndarray | None:
    """Converte a coluna `horarios_funcionamento` em matriz 7x24 (True = aberto)."""
    if not isinstance(valor, str) or not valor.strip():
        return None
    try:
        linhas = ast.literal_eval(_limpar_aspas(valor))
    except (ValueError, SyntaxError):
        return None
    grade = np.zeros((7, 24), dtype=bool)
    for linha in linhas:
        linha = linha.translate(_ESPACOS)
        if ": " not in linha:
            continue
        dia_en, resto = linha.split(": ", 1)
        if dia_en not in DIAS_EN:
            continue
        d = DIAS_EN.index(dia_en)
        resto = resto.strip()
        if resto.lower().startswith("open 24"):
            grade[d, :] = True
            continue
        if resto.lower().startswith("closed"):
            continue
        for trecho in resto.split(","):
            iv = _intervalo(trecho)
            if iv is None:
                continue
            ini, fim = iv
            for h in range(int(np.floor(ini)), int(np.ceil(fim))):
                grade[(d + h // 24) % 7, h % 24] = True
    return grade


def parse_pico(valor) -> np.ndarray | None:
    """Converte `horarios_pico` em matriz 7x24 com lotação 0-100 (NaN fora das 6h-23h)."""
    if not isinstance(valor, str) or not valor.strip():
        return None
    try:
        dado = json.loads(_limpar_aspas(valor).replace("'", '"'))
    except json.JSONDecodeError:
        return None
    if not dado.get("disponivel") or not dado.get("dias"):
        return None
    grade = np.full((7, 24), np.nan)
    for d, nome in enumerate(DIAS):
        horas = (dado["dias"].get(nome) or {}).get("horas") or {}
        for h, v in horas.items():
            if v is not None:
                grade[d, int(h)] = float(v)
    return grade


def janela_usuario(abertura: str, fechamento: str, dias: list[int] | None = None) -> np.ndarray:
    """Matriz 7x24 com o horário de funcionamento desejado pelo usuário.

    abertura/fechamento no formato "HH:MM"; `dias` = índices (0=segunda). Padrão: todos.
    """
    def _h(s: str) -> float:
        h, m = s.strip().split(":")
        return int(h) + int(m) / 60

    ini, fim = _h(abertura), _h(fechamento)
    if fim <= ini:
        fim += 24
    dias = list(range(7)) if dias is None else dias
    grade = np.zeros((7, 24), dtype=bool)
    for d in dias:
        for h in range(int(np.floor(ini)), int(np.ceil(fim))):
            grade[(d + h // 24) % 7, h % 24] = True
    return grade


def formatar_hora(h: int) -> str:
    return f"{h:02d}h"
