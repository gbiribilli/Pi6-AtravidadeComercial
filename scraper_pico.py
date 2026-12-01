"""
Coleta os horários de pico ("Horários de movimento") do Google Maps para as
cafeterias que já estão no banco e grava na coluna `horarios_pico` (jsonb).

O Google só mostra o gráfico para quem está logado. Por isso o script usa um
perfil próprio do Chrome (pasta `chrome_perfil/`), onde você faz login UMA vez.

Uso:
    python scraper_pico.py login       -> abre o Chrome normal com o perfil; faça login e feche
    python scraper_pico.py teste [N]   -> processa N locais (padrão 3) e só imprime, não grava
    python scraper_pico.py             -> processa até LIMITE_POR_EXECUCAO locais e grava no banco

Pode interromper com Ctrl+C a qualquer momento: cada local é salvo assim que é
lido, e a próxima execução continua de onde parou.

ATENÇÃO: use uma conta Google secundária. Acesso automatizado em volume viola os
termos do Google e pode gerar CAPTCHA/restrição. Se aparecer CAPTCHA, o script
para sozinho — espere algumas horas antes de rodar de novo.
"""

import json
import os
import random
import re
import subprocess
import sys
import time
from datetime import date, datetime

from selenium import webdriver
from selenium.common.exceptions import WebDriverException
from selenium.webdriver.chrome.options import Options

from conexao import conectar_banco

# ==============================================================================
# CONFIGURAÇÃO
# ==============================================================================
LIMITE_POR_EXECUCAO = 150      # locais por execução
MIN_AVALIACOES = 50            # abaixo disso o Google quase nunca tem gráfico
PAUSA_ENTRE_LOCAIS = (8, 15)   # segundos (aleatório) entre um local e outro
PAUSA_LONGA_A_CADA = 25        # a cada N locais, uma pausa maior
PAUSA_LONGA = (60, 120)        # segundos

PASTA_PERFIL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "chrome_perfil")
CAMINHOS_CHROME = [
    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
]

# Python: segunda=0 ... domingo=6
DIAS = ["segunda", "terca", "quarta", "quinta", "sexta", "sabado", "domingo"]


class ParadaNecessaria(Exception):
    """Situação em que o script deve parar (CAPTCHA, sem login...)."""


# ==============================================================================
# NAVEGADOR
# ==============================================================================
def caminho_chrome():
    for caminho in CAMINHOS_CHROME:
        if os.path.exists(caminho):
            return caminho
    raise FileNotFoundError("Chrome não encontrado. Ajuste CAMINHOS_CHROME no topo do arquivo.")


def abrir_chrome_para_login():
    """Abre o Chrome comum (sem automação) usando o perfil do scraper.
    O login do Google costuma ser recusado em navegadores controlados por automação,
    então ele é feito aqui, manualmente, por você."""
    os.makedirs(PASTA_PERFIL, exist_ok=True)
    print("Abrindo o Chrome. Faça login na conta Google (de preferência secundária),")
    print("abra https://www.google.com/maps para conferir e depois FECHE o Chrome.")
    subprocess.run([
        caminho_chrome(),
        f"--user-data-dir={PASTA_PERFIL}",
        "https://accounts.google.com/ServiceLogin?continue=https://www.google.com/maps",
    ])
    print("Chrome fechado. Agora rode: python scraper_pico.py teste")


def criar_driver():
    opcoes = Options()
    opcoes.binary_location = caminho_chrome()
    opcoes.add_argument(f"--user-data-dir={PASTA_PERFIL}")
    opcoes.add_argument("--lang=en-US")
    opcoes.add_argument("--window-size=1280,900")
    return webdriver.Chrome(options=opcoes)


