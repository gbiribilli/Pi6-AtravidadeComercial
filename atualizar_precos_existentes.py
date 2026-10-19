import os
import time
import requests
from dotenv import load_dotenv
from conexao import conectar_banco

load_dotenv()

# ==============================================================================
# CONFIGURAÇÃO DE LIMITE DE REQUISIÇÕES
# Como você tem um limite diário de requisições, pode ajustar este número.
# Exemplo: 50 = atualiza até 50 cafeterias por dia. 
# Quando o script roda de novo, ele continua automaticamente de onde parou!
# ==============================================================================
LIMITE_REQUISICOES = 10 

api_key = os.getenv("API")
headers = {
    "X-Goog-Api-Key": api_key,
    "X-Goog-FieldMask": "id,priceRange"
}


def atualizar_precos_existentes():
    conn = None
    cur = None

    try:
        conn = conectar_banco()
        cur = conn.cursor()

        # Busca apenas os locais que ainda NÃO tiveram a faixa de preço consultada
        cur.execute("""
            SELECT place_id, nome 
            FROM cafeterias 
            WHERE faixa_preco_consultada = FALSE 
            ORDER BY nome 
            LIMIT %s;
        """, (LIMITE_REQUISICOES,))

        locais_pendentes = cur.fetchall()

        # Consulta quantos ainda restam no total no banco
        cur.execute("SELECT COUNT(*) FROM cafeterias WHERE faixa_preco_consultada = FALSE;")
        total_pendente_banco = cur.fetchone()[0]

        if not locais_pendentes:
            print("Todas as cafeterias cadastradas no banco já possuem o status de preço atualizado!")
            return

        print(f"Total de cafeterias pendentes no banco: {total_pendente_banco}")
        print(f"Esta execução processará até: {len(locais_pendentes)} locais (limite configurado: {LIMITE_REQUISICOES})\n")

        atualizados_com_preco = 0
        atualizados_sem_preco = 0

        for i, (place_id, nome) in enumerate(locais_pendentes, start=1):
            url = f"https://places.googleapis.com/v1/places/{place_id}"
            
            try:
                response = requests.get(url, headers=headers)
                dados = response.json()

                price_range = dados.get("priceRange", {})
                start_price = price_range.get("startPrice", {})
                end_price = price_range.get("endPrice", {})

                preco_minimo = None
                preco_maximo = None

                if "units" in start_price:
                    preco_minimo = float(start_price["units"]) + float(start_price.get("nanos", 0)) / 1e9

                if "units" in end_price:
                    preco_maximo = float(end_price["units"]) + float(end_price.get("nanos", 0)) / 1e9

                # Atualiza o registro no banco e marca como consultado para nunca mais gastar requisição nele
                cur.execute("""
                    UPDATE cafeterias 
                    SET preco_minimo = %s, 
                        preco_maximo = %s, 
                        faixa_preco_consultada = TRUE 
                    WHERE place_id = %s;
                """, (preco_minimo, preco_maximo, place_id))

                if preco_minimo is not None or preco_maximo is not None:
                    atualizados_com_preco += 1
                    print(f"[{i}/{len(locais_pendentes)}] '{nome}' -> R$ {preco_minimo:.2f} a R$ {preco_maximo:.2f}")
                else:
                    atualizados_sem_preco += 1
                    print(f"[{i}/{len(locais_pendentes)}] '{nome}' -> Não possui faixa de preço informada no Google")

            except Exception as e:
                print(f"[{i}/{len(locais_pendentes)}] Erro ao consultar '{nome}': {e}")

            time.sleep(0.3)  # Intervalo seguro para não estourar rate-limit por segundo

        conn.commit()

        cur.execute("SELECT COUNT(*) FROM cafeterias WHERE faixa_preco_consultada = FALSE;")
        restantes = cur.fetchone()[0]

        print("\n========================================")
        print("Lote concluído com sucesso!")
        print(f"Locais atualizados com faixa de preço: {atualizados_com_preco}")
        print(f"Locais sem faixa informada (marcados como checados): {atualizados_sem_preco}")
        print(f"Locais restantes no banco para os próximos dias: {restantes}")
        print("========================================")

    except Exception as e:
        print(f"Erro na conexão ou banco: {e}")
        if conn:
            conn.rollback()

    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()


if __name__ == "__main__":
    atualizar_precos_existentes()

