#!/usr/bin/env python3
"""
Script de migração de dados: SQLite local (backtest.db) -> PostgreSQL (DATABASE_URL)
"""
import os, sqlite3, sys

def migrate():
    db_url = os.environ.get("DATABASE_URL")
    if not db_url:
        print("❌ Erro: A variável DATABASE_URL não foi definida.")
        print("Uso: DATABASE_URL='postgres://user:pass@ep-xyz.neon.tech/neondb' python3 migrate.py")
        sys.exit(1)

    if db_url.startswith("postgres://"):
        db_url = db_url.replace("postgres://", "postgresql://", 1)

    try:
        import psycopg2
        import psycopg2.extras
    except ImportError:
        print("❌ Erro: instale o psycopg2-binary rodando: pip install psycopg2-binary")
        sys.exit(1)

    sqlite_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "backtest.db")
    if not os.path.exists(sqlite_path):
        print(f"❌ Arquivo {sqlite_path} não encontrado.")
        sys.exit(1)

    print("🔌 Conectando ao SQLite local e ao PostgreSQL em nuvem...")
    sq_conn = sqlite3.connect(sqlite_path)
    sq_conn.row_factory = sqlite3.Row

    pg_conn = psycopg2.connect(db_url)
    pg_cur = pg_conn.cursor()

    print("🔨 Criando tabelas no PostgreSQL se não existirem...")
    pg_cur.execute("""CREATE TABLE IF NOT EXISTS backtests (
        id SERIAL PRIMARY KEY,
        par TEXT NOT NULL, tf TEXT NOT NULL,
        lote TEXT NOT NULL DEFAULT 'Dinâmico',
        saldo_ini REAL NOT NULL, saldo_fin REAL NOT NULL,
        total_ops INTEGER NOT NULL, total_acertos INTEGER NOT NULL DEFAULT 0,
        taxa_acerto REAL NOT NULL, risco REAL NOT NULL,
        rr_medio REAL, dd_max REAL,
        dt_ini TEXT, dt_fin TEXT, obs TEXT,
        criado_em TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")

    pg_cur.execute("""CREATE TABLE IF NOT EXISTS contas (
        id SERIAL PRIMARY KEY,
        nome TEXT NOT NULL, corretora TEXT,
        valor REAL NOT NULL, dd_diario REAL NOT NULL,
        dd_total REAL NOT NULL, meta_lucro REAL NOT NULL,
        comissao_padrao REAL NOT NULL DEFAULT 0,
        dt_inicio TEXT, ativa INTEGER NOT NULL DEFAULT 1,
        obs TEXT, criado_em TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")

    pg_cur.execute("""CREATE TABLE IF NOT EXISTS operacoes (
        id SERIAL PRIMARY KEY,
        conta_id INTEGER NOT NULL REFERENCES contas(id) ON DELETE CASCADE,
        dt_operacao TEXT NOT NULL, horario TEXT,
        paridade TEXT NOT NULL, direcao TEXT NOT NULL,
        timeframe TEXT, setup TEXT,
        resultado REAL NOT NULL,
        comissao REAL NOT NULL DEFAULT 0,
        ticket TEXT, sl REAL, tp REAL,
        open_price REAL, close_price REAL,
        lots REAL, duracao TEXT, gain_pct REAL,
        obs TEXT, criado_em TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")

    pg_cur.execute("""CREATE TABLE IF NOT EXISTS fluxo_caixa (
        id SERIAL PRIMARY KEY,
        tipo TEXT NOT NULL,
        conta_id INTEGER REFERENCES contas(id) ON DELETE SET NULL,
        descricao TEXT NOT NULL,
        valor REAL NOT NULL,
        data TEXT NOT NULL,
        criado_em TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")
    pg_conn.commit()

    tables = ["backtests", "contas", "operacoes", "fluxo_caixa"]

    for table in tables:
        rows = [dict(r) for r in sq_conn.execute(f"SELECT * FROM {table}").fetchall()]
        if not rows:
            print(f"ℹ️ Tabela '{table}': nenhum registro local.")
            continue

        columns = list(rows[0].keys())
        cols_str = ", ".join(columns)
        placeholders = ", ".join(["%s"] * len(columns))
        insert_sql = f"INSERT INTO {table} ({cols_str}) VALUES ({placeholders}) ON CONFLICT (id) DO NOTHING"

        count = 0
        for row in rows:
            vals = [row[col] for col in columns]
            pg_cur.execute(insert_sql, vals)
            count += 1

        pg_cur.execute(f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), COALESCE((SELECT MAX(id) FROM {table}), 1));")
        print(f"✅ Tabela '{table}': {count} registros copiados com sucesso!")

    pg_conn.commit()
    pg_conn.close()
    sq_conn.close()
    print("\n🎉 Migração concluída com sucesso! Todos os seus dados locais agora estão no banco em nuvem.")

if __name__ == "__main__":
    migrate()
