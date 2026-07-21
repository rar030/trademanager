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
