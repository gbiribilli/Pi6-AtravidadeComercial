"""Interface web do recomendador.  Rode com:  streamlit run app.py"""
from __future__ import annotations

from datetime import time
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import pydeck as pdk
import streamlit as st

from cafe_reco import PESOS_PADRAO, PerfilCafeteria, Recomendador, carregar_base
from cafe_reco.horarios import DIAS_LABEL

BASE = Path(__file__).parent / "data" / "cafeterias.csv"

# Paleta (rampa sequencial azul + neutros) – um único matiz para magnitude
AZUL = "#257de0"
CINZA = "#b8b8b8"
RAMPA = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]
VERMELHO = [236, 70, 71]

st.set_page_config(page_title="Onde abrir minha cafeteria?", page_icon="☕", layout="wide")


@st.cache_resource(show_spinner="Carregando base de cafeterias…")
def _base():
    return carregar_base(BASE)


@st.cache_resource(show_spinner=False)
def _recomendador(nivel: str, min_cafes: int, limiar: float):
    return Recomendador(_base(), nivel_regiao=nivel, min_cafes=min_cafes, limiar_concorrente=limiar)


def _hex_rgb(h: str) -> list[int]:
    return [int(h[i:i + 2], 16) for i in (1, 3, 5)]


def _cor_score(s: pd.Series) -> list[list[int]]:
    t = ((s - s.min()) / max(s.max() - s.min(), 1e-9)).fillna(0)
    return [_hex_rgb(RAMPA[min(int(v * (len(RAMPA) - 2)) + 1, len(RAMPA) - 1)]) for v in t]


# ------------------------------------------------------------------ barra lateral
with st.sidebar:
    st.header("☕ Sua cafeteria")
    c1, c2 = st.columns(2)
    abertura = c1.time_input("Abertura", time(7, 0), step=1800)
    fechamento = c2.time_input("Fechamento", time(19, 0), step=1800)
    dias = st.multiselect("Dias de funcionamento", DIAS_LABEL, default=DIAS_LABEL)
    opc = {"Indiferente": None, "Sim": True, "Não": False}
    entrega = opc[st.radio("Faz entrega?", list(opc), horizontal=True)]
    viagem = opc[st.radio("Para viagem?", list(opc), horizontal=True)]
    preco_min, preco_max = st.slider("Faixa de preço por pessoa (R$)", 0, 200, (20, 60), step=5)
    concorrencia = st.radio(
        "Concorrência direta", ["indiferente", "baixa", "nenhuma"],
        format_func={"indiferente": "Indiferente (só pontua)", "baixa": "Baixa (até N concorrentes)",
                     "nenhuma": "Nenhuma (sem concorrente direto)"}.get,
    )
    max_conc = st.number_input("N máx. de concorrentes", 0, 50, 2) if concorrencia == "baixa" else None
    top_n = st.slider("Quantas regiões mostrar", 3, 30, 10)

    with st.expander("Configurações avançadas"):
        nivel = st.radio("Unidade de região", ["bairro", "grade"],
                         format_func={"bairro": "Bairro", "grade": "Grade de ~1 km²"}.get)
        min_cafes = st.slider("Mínimo de cafés na região", 1, 15, 3,
                              help="Regiões com menos cafés têm dados pouco confiáveis.")
        limiar = st.slider("Similaridade para ser concorrente direto", 0.4, 0.9, 0.65, 0.05)
        st.caption("Pesos do score")
        pesos = {k: st.slider(k.replace("_", " ").capitalize(), 0.0, 1.0, v, 0.05) for k, v in PESOS_PADRAO.items()}

if not dias:
    st.warning("Selecione ao menos um dia de funcionamento.")
    st.stop()

