import psycopg2
import os
from dotenv import load_dotenv

load_dotenv()

os.environ["PGCLIENTENCODING"] = "utf-8"


def conectar_banco():
    """
    Cria e retorna uma conexão com o banco de dados PostgreSQL.
    """
    return psycopg2.connect(
        host="localhost",
        database="Cafeterias",
        user="postgres",
        password=os.getenv("senha"),
        port="5432",
        client_encoding="utf8"
    )


def obter_ids_existentes(cur):
    """
    Retorna um conjunto (set) com todos os place_id já cadastrados na tabela cafeterias.
    O uso de set permite verificação O(1) super rápida.
    """
    cur.execute("SELECT place_id FROM cafeterias WHERE place_id IS NOT NULL;")
    return {linha[0] for linha in cur.fetchall()}


def inserir_no_banco(cur, valores_para_banco, nome=""):
    """
    Executa a Procedure no banco de dados para inserir os dados utilizando um cursor já aberto.
    O commit fica a cargo de quem gerencia a conexão.
    """
    query_procedure = """
        CALL inserir_local(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s);
    """
    cur.execute(query_procedure, valores_para_banco)
    print(f"-> A cafeteria '{nome}' foi preparada para inserção.")


def adicionar_no_banco(*args, **kwargs):
    """
    Mantido para retrocompatibilidade caso queira inserir um único registro isolado.
    Abre e fecha a conexão individualmente.
    """
    if len(args) == 1 and isinstance(args[0], (tuple, list)):
        valores_para_banco = tuple(args[0])
        nome = valores_para_banco[1] if len(valores_para_banco) > 1 else ""
    elif len(args) == 2 and isinstance(args[0], (tuple, list)):
        valores_para_banco = tuple(args[0])
        nome = args[1]
    else:
        valores_para_banco = tuple(args)
        nome = args[1] if len(args) > 1 else ""

    conn = None
    cur = None

    try:
        conn = conectar_banco()
        cur = conn.cursor()
        inserir_no_banco(cur, valores_para_banco, nome)
        conn.commit()
        print(f"Sucesso! A cafeteria '{nome}' foi inserida no banco de dados.")

    except psycopg2.Error as e:
        print(f"Erro ao inserir no banco: {e}")
        if conn:
            conn.rollback()

    finally:
        if cur:
            cur.close()
        if conn:
            conn.close()