# ==============================================================================
# LEITURA DO GRÁFICO
# ==============================================================================
# Roda dentro da página. Rola o painel lateral até o gráfico aparecer e devolve,
# para cada um dos 7 dias do gráfico, a lista de aria-labels das barras.
JS_LER_GRAFICO = r"""
const esperar = ms => new Promise(r => setTimeout(r, ms));
const callback = arguments[arguments.length - 1];
(async () => {
  const texto = () => document.body ? document.body.innerText : "";
  const ehBarra = el => /\d+%\s+busy/i.test(el.getAttribute('aria-label') || '');

  // painel lateral rolável
  const main = document.querySelector('div[role="main"]');
  let painel = null;
  if (main) {
    painel = [...main.querySelectorAll('div')]
      .filter(d => d.scrollHeight > d.clientHeight + 100)
      .sort((a, b) => b.scrollHeight - a.scrollHeight)[0] || null;
  }

  let barras = [];
  for (let i = 0; i < 12; i++) {
    barras = [...document.querySelectorAll('[aria-label]')].filter(ehBarra);
    if (barras.length) break;
    if (painel) painel.scrollTop += 600;
    await esperar(700);
  }

  const resultado = {
    url: location.href,
    limitado: /limited view of Google Maps|visualização limitada/i.test(texto()),
    sem_login: !!document.querySelector('a[href*="ServiceLogin"]'),
    dias: null,
    visivel: null,
  };
  if (!barras.length) return callback(resultado);

  // Estrutura: barra -> dia -> (invólucros) -> container com os 7 dias.
  // Sobe a partir da primeira barra até achar o elemento com 7 filhos que contém todas as barras.
  let container = barras[0].parentElement;
  while (container && !(container.children.length === 7 && barras.every(b => container.contains(b)))) {
    container = container.parentElement;
  }
  const barrasDe = el => [...el.querySelectorAll('[aria-label]')].filter(ehBarra);
  const dias = container ? [...container.children] : [...new Set(barras.map(b => b.parentElement))];
  resultado.dias = dias.map(d => barrasDe(d).map(b => b.getAttribute('aria-label')));
  // dia exibido por padrão (= hoje): aquele cujas barras estão visíveis na tela
  resultado.visivel = dias.findIndex(d => barrasDe(d).some(b => b.parentElement.getClientRects().length > 0));
  callback(resultado);
})().catch(e => callback({erro: String(e)}));
"""

RE_BARRA = re.compile(r"(\d+)%\s+busy at\s+(\d{1,2})\s*([AP]M)", re.I)
RE_AGORA = re.compile(r"usually\s+(\d+)%\s+busy", re.I)


def hora_24(hora, periodo):
    hora = int(hora) % 12
    return hora + 12 if periodo.upper() == "PM" else hora


def interpretar_dia(labels):
    """Converte as aria-labels de um dia em {hora: lotação}."""
    horas = {}
    pendentes = []  # barra "Currently X% busy, usually Y% busy" (sem a hora no texto)
    ultima_hora = None
    for label in labels:
        m = RE_BARRA.search(label)
        if m:
            ultima_hora = hora_24(m.group(2), m.group(3))
            horas[ultima_hora] = int(m.group(1))
            for valor in pendentes:  # a barra "agora" fica logo antes desta
                horas[(ultima_hora - 1) % 24] = valor
            pendentes = []
            continue
        m = RE_AGORA.search(label)
        if m:
            if ultima_hora is not None:
                horas[(ultima_hora + 1) % 24] = int(m.group(1))
                ultima_hora = (ultima_hora + 1) % 24
            else:
                pendentes.append(int(m.group(1)))
    return dict(sorted(horas.items()))


def montar_json(leitura):
    dias_brutos = leitura["dias"]
    if len(dias_brutos) != 7:
        raise ValueError(f"Esperava 7 dias no gráfico, encontrei {len(dias_brutos)}")

    # O dia aberto por padrão no gráfico é o dia de hoje. Com isso descobrimos
    # em que dia da semana o gráfico começa, sem depender do idioma.
    visivel = leitura["visivel"] if leitura["visivel"] is not None and leitura["visivel"] >= 0 else None
    hoje = date.today().weekday()
    inicio = (hoje - visivel) % 7 if visivel is not None else 6  # padrão: começa no domingo

    dias = {}
    for i, labels in enumerate(dias_brutos):
        nome = DIAS[(inicio + i) % 7]
        horas = interpretar_dia(labels)
        if not horas or max(horas.values()) == 0:
            dias[nome] = None  # fechado ou sem movimento
            continue
        pico_hora = max(horas, key=horas.get)
        dias[nome] = {
            "pico_hora": pico_hora,
            "pico_lotacao": horas[pico_hora],
            "horas": {str(h): v for h, v in horas.items()},
        }

    return {
        "disponivel": True,
        "fonte": "google_maps",
        "coletado_em": date.today().isoformat(),
        "dias": {d: dias.get(d) for d in DIAS},
    }