perfil = PerfilCafeteria(
    abertura=abertura.strftime("%H:%M"), fechamento=fechamento.strftime("%H:%M"),
    dias_funcionamento=[DIAS_LABEL.index(d) for d in dias],
    faz_entrega=entrega, para_viagem=viagem, preco_minimo=preco_min, preco_maximo=preco_max,
    concorrencia=concorrencia, max_concorrentes=max_conc, pesos=pesos,
)
rec = _recomendador(nivel, min_cafes, limiar)
ranking = rec.recomendar(perfil, top_n=top_n)

# ------------------------------------------------------------------ cabeçalho
st.title("Onde abrir minha cafeteria?")
st.caption("Ranking de regiões de São Paulo com base em avaliações, rating, lotação por horário e concorrência "
           "de cafeterias com perfil parecido com o seu.")

if ranking.empty:
    st.error("Nenhuma região atende aos filtros. Tente concorrência **baixa**, reduza o mínimo de cafés "
             "ou amplie a faixa de preço.")
    st.stop()

k1, k2, k3, k4 = st.columns(4)
k1.metric("Cafeterias na base", f"{len(rec.base):,}".replace(",", "."))
k2.metric("Regiões analisadas", rec.base.regiao.nunique())
k3.metric("Melhor região", ranking.regiao.iloc[0])
k4.metric("Score", f"{ranking.score.iloc[0]:.1f} / 100")

# ------------------------------------------------------------------ ranking + mapa
st.subheader("Ranking de regiões")
tabela = ranking[["regiao", "score", "n_cafes", "n_concorrentes", "total_avaliacoes",
                  "rating_regiao", "lotacao_regiao", "motivos"]].rename(columns={
    "regiao": "Região", "score": "Score", "n_cafes": "Cafés", "n_concorrentes": "Concorrentes diretos",
    "total_avaliacoes": "Avaliações", "rating_regiao": "Rating", "lotacao_regiao": "Lotação no seu horário",
    "motivos": "Por quê?"})
st.dataframe(
    tabela, height=410, width="stretch", hide_index=False,
    column_config={
        "Score": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%.1f"),
        "Rating": st.column_config.NumberColumn(format="%.2f ⭐"),
        "Lotação no seu horário": st.column_config.NumberColumn(format="%.0f%%"),
        "Avaliações": st.column_config.NumberColumn(format="%d"),
        "Por quê?": st.column_config.TextColumn(width="large"),
    },
)
st.download_button("⬇️ Baixar ranking (CSV)", ranking.to_csv(sep=";").encode("utf-8-sig"),
                   "recomendacoes_cafeteria.csv", "text/csv")

st.divider()
regiao_sel = st.selectbox("🔎 Detalhar região", ranking.regiao.tolist(),
                          format_func=lambda r: f"{ranking.index[ranking.regiao == r][0]}. {r}")
linha = ranking[ranking.regiao == regiao_sel].iloc[0]
cafes = rec.cafes_da_regiao(regiao_sel, perfil)

st.header(f"📍 {regiao_sel}")
st.write(linha.motivos)

d1, d2, d3, d4, d5 = st.columns(5)
d1.metric("Score", f"{linha.score:.1f}")
d2.metric("Cafés na região", int(linha.n_cafes))
d3.metric("Concorrentes diretos", int(linha.n_concorrentes))
d4.metric("Rating médio", f"{linha.rating_regiao:.2f}")
faixa = rec.faixa_preco_regiao(regiao_sel)
d5.metric("Faixa de preço típica", f"R$ {faixa['preco_min_mediano']:.0f}–{faixa['preco_max_mediano']:.0f}" if faixa else "—")

