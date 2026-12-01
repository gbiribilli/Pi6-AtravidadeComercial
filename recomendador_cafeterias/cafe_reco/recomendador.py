"""Motor de recomendação de regiões para abrir uma cafeteria.

Fluxo:
1. O usuário descreve a cafeteria que quer abrir (`PerfilCafeteria`).
2. Cada cafeteria existente recebe uma *similaridade* com esse perfil (preço, horário e
   serviços). Quem é muito parecido vira **concorrente direto**.
3. Cada região é pontuada em 5 dimensões (0–1, por percentil entre as regiões elegíveis):
     - demanda        → volume de avaliações (proxy de fluxo de clientes)
     - qualidade      → rating médio (bayesiano) – público que valoriza café
     - afinidade_preco→ fatia do mercado local na sua faixa de preço
     - movimento      → lotação média ("popular times") no SEU horário de funcionamento
     - oportunidade   → demanda por concorrente direto + lacuna de qualidade dos concorrentes
4. Score final (0–100) = soma ponderada × fator de confiança (nº de cafés na região).
"""
from __future__ import annotations

import warnings
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .dados import carregar_base, criar_regioes, haversine_km
from .horarios import DIAS_LABEL, HORAS_PICO, formatar_hora, janela_usuario

PESOS_PADRAO = {
    "demanda": 0.30,
    "qualidade": 0.15,
    "afinidade_preco": 0.15,
    "movimento": 0.15,
    "oportunidade": 0.25,
}

NOMES_COMPONENTES = {
    "demanda": "alta demanda (muitas avaliações)",
    "qualidade": "público exigente (cafés bem avaliados)",
    "afinidade_preco": "público na sua faixa de preço",
    "movimento": "bom movimento no seu horário",
    "oportunidade": "pouca concorrência para a demanda existente",
}

ALERTAS_COMPONENTES = {
    "demanda": "demanda baixa (poucas avaliações na região)",
    "qualidade": "cafés da região com rating abaixo da média",
    "afinidade_preco": "pouco público na sua faixa de preço",
    "movimento": "pouco movimento no seu horário",
    "oportunidade": "muitos concorrentes diretos para a demanda",
}


@dataclass
class PerfilCafeteria:
    """A cafeteria que se deseja abrir."""

    abertura: str = "07:00"
    fechamento: str = "19:00"
    dias_funcionamento: list[int] | None = None  # 0=segunda … 6=domingo; None = todos
    faz_entrega: bool | None = None  # None = indiferente
    para_viagem: bool | None = None
    preco_minimo: float = 20
    preco_maximo: float = 60
    # "indiferente": só pontua; "baixa": até `max_concorrentes` (padrão 2) e mais peso à
    # oportunidade; "nenhuma": apenas regiões sem concorrente direto.
    concorrencia: str = "indiferente"
    max_concorrentes: int | None = None
    pesos: dict[str, float] = field(default_factory=lambda: dict(PESOS_PADRAO))

    def janela(self) -> np.ndarray:
        return janela_usuario(self.abertura, self.fechamento, self.dias_funcionamento)


def _rank(s: pd.Series) -> pd.Series:
    """Percentil 0–1 (empates recebem a média)."""
    if s.nunique() <= 1:
        return pd.Series(0.5, index=s.index)
    return (s.rank(method="average") - 1) / (s.notna().sum() - 1)


def _media_pond(valores: pd.Series, pesos: pd.Series) -> float:
    m = valores.notna() & (pesos > 0)
    if not m.any():
        return np.nan
    return float(np.average(valores[m], weights=pesos[m]))


def _encolher(valor, n, prior, k=3.0):
    """Shrinkage bayesiano: regiões com poucos dados puxadas para a média global."""
    valor = np.where(pd.isna(valor), prior, valor)
    return (n * valor + k * prior) / (n + k)


