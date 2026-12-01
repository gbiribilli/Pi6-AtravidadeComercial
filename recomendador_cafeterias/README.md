# ☕ Recomendador de locais para abrir uma cafeteria

Sistema que, a partir do **perfil da cafeteria que você quer abrir**, ranqueia as regiões de
São Paulo com base nas ~4 mil cafeterias da base (avaliações, rating, lotação por hora,
preços, horários e serviços) e diz **quais dias e horários são melhores** em cada região.

## Como rodar

```bash
pip install -r requirements.txt
streamlit run app.py          # interface web (filtros, mapa, gráficos)
python cli.py --help          # linha de comando
pytest -q                     # testes
```

Exemplos de CLI:

```bash
# 7h–19h, seg a sáb, com entrega e para viagem, ticket R$20–60
python cli.py --abertura 07:00 --fechamento 19:00 --dias seg,ter,qua,qui,sex,sab \
              --entrega sim --para-viagem sim --preco-min 20 --preco-max 60

# sem nenhum concorrente direto na região
python cli.py --preco-min 40 --preco-max 100 --concorrencia nenhuma

# regiões em grade de ~1 km² em vez de bairros, exportando CSV
python cli.py --nivel grade --top 15 --saida ranking.csv
```

Uso como biblioteca:

```python
from cafe_reco import PerfilCafeteria, Recomendador

rec = Recomendador("data/cafeterias.csv")
perfil = PerfilCafeteria(abertura="07:00", fechamento="19:00", dias_funcionamento=[0, 1, 2, 3, 4, 5],
                         faz_entrega=True, para_viagem=True, preco_minimo=20, preco_maximo=60,
                         concorrencia="baixa", max_concorrentes=2)
ranking = rec.recomendar(perfil, top_n=10)
dias = rec.melhores_dias(ranking.regiao.iloc[0], perfil)   # {'dias': DataFrame, 'sugestoes': [...]}
rec.diferenciais(ranking.regiao.iloc[0])                   # o que é raro na região
```

## Filtros (perfil da sua cafeteria)

| Filtro | Efeito |
|---|---|
| Horário de abertura/fechamento e dias | Define a janela usada para medir o movimento e para achar concorrentes abertos no mesmo horário |
| Faz entrega / Para viagem | Se você oferece, quem também oferece conta como mais parecido (concorrente no mesmo canal) |
| Preço mínimo / máximo | Define concorrentes (faixa sobreposta) e a *afinidade de preço* da região |
| Concorrência | `indiferente` (só pontua), `baixa` (até N concorrentes diretos, mais peso para oportunidade), `nenhuma` (só regiões sem concorrente direto) |

## Como o score funciona

1. **Similaridade** de cada café existente com o seu perfil: preço (50%) + horário (30%) + serviços (20%).
   Similaridade ≥ 0,65 ⇒ **concorrente direto**.
2. **Cinco componentes por região**, convertidos em percentil entre as regiões elegíveis:

| Componente | Peso | Mede |
|---|---|---|
| Demanda | 30% | soma das avaliações (proxy de fluxo de clientes) |
| Qualidade | 15% | rating médio bayesiano: o público valoriza café? |
| Afinidade de preço | 15% | fatia dos cafés da região na sua faixa de preço |
| Movimento | 15% | lotação média ("popular times") **no seu horário** |
| Oportunidade | 25% | demanda por concorrente direto + lacuna de qualidade dos concorrentes |

3. **Score (0–100)** = média ponderada × fator de confiança (regiões com menos de 10 cafés perdem até 20%).
   Os pesos são configuráveis (`PerfilCafeteria.pesos` ou "Configurações avançadas" no app).

### Melhores dias e horários
Para a região escolhida, o sistema faz a média ponderada dos "popular times" das cafeterias locais
(contando só as horas em que cada uma está aberta) e calcula, por dia:
lotação média no seu horário, hora de pico, as 3 melhores horas, % de cafés abertos e um
**índice de oportunidade** (movimento alto com poucos cafés abertos = melhor). Daí saem as sugestões:
dia mais forte, dia de folga, dias em que você não abre mas deveria, horas fortes fora do seu
horário (abrir mais cedo / fechar mais tarde) e horas fracas (escala reduzida / promoções).
Se o bairro tem menos de 3 cafés com dados de lotação, usa os cafés num raio de 1,5 km.

## Extras incluídos
- **Diferenciais**: o que é raro na região (abrir antes das 7h, aberto após 21h, domingo, pet friendly,
  mesas externas, menu infantil, entrega…).
- **Faixa de preço típica** da região.
- **Explicação textual** de cada recomendação (pontos fortes / atenção / base pequena).
- **Mapa** com regiões ranqueadas e concorrentes diretos destacados; exportação do ranking em CSV.
- **Regiões por bairro ou por grade de ~1 km²** (bairros têm tamanhos muito diferentes).

## Tratamento dos dados
- Remove registros fora da Grande SP (raio de 35 km da Sé). A base tinha cafés na BA, em MG e no interior.
- Avaliações limitadas no percentil 99, para que shoppings e o Mercadão (até 200 mil avaliações) não dominem.
- Rating bayesiano: café com 3 avaliações nota 5,0 não vale mais que um com 2.000 avaliações nota 4,7.
- Faixa de preço inferida pelo `price_level` quando `preco_minimo`/`preco_maximo` estão vazios.
- Métricas de regiões pequenas "puxadas" para a média da cidade (*shrinkage*).
- Parser próprio para os campos de horário e lotação, que vieram com aspas irregulares no CSV.

## Limitações
- A base só tem cafeterias. Demanda é inferida de quem já existe, então regiões sem nenhum café não aparecem.
  Dados de fluxo de pedestres, renda, aluguel ou escritórios melhorariam muito o modelo.
- "Popular times" é relativo a cada estabelecimento (100 = pico daquele local). A média regional mostra
  o *padrão* de movimento, não o volume absoluto; o volume vem do componente de demanda.
- Pesos e limiares são heurísticos. Valide em campo antes de decidir.