col_mapa, col_comp = st.columns([1.2, 1])
with col_mapa:
    mapa = ranking.assign(cor=_cor_score(ranking.score), raio=80 + ranking.score * 6,
                          rotulo=ranking.index.astype(str) + ". " + ranking.regiao)
    conc = cafes[cafes.concorrente_direto].assign(tipo="Concorrente direto")
    outros = cafes[~cafes.concorrente_direto].assign(tipo="Outro café")
    camadas = [
        pdk.Layer("ScatterplotLayer", mapa, get_position="[longitude, latitude]", get_fill_color="cor",
                  get_radius="raio", opacity=0.75, stroked=True, get_line_color=[255, 255, 255],
                  line_width_min_pixels=2, pickable=True),
        pdk.Layer("ScatterplotLayer", outros, get_position="[longitude, latitude]",
                  get_fill_color=_hex_rgb("#666666"), get_radius=35, pickable=True),
        pdk.Layer("ScatterplotLayer", conc, get_position="[longitude, latitude]", get_fill_color=VERMELHO,
                  get_radius=45, pickable=True),
    ]
    st.pydeck_chart(pdk.Deck(
        layers=camadas,
        initial_view_state=pdk.ViewState(latitude=linha.latitude, longitude=linha.longitude, zoom=12),
        tooltip={"html": "<b>{rotulo}{nome}</b><br/>{tipo}", "style": {"fontSize": "12px"}},
        map_style=None,
    ), height=380)
    st.caption("Círculos azuis = regiões do ranking (mais escuro = maior score). "
               "Na região detalhada: 🔴 concorrentes diretos, ⚫ demais cafés.")

comp = pd.DataFrame({
    "Componente": ["Demanda", "Qualidade", "Afinidade de preço", "Movimento no horário", "Oportunidade"],
    "Valor": [linha.c_demanda, linha.c_qualidade, linha.c_afinidade_preco, linha.c_movimento, linha.c_oportunidade],
})
fig_c = go.Figure(go.Bar(x=comp.Valor * 100, y=comp.Componente, orientation="h", marker_color=AZUL,
                         hovertemplate="%{y}: %{x:.0f}º percentil<extra></extra>"))
fig_c.update_layout(height=380, margin=dict(l=0, r=10, t=30, b=0), title="Composição do score (percentil entre regiões)",
                    xaxis=dict(range=[0, 100], showgrid=True, gridcolor="rgba(128,128,128,.15)"),
                    yaxis=dict(autorange="reversed"), bargap=0.45)
with col_comp:
    st.plotly_chart(fig_c, width="stretch")

st.subheader("🗓️ Melhores dias e horários para abrir")
md = rec.melhores_dias(regiao_sel, perfil)
st.caption(f"Baseado nos horários de pico (Google 'popular times') de {md['fonte']}, "
           f"no seu horário ({perfil.abertura}–{perfil.fechamento}).")
dias_df = md["dias"]
cA, cB = st.columns([1, 1.3])
with cA:
    if "classificacao" in dias_df:
        ordem = dias_df.set_index("dia").reindex(DIAS_LABEL).reset_index()
        cores = [AZUL if v else CINZA for v in ordem.voce_abre.fillna(False)]
        fig_d = go.Figure(go.Bar(
            x=ordem.dia, y=ordem.indice_oportunidade, marker_color=cores,
            customdata=np.stack([ordem.classificacao, ordem.lotacao_media, ordem.hora_pico,
                                 ordem.pct_cafes_abertos], axis=1),
            hovertemplate="<b>%{x}</b> – %{customdata[0]}<br>Índice: %{y:.1f}<br>Lotação média: %{customdata[1]:.0f}%"
                          "<br>Pico: %{customdata[2]}<br>Cafés abertos: %{customdata[3]:.0f}%<extra></extra>"))
        fig_d.update_layout(height=300, margin=dict(l=0, r=0, t=30, b=0), title="Índice de oportunidade por dia",
                            yaxis=dict(gridcolor="rgba(128,128,128,.15)"), bargap=0.45)
        st.plotly_chart(fig_d, width="stretch")
        st.caption("Azul = dias em que você abre · cinza = dias fechados. "
                   "Índice = lotação média no seu horário, descontada a fatia de cafés concorrentes abertos.")
        st.dataframe(dias_df[["dia", "classificacao", "lotacao_media", "hora_pico", "melhores_horas",
                              "pct_cafes_abertos", "voce_abre"]].rename(columns={
            "dia": "Dia", "classificacao": "Classificação", "lotacao_media": "Lotação média (%)",
            "hora_pico": "Pico", "melhores_horas": "Melhores horas", "pct_cafes_abertos": "Cafés abertos (%)",
            "voce_abre": "Você abre?"}), width="stretch")