class Recomendador:
    def __init__(self, base: pd.DataFrame | str, nivel_regiao: str = "bairro",
                 min_cafes: int = 3, limiar_concorrente: float = 0.65):
        if isinstance(base, str):
            base = carregar_base(base)
        self.base = criar_regioes(base, nivel_regiao)
        self.base.attrs = base.attrs
        self.nivel_regiao = nivel_regiao
        self.min_cafes = min_cafes
        self.limiar_concorrente = limiar_concorrente

    # ------------------------------------------------------------------ similaridade
    def similaridade(self, perfil: PerfilCafeteria) -> pd.DataFrame:
        """Similaridade (0–1) de cada cafeteria existente com o perfil desejado."""
        df = self.base
        u_ini, u_fim = perfil.preco_minimo, perfil.preco_maximo
        largura = max(u_fim - u_ini, 1)
        sobrep = (np.minimum(df.preco_fim, u_fim) - np.maximum(df.preco_ini, u_ini)).clip(lower=0)
        # largura da faixa do café também conta: R$20–200 "toca" em tudo, mas é menos parecido
        larg_cafe = (df.preco_fim - df.preco_ini).clip(lower=1)
        s_preco = (sobrep / np.maximum(largura, larg_cafe)).clip(0, 1)
        s_preco = s_preco.where(df.preco_conhecido, 0.5)

        janela = perfil.janela()
        horas_u = janela.sum()
        s_hor = df.grade_aberto.map(lambda g: (g & janela).sum() / horas_u if g is not None else 0.5)

        oferecidos = [c for c in ("faz_entrega", "para_viagem") if getattr(perfil, c)]
        s_serv = df[oferecidos].mean(axis=1) if oferecidos else pd.Series(1.0, index=df.index)

        out = pd.DataFrame({"sim_preco": s_preco, "sim_horario": s_hor.astype(float), "sim_servicos": s_serv})
        out["similaridade"] = 0.5 * out.sim_preco + 0.3 * out.sim_horario + 0.2 * out.sim_servicos
        out["concorrente_direto"] = out.similaridade >= self.limiar_concorrente
        out["afinidade_preco"] = (s_preco >= 0.5).astype(float).where(df.preco_conhecido)
        return out

    # ------------------------------------------------------------------ métricas por região
    def _metricas_regioes(self, perfil: PerfilCafeteria) -> pd.DataFrame:
        df = self.base.join(self.similaridade(perfil))
        janela = perfil.janela()
        rating_global = self.base.attrs["rating_global"]

        def lotacao_janela(row):
            p = row.grade_pico
            if p is None:
                return np.nan
            aberto = row.grade_aberto if row.grade_aberto is not None else (np.nan_to_num(p) > 0)
            m = janela & aberto & ~np.isnan(p)
            return float(p[m].mean()) if m.any() else np.nan

        df["lotacao_janela"] = df.apply(lotacao_janela, axis=1)

        linhas = []
        for regiao, g in df.groupby("regiao"):
            conc = g[g.concorrente_direto]
            linhas.append({
                "regiao": regiao,
                "n_cafes": len(g),
                "latitude": g.latitude.mean(),
                "longitude": g.longitude.mean(),
                "total_avaliacoes": int(g.total_avaliacoes.sum()),
                "demanda_bruta": g.avaliacoes_ajust.sum(),
                "rating_medio": _media_pond(g.rating_bayes, g.peso),
                "afinidade_bruta": _media_pond(g.afinidade_preco, g.peso),
                "lotacao_bruta": _media_pond(g.lotacao_janela, g.peso),
                "n_com_pico": int(g.lotacao_janela.notna().sum()),
                "n_concorrentes": len(conc),
                "rating_concorrentes": _media_pond(conc.rating_bayes, conc.peso) if len(conc) else np.nan,
                "pct_entrega": g.faz_entrega.mean(),
                "pct_para_viagem": g.para_viagem.mean(),
            })
        r = pd.DataFrame(linhas)

        # médias globais para shrinkage
        g_af = _media_pond(df.afinidade_preco, df.peso)
        g_lot = _media_pond(df.lotacao_janela, df.peso)
        r["rating_regiao"] = _encolher(r.rating_medio, r.n_cafes, rating_global)
        r["afinidade_regiao"] = _encolher(r.afinidade_bruta, r.n_cafes, g_af)
        r["lotacao_regiao"] = _encolher(r.lotacao_bruta, r.n_com_pico, g_lot)
        r["demanda_por_concorrente"] = r.demanda_bruta / (1 + r.n_concorrentes)
        r["lacuna_qualidade"] = (rating_global - r.rating_concorrentes).fillna(0.5)  # sem concorrente = lacuna máxima
        r["confianca"] = (r.n_cafes / 10).clip(upper=1)
        return r

    # ------------------------------------------------------------------ recomendação
    def recomendar(self, perfil: PerfilCafeteria, top_n: int = 10) -> pd.DataFrame:
        r = self._metricas_regioes(perfil)
        r = r[r.n_cafes >= self.min_cafes].copy()

        pesos = dict(perfil.pesos)
        if perfil.concorrencia == "nenhuma":
            r = r[r.n_concorrentes == 0]
        elif perfil.concorrencia == "baixa":
            limite = 2 if perfil.max_concorrentes is None else perfil.max_concorrentes
            r = r[r.n_concorrentes <= limite]
            pesos["oportunidade"] = pesos.get("oportunidade", 0) + 0.15
        elif perfil.max_concorrentes is not None:
            r = r[r.n_concorrentes <= perfil.max_concorrentes]

        if r.empty:
            return r

        comp = pd.DataFrame(index=r.index)
        comp["demanda"] = _rank(np.log1p(r.demanda_bruta))
        comp["qualidade"] = _rank(r.rating_regiao)
        comp["afinidade_preco"] = _rank(r.afinidade_regiao)
        comp["movimento"] = _rank(r.lotacao_regiao)
        comp["oportunidade"] = 0.7 * _rank(r.demanda_por_concorrente) + 0.3 * _rank(r.lacuna_qualidade)

        total_p = sum(pesos.values())
        bruto = sum(comp[k] * w for k, w in pesos.items()) / total_p
        r["score"] = (100 * bruto * (0.8 + 0.2 * r.confianca)).round(1)
        for k in comp:
            r[f"c_{k}"] = comp[k].round(3)

        r["motivos"] = [self._explicar(comp.loc[i], r.loc[i]) for i in r.index]
        r = r.sort_values("score", ascending=False).head(top_n).reset_index(drop=True)
        r.index = r.index + 1
        r.index.name = "posicao"
        return r

    @staticmethod
    def _explicar(comp: pd.Series, linha: pd.Series) -> str:
        fortes = comp.sort_values(ascending=False)
        texto = [NOMES_COMPONENTES[k] for k, v in fortes.items() if v >= 0.6][:3]
        partes = ["Pontos fortes: " + "; ".join(texto)] if texto else []
        fracos = [ALERTAS_COMPONENTES[k] for k, v in fortes.items() if v < 0.35][:2]
        if fracos:
            partes.append("Atenção: " + "; ".join(fracos))
        if linha.n_cafes < 6:
            partes.append(f"Base pequena ({linha.n_cafes} cafés) – confirme em campo")
        return ". ".join(partes) + "."

    # ------------------------------------------------------------------ cafés de uma região
    def cafes_da_regiao(self, regiao: str, perfil: PerfilCafeteria | None = None) -> pd.DataFrame:
        df = self.base
        if perfil is not None:
            df = df.join(self.similaridade(perfil))
        g = df[df.regiao == regiao]
        cols = ["nome", "endereco", "rating", "total_avaliacoes", "preco_ini", "preco_fim",
                "faz_entrega", "para_viagem", "latitude", "longitude"]
        if perfil is not None:
            cols += ["similaridade", "concorrente_direto"]
        return g[cols].sort_values("total_avaliacoes", ascending=False)

    def _cafes_para_horarios(self, regiao: str, raio_km: float = 1.5, minimo: int = 3) -> tuple[pd.DataFrame, str]:
        g = self.base[self.base.regiao == regiao]
        fonte = f"{int(g.tem_pico.sum())} cafés da região"
        if g.tem_pico.sum() < minimo:
            lat, lon = g.latitude.mean(), g.longitude.mean()
            d = haversine_km(self.base.latitude, self.base.longitude, lat, lon)
            g = self.base[d <= raio_km]
            fonte = f"{int(g.tem_pico.sum())} cafés num raio de {raio_km:g} km (poucos dados no bairro)"
        return g, fonte

    # ------------------------------------------------------------------ melhores dias / horários
    def mapa_calor(self, regiao: str) -> tuple[pd.DataFrame, pd.DataFrame, str]:
        """Lotação média (0–100) e % de cafés abertos por dia × hora na região."""
        g, fonte = self._cafes_para_horarios(regiao)
        soma = np.zeros((7, 24))
        peso = np.zeros((7, 24))
        for p, a, w in zip(g.grade_pico, g.grade_aberto, g.peso):
            if p is None:
                continue
            aberto = a if a is not None else (np.nan_to_num(p) > 0)
            m = aberto & ~np.isnan(p)
            soma[m] += p[m] * w
            peso[m] += w
        with np.errstate(invalid="ignore", divide="ignore"):
            lot = np.where(peso > 0, soma / peso, np.nan)
        grades = [a for a in g.grade_aberto if a is not None]
        oferta = np.mean(grades, axis=0) * 100 if grades else np.full((7, 24), np.nan)
        horas = HORAS_PICO
        lot_df = pd.DataFrame(lot[:, horas], index=DIAS_LABEL, columns=[formatar_hora(h) for h in horas])
        of_df = pd.DataFrame(oferta[:, horas], index=DIAS_LABEL, columns=[formatar_hora(h) for h in horas])
        return lot_df, of_df, fonte

    def melhores_dias(self, regiao: str, perfil: PerfilCafeteria) -> dict:
        """Ranking dos dias e sugestões de horário para a região, no horário do usuário.

        Lotação = média ponderada dos "popular times" das cafeterias da região, considerando
        só as horas em que cada uma está aberta. O índice de oportunidade desconta a fatia de
        cafés abertos (muito movimento com poucos cafés abertos = melhor).
        """
        lot_df, of_df, fonte = self.mapa_calor(regiao)
        lot, oferta = lot_df.to_numpy(), of_df.to_numpy()
        # janela do usuário recortada nas horas do popular times; dias fora do funcionamento
        # também são avaliados (para mostrar se valeria abrir neles)
        jan_todos = janela_usuario(perfil.abertura, perfil.fechamento, None)[:, HORAS_PICO]
        jan = perfil.janela()[:, HORAS_PICO]
        dias_func = set(range(7)) if perfil.dias_funcionamento is None else set(perfil.dias_funcionamento)

        linhas = []
        for d in range(7):
            m = jan_todos[d] & ~np.isnan(lot[d])
            if not m.any():
                linhas.append({"dia": DIAS_LABEL[d], "lotacao_media": np.nan})
                continue
            v = lot[d][m]
            horas_d = np.array(HORAS_PICO)[m]
            of = np.nanmean(oferta[d][m]) if not np.all(np.isnan(oferta[d][m])) else np.nan
            top = horas_d[np.argsort(-v)[:3]]
            linhas.append({
                "dia": DIAS_LABEL[d],
                "lotacao_media": round(float(v.mean()), 1),
                "hora_pico": formatar_hora(int(horas_d[np.argmax(v)])),
                "lotacao_pico": round(float(v.max()), 1),
                "melhores_horas": ", ".join(formatar_hora(int(h)) for h in sorted(top)),
                "pct_cafes_abertos": round(float(of), 1) if not np.isnan(of) else np.nan,
                "voce_abre": d in dias_func,
            })
        dias = pd.DataFrame(linhas)
        if dias.lotacao_media.notna().any():
            of = dias.pct_cafes_abertos.fillna(dias.pct_cafes_abertos.mean()).fillna(50)
            dias["indice_oportunidade"] = (dias.lotacao_media * (1.25 - of / 200)).round(1)
            ref = dias.indice_oportunidade.max()
            dias["classificacao"] = pd.cut(dias.indice_oportunidade / ref, [-1, .6, .75, .9, 2],
                                           labels=["Fraco", "Moderado", "Bom", "Excelente"]).astype(str)
            dias = dias.sort_values("indice_oportunidade", ascending=False).reset_index(drop=True)
            dias.index = dias.index + 1

        sugestoes = self._sugestoes_horario(lot, jan, dias, dias_func)
        return {"regiao": regiao, "fonte": fonte, "dias": dias, "sugestoes": sugestoes}

    @staticmethod
    def _sugestoes_horario(lot, jan, dias, dias_func) -> list[str]:
        sug = []
        if dias.empty or dias.lotacao_media.isna().all():
            return ["Sem dados de lotação suficientes para esta região."]
        validos = dias.dropna(subset=["lotacao_media"])
        meus = validos[validos.voce_abre] if validos.voce_abre.any() else validos
        melhor, pior = meus.iloc[0], meus.iloc[-1]
        sug.append(f"Seu dia mais forte: {melhor.dia} (pico às {melhor.hora_pico}). "
                   f"Reforce equipe e estoque nesse dia.")
        if len(dias_func) == 7:
            sug.append(f"Se precisar de um dia de folga, o candidato é {pior.dia} "
                       f"(menor índice de oportunidade).")
        elif len(meus) > 1:
            sug.append(f"Seu dia mais fraco: {pior.dia} – bom para promoções ou escala reduzida.")
        fora = validos[~validos.voce_abre & validos.classificacao.isin(["Bom", "Excelente"])]
        for _, l in fora.iterrows():
            sug.append(f"Você não abre {l.dia}, mas ele é classificado como '{l.classificacao}' na região – vale reconsiderar.")

        with np.errstate(all="ignore"), warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            media_jan = np.nanmean(np.where(jan, lot, np.nan))
            perfil_hora = np.nanmean(lot, axis=0)  # média por hora na semana
        horas_abertas = jan.any(axis=0)
        fortes_fora = [HORAS_PICO[i] for i, v in enumerate(perfil_hora)
                       if not horas_abertas[i] and not np.isnan(v) and v >= media_jan]
        if fortes_fora:
            antes = [h for h in fortes_fora if h < HORAS_PICO[int(np.argmax(horas_abertas))]]
            depois = [h for h in fortes_fora if h not in antes]
            if antes:
                sug.append(f"Há movimento forte antes da sua abertura ({', '.join(formatar_hora(h) for h in antes)}): "
                           "considere abrir mais cedo.")
            if depois:
                sug.append(f"Há movimento forte depois do seu fechamento ({', '.join(formatar_hora(h) for h in depois)}): "
                           "considere estender o horário.")
        fracas = [HORAS_PICO[i] for i, v in enumerate(perfil_hora)
                  if horas_abertas[i] and not np.isnan(v) and v < 0.6 * media_jan]
        if fracas:
            sug.append(f"Horas fracas dentro do seu horário ({', '.join(formatar_hora(h) for h in fracas)}): "
                       "bom momento para escala reduzida, delivery ou promoções.")
        return sug

    # ------------------------------------------------------------------ diferenciais
    def diferenciais(self, regiao: str) -> pd.DataFrame:
        """O que é raro na região (= oportunidade de se diferenciar)."""
        g = self.base[self.base.regiao == regiao]
        abre_cedo = g.grade_aberto.map(lambda a: a is not None and a[:5, :7].any())
        fecha_tarde = g.grade_aberto.map(lambda a: a is not None and a[:, 21:].any())
        domingo = g.grade_aberto.map(lambda a: a is not None and a[6].any())
        itens = {
            "Abre antes das 7h": abre_cedo.mean(),
            "Aberto após 21h": fecha_tarde.mean(),
            "Abre aos domingos": domingo.mean(),
            "Faz entrega": g.faz_entrega.mean(),
            "Para viagem": g.para_viagem.mean(),
            "Mesas externas": g.mesas_externas.mean(),
            "Pet friendly": g.permite_cachorros.mean(),
            "Menu infantil": g.menu_infantil.mean(),
            "Tem site": g.tem_site.mean(),
        }
        out = pd.DataFrame({"atributo": list(itens), "pct_cafes": [round(100 * v, 1) for v in itens.values()]})
        out["oportunidade"] = np.where(out.pct_cafes < 25, "Alta", np.where(out.pct_cafes < 50, "Média", "Baixa"))
        return out.sort_values("pct_cafes").reset_index(drop=True)

    def faixa_preco_regiao(self, regiao: str) -> dict:
        g = self.base[(self.base.regiao == regiao) & self.base.preco_conhecido]
        if g.empty:
            return {}
        return {
            "preco_min_mediano": float(g.preco_ini.median()),
            "preco_max_mediano": float(g.preco_fim.median()),
            "n": len(g),
        }
