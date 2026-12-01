import requests
import json
import os
import time
import psycopg2
import populartimes
from dotenv import load_dotenv
from conexao import conectar_banco, obter_ids_existentes, inserir_no_banco
import sys
load_dotenv()


def extrair_dados_local(local):
    """
    Extrai e formata os dados de um local retornado pela API do Google Places
    para o formato esperado pela Procedure inserir_local do PostgreSQL.
    """
    p_place_id = local.get('id')
    p_nome = local.get('displayName', {}).get('text')
    p_endereco = local.get('formattedAddress')

    p_bairro = None
    for componente in local.get('addressComponents', []):
        if 'sublocality' in componente.get('types', []) or 'sublocality_level_1' in componente.get('types', []):
            p_bairro = componente.get('longText')
            break

    p_latitude = local.get('location', {}).get('latitude')
    p_longitude = local.get('location', {}).get('longitude')

    # Métricas e Características
    p_rating = local.get('rating')
    p_total_avaliacoes = local.get('userRatingCount')
    p_tem_site = bool(local.get('websiteUri'))
    p_price_level_raw = local.get('priceLevel')
    mapa_precos = {
        "PRICE_LEVEL_FREE": 0,
        "PRICE_LEVEL_INEXPENSIVE": 1,
        "PRICE_LEVEL_MODERATE": 2,
        "PRICE_LEVEL_EXPENSIVE": 3,
        "PRICE_LEVEL_VERY_EXPENSIVE": 4
    }
    p_price_level = mapa_precos.get(p_price_level_raw)

    # Faixa de Preço (priceRange) estimada em Reais (R$)
    price_range = local.get('priceRange', {})
    start_price = price_range.get('startPrice', {})
    end_price = price_range.get('endPrice', {})

    p_preco_minimo = None
    p_preco_maximo = None

    if 'units' in start_price:
        p_preco_minimo = float(start_price['units']) + float(start_price.get('nanos', 0)) / 1e9

    if 'units' in end_price:
        p_preco_maximo = float(end_price['units']) + float(end_price.get('nanos', 0)) / 1e9

    p_faz_entrega = local.get('delivery', False)
    p_para_viagem = local.get('takeout', False)
    p_mesas_externas = local.get('outdoorSeating', False)
    p_menu_infantil = local.get('menuForChildren', False)
    p_permite_cachorros = local.get('allowsDogs', False)

    # Variáveis que não vieram da API do Google, mas a procedure pede:
    p_url_cardapio = None 
    p_horarios_pico = None  # pode ser preenchido com a biblioteca populartimes futuramente
    
    # Convertendo a lista de horários para String JSON
    horarios_brutos = local.get('currentOpeningHours', {}).get('weekdayDescriptions', [])
    p_horarios_funcionamento = json.dumps(horarios_brutos) if horarios_brutos else None

    # Agrupando as opções de pagamento em um JSON
    pagamento = local.get('paymentOptions', {})
    p_opcoes_pagamento = json.dumps({
        "credito": pagamento.get('acceptsCreditCards', False),
        "debito": pagamento.get('acceptsDebitCards', False),
        "nfc": pagamento.get('acceptsNfc', False),
        "dinheiro_apenas": pagamento.get('acceptsCashOnly', False)
    })

    # Agrupando as opções de acessibilidade em um JSON
    acessibilidade = local.get('accessibilityOptions', {})
    p_opcoes_acessibilidade = json.dumps({
        "entrada": acessibilidade.get('wheelchairAccessibleEntrance', False),
        "banheiro": acessibilidade.get('wheelchairAccessibleRestroom', False),
        "assentos": acessibilidade.get('wheelchairAccessibleSeating', False),
        "estacionamento": acessibilidade.get('wheelchairAccessibleParking', False)
    })

    # Organizando a tupla na ordem EXATA da procedure (22 parâmetros)
    valores_para_banco = (
        p_place_id, p_nome, p_endereco, p_bairro, p_latitude, p_longitude, 
        p_price_level, p_preco_minimo, p_preco_maximo, p_rating, p_total_avaliacoes, p_tem_site, 
        p_faz_entrega, p_para_viagem, p_url_cardapio, p_horarios_funcionamento, 
        p_horarios_pico, p_opcoes_acessibilidade, p_opcoes_pagamento, 
        p_mesas_externas, p_menu_infantil, p_permite_cachorros
    )

    return valores_para_banco, p_nome


# EXTRAÇÃO DE DADOS
url = "https://places.googleapis.com/v1/places:searchText"
api_key = os.getenv("API")

campos = [
    "places.id", "places.formattedAddress", "places.addressComponents",
    "places.location", "places.priceLevel", "places.priceRange",
    "places.rating", "places.userRatingCount", "places.websiteUri",
    "places.displayName", "places.name", "places.currentOpeningHours",
    "places.delivery", "places.takeout", "places.accessibilityOptions",
    "places.paymentOptions", "places.outdoorSeating",
    "places.menuForChildren", "places.allowsDogs",
    "nextPageToken"
]

