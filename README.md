# ☕ Onde abrir minha cafeteria?

Sistema de recomendação que indica **em quais bairros de São Paulo vale abrir uma cafeteria** e **em quais dias e horários** ela tem mais movimento, a partir do perfil do negócio (horário, preço, entrega, para viagem e tolerância à concorrência).

A base tem **4.198 cafeterias** coletadas na API do Google Places. Depois da limpeza, **4.120 cafeterias em 495 bairros** são usadas no ranking.

> Projeto Integrador · 6º semestre · Senac

---

## Sumário

- [Visão geral](#visão-geral)
- [Estrutura das pastas](#estrutura-das-pastas)
- [Parte 1: coleta dos dados](#parte-1-coleta-dos-dados)
- [Parte 2: sistema de recomendação](#parte-2-sistema-de-recomendação)
- [Como o score funciona](#como-o-score-funciona)
- [Testes](#testes)
- [Publicação no Streamlit Community Cloud](#publicação-no-streamlit-community-cloud)
- [Limitações e próximos passos](#limitações-e-próximos-passos)

---

## Visão geral

```
Google Places API ──► main.py ──► PostgreSQL ──► pgAdmin ──► data/cafeterias.csv ──► app.py (Streamlit)
   (busca por bairro)  (coleta)   (procedure       (exporta      (base usada pelo        (ranking, mapa,
                                   inserir_local)   em .csv)       recomendador)           dias e horários)
```

| Etapa | O que faz |
|---|---|
| **Coleta** | `main.py` busca "Cafeterias em <bairro>, São Paulo" na API, pula quem já está no banco e grava os novos pela procedure `inserir_local`. |
| **Armazenamento** | O PostgreSQL guarda a tabela `cafeterias`. Ele foi usado também para praticar SQL. |
| **Exportação** | A tabela é exportada pelo pgAdmin para `data/cafeterias.csv`. |
| **Recomendação** | O pacote `cafe_reco` limpa a base, compara os cafés com o perfil do usuário e ranqueia os bairros. |
| **Interface** | `app.py` (Streamlit) mostra os filtros, o ranking, o mapa, os gráficos e as sugestões. `cli.py` faz o mesmo pelo terminal. |

**Não há modelo de Machine Learning treinado.** O sistema é uma recomendação baseada em regras: uma soma ponderada de critérios, com técnicas estatísticas (média bayesiana, winsorização, percentis e encolhimento). Não há como treinar um modelo porque a base não diz quais cafeterias deram certo.

---

## Estrutura das pastas

```
Pi6-AtravidadeComercial/
│
├── main.py                  # Coleta: busca na Google Places API e grava no PostgreSQL
├── conexao.py               # Conexão com o banco, leitura dos IDs existentes e chamada da procedure
├── .env                     # Chave da API e senha do banco (NÃO versionar)
│
├── app.py                   # Interface web em Streamlit
├── cli.py                   # Mesma recomendação pela linha de comando
├── requirements.txt         # Dependências do recomendador (usadas também no deploy)
│
├── cafe_reco/               # Pacote do sistema de recomendação
│   ├── __init__.py          # Expõe Recomendador e PerfilCafeteria
│   ├── horarios.py          # Converte horários e lotação em texto para grades 7 × 24
│   ├── dados.py             # Carrega e limpa o .csv, cria regiões e colunas derivadas
│   └── recomendador.py      # Similaridade, critérios, score, melhores dias e diferenciais
│
├── data/
│   └── cafeterias.csv       # Base exportada do PostgreSQL (separador ;)
│
├── tests/
│   └── test_recomendador.py # Testes automatizados (pytest)
│
├── Onde Abrir Minha Cafeteria.pptx   # Apresentação do projeto
│
├── Chrome_perfil/           # Perfil do Chrome usado na coleta de lotação (NÃO versionar)
└── .gitignore
```

### O que não vai para o GitHub

Coloque no `.gitignore`:

```gitignore
.env
Chrome_perfil/
__pycache__/
.pytest_cache/
*.zip
```

- **`.env`** guarda a chave da API do Google e a senha do banco.
- **`Chrome_perfil/`** pode conter cookies e a sessão logada da conta Google usada na coleta. O recomendador não usa essa pasta.
- **`data/cafeterias.csv`** vem do Google Maps, cujos termos limitam a redistribuição. Por isso, prefira um repositório **privado**. O app publicado continua acessível pela URL.

---

## Parte 1: coleta dos dados

### Requisitos

- Python 3.10 ou mais novo
- PostgreSQL rodando em `localhost:5432`, com um banco chamado `Cafeterias`
- Uma chave da **Google Places API (New)**

```bash
pip install requests psycopg2-binary python-dotenv
```

> O `main.py` importa `populartimes`, mas ainda não usa essa biblioteca: o campo `horarios_pico` fica vazio por enquanto. Instale-a ou remova a linha `import populartimes`.

### Arquivo `.env`

Na raiz do projeto:

```env
API=sua_chave_da_google_places_api
senha=sua_senha_do_postgres
```

### Banco de dados

A coleta grava na tabela **`cafeterias`** pela procedure **`inserir_local`**, que recebe **21 parâmetros** nesta ordem:

| # | Parâmetro | Origem na API |
|---|---|---|
| 1 | `place_id` | `id` |
| 2 | `nome` | `displayName.text` |
| 3 | `endereco` | `formattedAddress` |
| 4 | `bairro` | `addressComponents` (tipo `sublocality`) |
| 5–6 | `latitude`, `longitude` | `location` |
| 7 | `price_level` | `priceLevel` (convertido para 0–4) |
| 8–9 | `preco_minimo`, `preco_maximo` | `priceRange` (em R$) |
| 10 | `rating` | `rating` |
| 11 | `total_avaliacoes` | `userRatingCount` |
| 12 | `tem_site` | existe `websiteUri` |
| 13 | `faz_entrega` | `delivery` |
| 14 | `para_viagem` | `takeout` |
| 15 | `horarios_funcionamento` | `currentOpeningHours.weekdayDescriptions` (JSON) |
| 16 | `horarios_pico` | vazio por enquanto |
| 17 | `opcoes_acessibilidade` | `accessibilityOptions` (JSON) |
| 18 | `opcoes_pagamento` | `paymentOptions` (JSON) |
| 19 | `mesas_externas` | `outdoorSeating` |
| 20 | `menu_infantil` | `menuForChildren` |
| 21 | `permite_cachorros` | `allowsDogs` |

A procedure também grava `faixa_preco_consultada = TRUE`.

> **A ordem importa.** O número de `%s` no `CALL inserir_local(...)` do `conexao.py` precisa ser igual ao tamanho da tupla `valores_para_banco` do `main.py` e ao número de parâmetros da procedure. Se não for, o `conexao.py` mostra um erro explicando a diferença. Se a contagem bater mas a ordem estiver trocada, os dados vão para as colunas erradas.

### Como rodar a coleta

```bash
# Usa a lista locais_alvo definida no main.py
python main.py

# Ou informa os bairros direto no terminal
python main.py "Vila Mariana" "Pinheiros" "Tatuapé"
```

Para cada bairro, o script:

1. busca até **3 páginas** de 20 resultados (`MAX_PAGINAS`);
2. **pula** os lugares cujo `place_id` já está no banco (checagem em memória com um `set`);
3. grava os novos e faz `commit` ao fim de cada página;
4. espera 1,5 s entre páginas e 1 s entre bairros.

No final, mostra quantos lugares foram inseridos e pulados e quantas requisições foram feitas.

### Exportando para o recomendador

No pgAdmin, clique com o botão direito na tabela `cafeterias` e escolha **Import/Export Data… → Export**:

- **Formato:** csv
- **Header:** ativado
- **Delimitador:** `;`

Salve o arquivo como `data/cafeterias.csv`.

---

## Parte 2: sistema de recomendação

### Instalação

```bash
pip install -r requirements.txt
```

### Interface web

```bash
streamlit run app.py
```

Na primeira execução, o Streamlit pede um e-mail no terminal: é só apertar **Enter**. O app abre em `http://localhost:8501`.

**Barra lateral (filtros):**
- horário de abertura e fechamento, e dias de funcionamento;
- faz entrega e para viagem;
- preço mínimo e máximo;
- concorrência aceita: *indiferente*, *baixa* ou *nenhuma*;
- configurações avançadas: região por bairro ou grade de ~1 km², mínimo de cafés por região, limiar de concorrente e pesos do score.

**Área principal:**
- ranking de bairros com a nota e o "por quê" de cada um, com exportação em `.csv`;
- mapa com os bairros ranqueados e os concorrentes diretos;
- composição da nota do bairro escolhido;
- melhores dias e mapa de calor de lotação por dia e hora;
- sugestões de horário e dia de folga;
- diferenciais raros na região e lista dos cafés.

### Linha de comando

```bash
python cli.py --help

# 7h–19h, seg a sáb, com entrega e para viagem, ticket de R$ 20 a 60
python cli.py --abertura 07:00 --fechamento 19:00 --dias seg,ter,qua,qui,sex,sab \
              --entrega sim --para-viagem sim --preco-min 20 --preco-max 60

# Só regiões sem nenhum concorrente direto
python cli.py --preco-min 40 --preco-max 100 --concorrencia nenhuma

# Regiões em grade de ~1 km², exportando o ranking
python cli.py --nivel grade --top 15 --saida ranking.csv
```

### Como biblioteca

```python
from cafe_reco import PerfilCafeteria, Recomendador

rec = Recomendador("data/cafeterias.csv")
perfil = PerfilCafeteria(
    abertura="07:00", fechamento="19:00", dias_funcionamento=[0, 1, 2, 3, 4, 5],
    faz_entrega=True, para_viagem=True, preco_minimo=20, preco_maximo=60,
    concorrencia="baixa", max_concorrentes=2,
)
ranking = rec.recomendar(perfil, top_n=10)
dias = rec.melhores_dias(ranking.regiao.iloc[0], perfil)
```

### O que cada módulo faz

| Arquivo | Responsabilidade |
|---|---|
| `cafe_reco/horarios.py` | Lê os textos de horário ("7:00 AM – 7:00 PM", "Closed", "Open 24 hours", madrugada, dois turnos) e a lotação, e devolve **grades de 7 dias × 24 horas**. |
| `cafe_reco/dados.py` | Lê o `.csv` e remove duplicados e lugares a mais de **35 km da Praça da Sé** (fórmula de Haversine). Também estima o preço pelo `price_level`, aplica a winsorização e a média bayesiana e cria as regiões. |
| `cafe_reco/recomendador.py` | Calcula a similaridade com o perfil, os cinco critérios, o score final, o filtro de concorrência, os melhores dias, as sugestões e os diferenciais. |
| `app.py` | Interface Streamlit, com gráficos em Plotly e mapa em pydeck. |
| `cli.py` | Interface de terminal com `argparse`. |

---

## Como o score funciona

**1. Quem é concorrente.** Cada café existente recebe uma similaridade de 0 a 1 com o seu perfil:

```
similaridade = 0,5 × preço + 0,3 × horário + 0,2 × serviços
```

Com similaridade **≥ 0,65**, o café é **concorrente direto**.

**2. Cinco critérios por bairro**, cada um convertido em percentil (de 0 a 1) entre os bairros:

| Critério | Peso | Pergunta |
|---|---|---|
| Demanda | 30% | Tem gente consumindo café aqui? (soma das avaliações) |
| Oportunidade | 25% | Tem público sobrando para mais um café? (demanda ÷ (1 + concorrentes)) |
| Qualidade | 15% | O público valoriza um bom café? (nota bayesiana) |
| Afinidade de preço | 15% | Existe cliente para o meu ticket? |
| Movimento | 15% | O bairro está cheio quando eu estou aberto? |

**3. Nota final (0 a 100):**

```
score = 100 × Σ(peso × percentil) / Σ(pesos) × (0,8 + 0,2 × min(1, nº de cafés / 10))
```

Bairros com menos de 10 cafés perdem até 20% da nota, e os com menos de 3 nem entram.

**4. Filtro de concorrência:**
- **indiferente:** a concorrência só entra no critério de oportunidade;
- **baixa:** descarta bairros com mais de N concorrentes diretos e dá mais peso à oportunidade;
- **nenhuma:** mostra só bairros sem concorrentes diretos.

**Tratamento estatístico:**

| Técnica | Para quê |
|---|---|
| Média bayesiana (m = 30) | Um café com 3 avaliações nota 5,0 não vale mais que um com 2.000 avaliações nota 4,7. |
| Winsorização no p99 | Limita os lugares gigantes (como o Mercadão, com 203 mil avaliações) sem apagá-los. |
| Percentil | Coloca critérios com escalas diferentes na mesma escala de 0 a 1. |
| Encolhimento | Puxa bairros com poucos cafés para a média da cidade. |
| Peso log(1 + avaliações) | Cafés grandes pesam mais nas médias, mas sem dominar. |

**Melhores dias:** a média da lotação dos cafés do bairro, ponderada e contando só as horas em que cada um está aberto, é descontada pela fração de cafés abertos no mesmo horário. Cada dia é classificado em relação ao melhor dia do próprio bairro: *Excelente*, *Bom*, *Moderado* ou *Fraco*.

---

## Testes

```bash
pytest -q
```

São 10 testes, que cobrem a leitura de horários e de lotação, a janela do usuário, a limpeza da base, a ordem do ranking, os modos de concorrência (*nenhuma* e *baixa*), o efeito da entrega nos concorrentes, os melhores dias e as regiões em grade.

---

## Publicação no Streamlit Community Cloud

1. Envie o projeto para o GitHub, sem `.env` nem `Chrome_perfil/`.
2. Em [share.streamlit.io](https://share.streamlit.io), clique em **Create app** e escolha o repositório e o branch `main`.
3. Em **Main file path**, use `app.py`. Em **Advanced settings → Python**, escolha 3.12.
4. Se o repositório for privado, autorize o acesso do Streamlit aos repositórios privados e, em **Share/Settings → Sharing**, deixe o app como público para que qualquer pessoa abra pela URL.

O deploy só precisa do `requirements.txt`, do `app.py`, da pasta `cafe_reco/` e do `data/cafeterias.csv`. A coleta (`main.py`) roda apenas localmente.

---

## Limitações e próximos passos

**Limitações:**
- A base só tem cafeterias. A demanda é inferida de quem já existe, então bairros sem nenhum café não aparecem.
- A lotação do Google é relativa a cada lugar (100 é o pico daquele café). Ela mostra o padrão de movimento, não o volume.
- Os pesos e limiares são escolhas do grupo e devem ser validados em campo.
- O número de avaliações é uma aproximação do fluxo de clientes, não uma contagem.

**Próximos passos:**
- Preencher `horarios_pico` na coleta.
- Ler a base direto do PostgreSQL em vez do `.csv`.
- Cruzar com dados de renda, aluguel, fluxo de pedestres e escritórios (IBGE, prefeitura).
- Atualizar a base periodicamente para acompanhar aberturas e fechamentos.
