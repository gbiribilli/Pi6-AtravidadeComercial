import populartimes
import os
from dotenv import load_dotenv

# Carrega a chave da API
load_dotenv()
API_KEY = os.getenv("API")
PLACE_ID = "ChIJKznO5SVYzpQRJfeCtBpjv6E"  # Substitua pelo ID desejado

def analisar_picos_da_semana():
    try:
        print("Buscando dados de horários...\n")
        dados = populartimes.get_id(API_KEY, PLACE_ID)
        
        if 'populartimes' in dados:
            print(f"✅ Horários de pico para: {dados.get('name')}\n")
            
            # Lista em português para mapear os índices de 0 a 6
            dias_semana = ['Segunda-feira', 'Terça-feira', 'Quarta-feira', 'Quinta-feira', 'Sexta-feira', 'Sábado', 'Domingo']
            
            # O loop passa por cada um dos 7 dias retornados pela API
            for indice_dia, dia_info in enumerate(dados['populartimes']):
                matriz_24h = dia_info['data']
                
                # Encontra o maior valor de lotação (0 a 100) daquele dia
                lotacao_maxima = max(matriz_24h)
                
                # Se a lotação máxima for 0, o local está fechado neste dia
                if lotacao_maxima == 0:
                    print(f"{dias_semana[indice_dia]}: Fechado ou sem movimento rastreável.")
                else:
                    # Encontra em qual hora (índice da lista) ocorreu essa lotação máxima
                    hora_do_pico = matriz_24h.index(lotacao_maxima)
                    
                    print(f"{dias_semana[indice_dia]}: Pico às {hora_do_pico}h (Lotação: {lotacao_maxima}%)")
                    
        else:
            print("⚠️ A requisição funcionou, mas este local não possui dados de horários suficientes.")
            
    except Exception as e:
        print(f"❌ Erro de execução: {e}")

analisar_picos_da_semana()