headers = {
    "Content-Type": "application/json",
    "X-Goog-Api-Key": api_key,
    "X-Goog-FieldMask": ",".join(campos)
}



#Ultima adição: "Jardim das Rosas" -
locais_alvo = [
    "Vila Medeiros",
    "Vila Prudente",
    "Vila Zelina",
    "Ferreira",
    "Vila Sônia",
    "Vila olímpia"
]

# Se você passar algum local pelo terminal (ex: python main.py "Liberdade"),
# ele usará o argumento informado. Caso contrário, roda toda a lista acima!
if len(sys.argv) > 1:
    locais_alvo = sys.argv[1:]

# Limite máximo de páginas por bairro (até 3 páginas = até 60 locais por bairro)
MAX_PAGINAS = 3

conn = None
cur = None

try:
    # Abre uma única conexão com o banco de dados para todo o processo
    conn = conectar_banco()
    cur = conn.cursor()

    # Obtém todos os IDs já presentes no banco para checagem rápida em memória O(1)
    ids_existentes = obter_ids_existentes(cur)
    print(f"Total de cafeterias já cadastradas no banco: {len(ids_existentes)}")
    print(f"Total de locais/bairros a serem consultados: {len(locais_alvo)}\n")

    total_geral_inseridos = 0
    total_geral_pulados = 0
    total_geral_requisicoes = 0

    for index_local, bairro_alvo in enumerate(locais_alvo, start=1):
        print(f"\n{'='*55}")
        print(f"[{index_local}/{len(locais_alvo)}] Iniciando busca em: {bairro_alvo}")
        print(f"{'='*55}")

        total_inseridos_bairro = 0
        total_pulados_bairro = 0
        pagina_atual = 1
        page_token = None

        while pagina_atual <= MAX_PAGINAS:
            total_geral_requisicoes += 1
            print(f"\n-> [{bairro_alvo}] Consultando página {pagina_atual} da Google Places API...")

            payload = {
                "textQuery": f"Cafeterias em {bairro_alvo}, São Paulo",
                "pageSize": 20
            }

            if page_token:
                payload["pageToken"] = page_token

            response = requests.post(url, json=payload, headers=headers)
            dados = response.json()

            if 'places' in dados:
                locais = dados['places']
                print(f"Página {pagina_atual}: {len(locais)} locais retornados pela API.")

                inseridos_pagina = 0
                pulados_pagina = 0

                for local in locais:
                    place_id = local.get('id')
                    nome_local = local.get('displayName', {}).get('text', 'Sem nome')

                    # Verifica se o ID já existe no banco antes de fazer a extração
                    if place_id in ids_existentes:
                        print(f"[PULADO] '{nome_local}' (ID: {place_id}) já cadastrado.")
                        pulados_pagina += 1
                        continue

                    # Extração dos dados apenas para novos locais
                    valores_para_banco, p_nome = extrair_dados_local(local)

                    # Insere no banco utilizando a mesma conexão aberta
                    inserir_no_banco(cur, valores_para_banco, p_nome)

                    # Registra no conjunto em memória para evitar duplicados futuros
                    ids_existentes.add(place_id)
                    inseridos_pagina += 1

                # Confirma as alterações desta página no banco mantendo a conexão aberta
                conn.commit()
                print(f"Fim da página {pagina_atual} -> Novos inseridos: {inseridos_pagina} | Pulados: {pulados_pagina}")

                total_inseridos_bairro += inseridos_pagina
                total_pulados_bairro += pulados_pagina

                # Verifica se a API indicou que há uma próxima página
                page_token = dados.get("nextPageToken")
                if not page_token:
                    print("Não há mais páginas disponíveis para este bairro.")
                    break

                pagina_atual += 1
                if pagina_atual <= MAX_PAGINAS:
                    print("Aguardando 1.5s antes da próxima página...")
                    time.sleep(1.5)

            else:
                print(f"Nenhum local encontrado ou erro na API do Google para '{bairro_alvo}':")
                print(dados)
                break

        print(f"\nResumo de '{bairro_alvo}': {total_inseridos_bairro} inseridos | {total_pulados_bairro} pulados.")
        total_geral_inseridos += total_inseridos_bairro
        total_geral_pulados += total_pulados_bairro

        # Intervalo seguro entre bairros
        if index_local < len(locais_alvo):
            time.sleep(1.0)

    print("\n" + "="*55)
    print("Processamento de todos os bairros concluído com sucesso!")
    print(f"Total de locais/bairros consultados: {len(locais_alvo)}")
    print(f"Total de requisições feitas à API: {total_geral_requisicoes}")
    print(f"Total geral de novas cafeterias inseridas: {total_geral_inseridos}")
    print(f"Total geral de cafeterias puladas (já existentes): {total_geral_pulados}")
    print("="*55)

except psycopg2.Error as e:
    print(f"Erro ao interagir com o banco de dados: {e}")
    if conn:
        conn.rollback()

finally:
    # Garante o fechamento seguro do cursor e da conexão
    if cur:
        cur.close()
    if conn:
        conn.close()
        print("Conexão com o banco de dados finalizada com sucesso.")