def coletar(driver, place_id):
    driver.get(f"https://www.google.com/maps/place/?q=place_id:{place_id}&hl=en")
    time.sleep(3)

    if "/sorry/" in driver.current_url or "unusual traffic" in driver.page_source.lower():
        raise ParadaNecessaria("O Google pediu CAPTCHA / detectou tráfego incomum. "
                               "Pare por algumas horas antes de rodar de novo.")

    driver.set_script_timeout(30)
    leitura = driver.execute_async_script(JS_LER_GRAFICO)
    if leitura.get("erro"):
        raise RuntimeError(leitura["erro"])

    if leitura["dias"] is None:
        if leitura["limitado"] or leitura["sem_login"]:
            raise ParadaNecessaria("O Google Maps está na 'visualização limitada' (sem login). "
                                   "Rode 'python scraper_pico.py login' e entre na conta.")
        return {"disponivel": False, "coletado_em": date.today().isoformat()}, leitura

    return montar_json(leitura), leitura


# ==============================================================================
# EXECUÇÃO
# ==============================================================================
def buscar_pendentes(cur, limite):
    cur.execute("""
        SELECT place_id, nome
        FROM cafeterias
        WHERE horarios_pico IS NULL
          AND total_avaliacoes >= %s
        ORDER BY total_avaliacoes DESC
        LIMIT %s;
    """, (MIN_AVALIACOES, limite))
    return cur.fetchall()


def resumo(dados):
    if not dados.get("disponivel"):
        return "sem gráfico de movimento"
    partes = []
    for dia, info in dados["dias"].items():
        partes.append(f"{dia[:3]} {info['pico_hora']}h({info['pico_lotacao']}%)" if info else f"{dia[:3]} -")
    return " | ".join(partes)


def executar(modo_teste=False, quantidade=None):
    conn = conectar_banco()
    cur = conn.cursor()
    limite = quantidade or LIMITE_POR_EXECUCAO
    pendentes = buscar_pendentes(cur, limite)

    cur.execute("SELECT COUNT(*) FROM cafeterias WHERE horarios_pico IS NULL AND total_avaliacoes >= %s;",
                (MIN_AVALIACOES,))
    print(f"Pendentes no banco (>= {MIN_AVALIACOES} avaliações): {cur.fetchone()[0]}")
    print(f"Esta execução: {len(pendentes)} locais{' (TESTE, nada será gravado)' if modo_teste else ''}\n")

    driver = criar_driver()
    com_dado = sem_dado = erros = 0
    try:
        for i, (place_id, nome) in enumerate(pendentes, start=1):
            try:
                dados, leitura = coletar(driver, place_id)
            except ParadaNecessaria as e:
                print(f"\n[PARADA] {e}")
                break
            except (WebDriverException, RuntimeError, ValueError) as e:
                erros += 1
                print(f"[{i}/{len(pendentes)}] {nome}: erro, será tentado de novo depois ({e.__class__.__name__}: {str(e)[:120]})")
                continue

            if dados["disponivel"]:
                com_dado += 1
            else:
                sem_dado += 1
            print(f"[{i}/{len(pendentes)}] {nome}: {resumo(dados)}")

            if modo_teste:
                if leitura.get("dias"):
                    print("    exemplo de rótulos lidos:", leitura["dias"][leitura["visivel"] or 0][:3])
            else:
                cur.execute("UPDATE cafeterias SET horarios_pico = %s::jsonb WHERE place_id = %s;",
                            (json.dumps(dados, ensure_ascii=False), place_id))
                conn.commit()

            if i < len(pendentes):
                if i % PAUSA_LONGA_A_CADA == 0:
                    time.sleep(random.uniform(*PAUSA_LONGA))
                else:
                    time.sleep(random.uniform(*PAUSA_ENTRE_LOCAIS))
    except KeyboardInterrupt:
        print("\nInterrompido pelo usuário. O que já foi lido está salvo.")
    finally:
        driver.quit()
        cur.close()
        conn.close()

    print(f"\n{datetime.now():%H:%M} Fim. Com gráfico: {com_dado} | Sem gráfico: {sem_dado} | Erros: {erros}")


if __name__ == "__main__":
    args = sys.argv[1:]
    if args and args[0] == "login":
        abrir_chrome_para_login()
    elif args and args[0] == "teste":
        executar(modo_teste=True, quantidade=int(args[1]) if len(args) > 1 else 3)
    else:
        executar()
