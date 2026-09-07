from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC

# Abre o navegador
driver = webdriver.Chrome()

try:
    driver.get("https://www.google.com/maps/search/todas+cafeterias+de+SP/@-23.5899776,-46.671897,13z/")

    # Define uma espera de até 15 segundos
    wait = WebDriverWait(driver, 15)

    # Aguarda até que os resultados das cafeterias apareçam na tela.
    titulos_cafeterias = wait.until(
        EC.presence_of_all_elements_located((By.XPATH, '//div[contains(@class, "qBF1Pd")]'))
    )

    for cafeteria in titulos_cafeterias[:10]:
        print(cafeteria.text)

except Exception as e:
    print("Os elementos não carregaram a tempo ou a classe mudou. Erro:", e)

finally:
    driver.quit()


'''
Estão sendo pegos somentes titulos
Agora é necessário acessar localidade
Lotação em horarios X's do dia
Horario de abertura e fechamento
Preço médio por pessoa
Localidade

'''