with cB:
    lot, _, _ = rec.mapa_calor(regiao_sel)
    jan = perfil.janela()[:, 6:24]
    fig_h = go.Figure(go.Heatmap(
        z=lot.values, x=lot.columns, y=lot.index, colorscale=[[i / (len(RAMPA) - 1), c] for i, c in enumerate(RAMPA)],
        zmin=0, zmax=100, colorbar=dict(title="Lotação %", thickness=10),
        hovertemplate="%{y} %{x}: %{z:.0f}%<extra></extra>", xgap=2, ygap=2))
    # contorno do seu horário de funcionamento
    for d in range(7):
        horas = np.where(jan[d])[0]
        if len(horas):
            fig_h.add_shape(type="rect", x0=horas.min() - 0.5, x1=horas.max() + 0.5, y0=d - 0.5, y1=d + 0.5,
                            line=dict(color="#191919", width=1.5))
    fig_h.update_layout(height=340, margin=dict(l=0, r=0, t=30, b=0), title="Lotação média da região (dia × hora)",
                        yaxis=dict(autorange="reversed"))
    st.plotly_chart(fig_h, width="stretch")
    st.caption("Retângulos = seu horário de funcionamento.")

st.markdown("**Sugestões**")
for s in md["sugestoes"]:
    st.markdown(f"- {s}")

cC, cD = st.columns([1, 1.6])
with cC:
    st.subheader("✨ Diferenciais possíveis")
    dif = rec.diferenciais(regiao_sel)
    st.dataframe(dif.rename(columns={"atributo": "Atributo", "pct_cafes": "% dos cafés que oferecem",
                                     "oportunidade": "Oportunidade de diferenciação"}),
                 width="stretch", hide_index=True)
with cD:
    st.subheader("☕ Cafés da região")
    st.dataframe(
        cafes.drop(columns=["latitude", "longitude"]).pipe(
            lambda d: d[[c for c in d.columns if c != "endereco"] + ["endereco"]]).rename(columns={
            "nome": "Nome", "endereco": "Endereço", "rating": "Rating", "total_avaliacoes": "Avaliações",
            "preco_ini": "Preço de", "preco_fim": "Preço até", "faz_entrega": "Entrega", "para_viagem": "Viagem",
            "similaridade": "Similaridade", "concorrente_direto": "Concorrente direto"}),
        width="stretch", hide_index=True,
        column_config={"Similaridade": st.column_config.ProgressColumn(min_value=0, max_value=1, format="%.2f")},
    )

with st.expander("Como o score é calculado?"):
    st.markdown("""
1. **Similaridade** – cada café existente é comparado ao seu perfil: preço (50%), horário (30%) e serviços
   que você oferece (20%). Similaridade ≥ limiar ⇒ **concorrente direto**.
2. **Componentes da região** (percentil entre regiões elegíveis):
   - *Demanda*: soma das avaliações (com teto no percentil 99 para shoppings/mercadões não dominarem).
   - *Qualidade*: rating bayesiano médio – indica público que valoriza café.
   - *Afinidade de preço*: fatia dos cafés da região na sua faixa de preço.
   - *Movimento*: lotação média ("popular times") no seu horário.
   - *Oportunidade*: demanda por concorrente direto (70%) + lacuna de qualidade dos concorrentes (30%).
3. **Score** = média ponderada × fator de confiança (regiões com < 10 cafés são levemente penalizadas).
   Regiões com poucos dados também têm métricas "puxadas" para a média da cidade (*shrinkage* bayesiano).
""")
