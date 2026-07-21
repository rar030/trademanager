#!/usr/bin/env python3
"""
Trade Manager — Backtest + Mesas Proprietárias
Execute: python app.py  |  Acesse: http://localhost:9000
"""
import os, sqlite3, webbrowser, threading
from flask import Flask, jsonify, request, render_template, g, session, redirect, url_for

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH  = os.path.join(BASE_DIR, "backtest.db")
app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "trade-manager-secret-key-2026")

ADMIN_USER = os.environ.get("ADMIN_USER", "admin")
ADMIN_PASS = os.environ.get("ADMIN_PASS", "123456")

@app.before_request
def require_login():
    public_endpoints = ['login', 'static']
    if request.endpoint in public_endpoints:
        return None
    if not session.get("logged_in"):
        if request.path.startswith('/api/'):
            return jsonify({"error": "Não autorizado"}), 401
        return redirect(url_for('login'))

@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if session.get("logged_in"):
        return redirect(url_for("index"))
    if request.method == "POST":
        data = request.form if request.form else (request.get_json(silent=True) or {})
        user = data.get("username", "").strip()
        pwd = data.get("password", "").strip()
        if user == ADMIN_USER and pwd == ADMIN_PASS:
            session["logged_in"] = True
            session["user"] = user
            if request.is_json:
                return jsonify({"ok": True})
            return redirect(url_for("index"))
        else:
            error = "Usuário ou senha incorretos."
            if request.is_json:
                return jsonify({"error": error}), 400
    return render_template("login.html", error=error)

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

class DBResult:
    def __init__(self, is_pg, cur, last_id=None):
        self.is_pg = is_pg
        self.cur = cur
        self._last_id = last_id

    @property
    def lastrowid(self):
        return self._last_id

    def fetchall(self):
        if self.is_pg:
            try:
                return [dict(row) for row in self.cur.fetchall()]
            except Exception:
                return []
        rows = self.cur.fetchall()
        return [dict(r) for r in rows]

    def fetchone(self):
        if self.is_pg:
            try:
                row = self.cur.fetchone()
                return dict(row) if row else None
            except Exception:
                return None
        row = self.cur.fetchone()
        return dict(row) if row else None

class DBWrapper:
    def __init__(self, is_pg, conn):
        self.is_pg = is_pg
        self.conn = conn

    def execute(self, query, params=()):
        if self.is_pg:
            pg_query = query.replace("?", "%s")
            is_insert = pg_query.strip().upper().startswith("INSERT")
            if is_insert and "RETURNING" not in pg_query.upper():
                pg_query += " RETURNING id"
            
            import psycopg2.extras
            cur = self.conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
            cur.execute(pg_query, params)
            last_id = None
            if is_insert:
                try:
                    row = cur.fetchone()
                    if row and "id" in row:
                        last_id = row["id"]
                except Exception:
                    pass
            return DBResult(True, cur, last_id)
        else:
            cur = self.conn.execute(query, params)
            return DBResult(False, cur, getattr(cur, "lastrowid", None))

    def commit(self):
        self.conn.commit()

    def close(self):
        self.conn.close()

def get_raw_connection():
    db_url = os.environ.get("DATABASE_URL")
    if db_url:
        try:
            db_url = db_url.strip()
            if db_url.startswith("postgres://"):
                db_url = db_url.replace("postgres://", "postgresql://", 1)
            import psycopg2
            conn = psycopg2.connect(db_url)
            return True, conn
        except Exception as e:
            print(f"⚠️ Erro ao conectar no PostgreSQL: {e}")
            conn = sqlite3.connect(DB_PATH)
            conn.row_factory = sqlite3.Row
            return False, conn
    else:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        return False, conn


def get_db():
    db = getattr(g, "_database", None)
    if db is None:
        is_pg, conn = get_raw_connection()
        db = g._database = DBWrapper(is_pg, conn)
    return db

@app.teardown_appcontext
def close_db(exc):
    db = getattr(g, "_database", None)
    if db is not None:
        db.close()

def init_db():
    is_pg, conn = get_raw_connection()
    db = DBWrapper(is_pg, conn)
    
    if is_pg:
        db.execute("""CREATE TABLE IF NOT EXISTS backtests (
            id SERIAL PRIMARY KEY,
            par TEXT NOT NULL, tf TEXT NOT NULL,
            lote TEXT NOT NULL DEFAULT 'Dinâmico',
            saldo_ini REAL NOT NULL, saldo_fin REAL NOT NULL,
            total_ops INTEGER NOT NULL, total_acertos INTEGER NOT NULL DEFAULT 0,
            taxa_acerto REAL NOT NULL, risco REAL NOT NULL,
            rr_medio REAL, dd_max REAL,
            dt_ini TEXT, dt_fin TEXT, obs TEXT,
            criado_em TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")

        db.execute("""CREATE TABLE IF NOT EXISTS contas (
            id SERIAL PRIMARY KEY,
            nome TEXT NOT NULL, corretora TEXT,
            valor REAL NOT NULL, dd_diario REAL NOT NULL,
            dd_total REAL NOT NULL, meta_lucro REAL NOT NULL,
            comissao_padrao REAL NOT NULL DEFAULT 0,
            dt_inicio TEXT, ativa INTEGER NOT NULL DEFAULT 1,
            obs TEXT, criado_em TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")

        db.execute("""CREATE TABLE IF NOT EXISTS operacoes (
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

        db.execute("""CREATE TABLE IF NOT EXISTS fluxo_caixa (
            id SERIAL PRIMARY KEY,
            tipo TEXT NOT NULL,
            conta_id INTEGER REFERENCES contas(id) ON DELETE SET NULL,
            descricao TEXT NOT NULL,
            valor REAL NOT NULL,
            data TEXT NOT NULL,
            criado_em TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")
    else:
        db.execute("""CREATE TABLE IF NOT EXISTS backtests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            par TEXT NOT NULL, tf TEXT NOT NULL,
            lote TEXT NOT NULL DEFAULT 'Dinâmico',
            saldo_ini REAL NOT NULL, saldo_fin REAL NOT NULL,
            total_ops INTEGER NOT NULL, total_acertos INTEGER NOT NULL DEFAULT 0,
            taxa_acerto REAL NOT NULL, risco REAL NOT NULL,
            rr_medio REAL, dd_max REAL,
            dt_ini TEXT, dt_fin TEXT, obs TEXT,
            criado_em TEXT NOT NULL DEFAULT (datetime('now')))""")

        db.execute("""CREATE TABLE IF NOT EXISTS contas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nome TEXT NOT NULL, corretora TEXT,
            valor REAL NOT NULL, dd_diario REAL NOT NULL,
            dd_total REAL NOT NULL, meta_lucro REAL NOT NULL,
            comissao_padrao REAL NOT NULL DEFAULT 0,
            dt_inicio TEXT, ativa INTEGER NOT NULL DEFAULT 1,
            obs TEXT, criado_em TEXT NOT NULL DEFAULT (datetime('now')))""")

        db.execute("""CREATE TABLE IF NOT EXISTS operacoes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            conta_id INTEGER NOT NULL REFERENCES contas(id),
            dt_operacao TEXT NOT NULL, horario TEXT,
            paridade TEXT NOT NULL, direcao TEXT NOT NULL,
            timeframe TEXT, setup TEXT,
            resultado REAL NOT NULL,
            comissao REAL NOT NULL DEFAULT 0,
            ticket TEXT, sl REAL, tp REAL,
            open_price REAL, close_price REAL,
            lots REAL, duracao TEXT, gain_pct REAL,
            obs TEXT, criado_em TEXT NOT NULL DEFAULT (datetime('now')))""")

        db.execute("""CREATE TABLE IF NOT EXISTS fluxo_caixa (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tipo TEXT NOT NULL,
            conta_id INTEGER REFERENCES contas(id) ON DELETE SET NULL,
            descricao TEXT NOT NULL,
            valor REAL NOT NULL,
            data TEXT NOT NULL,
            criado_em TEXT NOT NULL DEFAULT (datetime('now')))""")
            
    db.commit()
    db.close()

init_db()


# ── BACKTEST & STATUS ──────────────────────────────────────────────────
@app.route("/")
def index(): return render_template("index.html")

@app.route("/api/db_status")
def db_status():
    is_pg = get_db().is_pg
    return jsonify({
        "is_pg": is_pg,
        "type": "PostgreSQL (Nuvem - Permanente)" if is_pg else "SQLite (Local/Efêmero)"
    })


@app.route("/api/backtests", methods=["GET"])
def bt_listar():
    rows = get_db().execute("SELECT * FROM backtests ORDER BY dt_ini ASC, id ASC").fetchall()
    return jsonify([dict(r) for r in rows])

@app.route("/api/backtests", methods=["POST"])
def bt_criar():
    d = request.get_json()
    ops = int(d["total_ops"]); ac = int(d.get("total_acertos") or 0)
    taxa = round((ac/ops)*100,2) if ops>0 else 0
    db = get_db()
    cur = db.execute("""INSERT INTO backtests
        (par,tf,lote,saldo_ini,saldo_fin,total_ops,total_acertos,taxa_acerto,risco,rr_medio,dd_max,dt_ini,dt_fin,obs)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
        d.get("par",""), d.get("tf","H1"), d.get("lote","Dinâmico"),
        float(d["saldo_ini"]), float(d["saldo_fin"]), ops, ac, taxa, float(d["risco"]),
        float(d["rr_medio"]) if d.get("rr_medio") else None,
        float(d["dd_max"]) if d.get("dd_max") else None,
        d.get("dt_ini"), d.get("dt_fin"), d.get("obs","")))
    db.commit()
    return jsonify(dict(db.execute("SELECT * FROM backtests WHERE id=?", (cur.lastrowid,)).fetchone())), 201

@app.route("/api/backtests/<int:bid>", methods=["PUT"])
def bt_atualizar(bid):
    d = request.get_json()
    ops = int(d["total_ops"]); ac = int(d.get("total_acertos") or 0)
    taxa = round((ac/ops)*100,2) if ops>0 else 0
    db = get_db()
    db.execute("""UPDATE backtests SET par=?,tf=?,lote=?,saldo_ini=?,saldo_fin=?,
        total_ops=?,total_acertos=?,taxa_acerto=?,risco=?,rr_medio=?,dd_max=?,dt_ini=?,dt_fin=?,obs=?
        WHERE id=?""", (
        d.get("par",""), d.get("tf","H1"), d.get("lote","Dinâmico"),
        float(d["saldo_ini"]), float(d["saldo_fin"]), ops, ac, taxa, float(d["risco"]),
        float(d["rr_medio"]) if d.get("rr_medio") else None,
        float(d["dd_max"]) if d.get("dd_max") else None,
        d.get("dt_ini"), d.get("dt_fin"), d.get("obs",""), bid))
    db.commit()
    return jsonify(dict(db.execute("SELECT * FROM backtests WHERE id=?", (bid,)).fetchone()))

@app.route("/api/backtests/<int:bid>", methods=["DELETE"])
def bt_deletar(bid):
    db = get_db(); db.execute("DELETE FROM backtests WHERE id=?", (bid,)); db.commit()
    return jsonify({"ok": True})

# ── CONTAS ────────────────────────────────────────────────────────────
@app.route("/api/contas", methods=["GET"])
def contas_listar():
    rows = get_db().execute("SELECT * FROM contas ORDER BY criado_em DESC").fetchall()
    return jsonify([dict(r) for r in rows])

@app.route("/api/contas", methods=["POST"])
def contas_criar():
    d = request.get_json(); db = get_db()
    cur = db.execute("""INSERT INTO contas
        (nome,corretora,valor,dd_diario,dd_total,meta_lucro,comissao_padrao,dt_inicio,obs)
        VALUES(?,?,?,?,?,?,?,?,?)""", (
        d["nome"], d.get("corretora",""), float(d["valor"]),
        float(d["dd_diario"]), float(d["dd_total"]), float(d["meta_lucro"]),
        float(d.get("comissao_padrao") or 0),
        d.get("dt_inicio"), d.get("obs","")))
    db.commit()
    return jsonify(dict(db.execute("SELECT * FROM contas WHERE id=?", (cur.lastrowid,)).fetchone())), 201

@app.route("/api/contas/<int:cid>", methods=["PUT"])
def contas_atualizar(cid):
    d = request.get_json(); db = get_db()
    db.execute("""UPDATE contas SET nome=?,corretora=?,valor=?,dd_diario=?,dd_total=?,
        meta_lucro=?,comissao_padrao=?,dt_inicio=?,obs=? WHERE id=?""", (
        d["nome"], d.get("corretora",""), float(d["valor"]),
        float(d["dd_diario"]), float(d["dd_total"]), float(d["meta_lucro"]),
        float(d.get("comissao_padrao") or 0),
        d.get("dt_inicio"), d.get("obs",""), cid))
    db.commit()
    return jsonify(dict(db.execute("SELECT * FROM contas WHERE id=?", (cid,)).fetchone()))

@app.route("/api/contas/<int:cid>", methods=["DELETE"])
def contas_deletar(cid):
    db = get_db()
    db.execute("UPDATE fluxo_caixa SET conta_id=NULL WHERE conta_id=?", (cid,))
    db.execute("DELETE FROM operacoes WHERE conta_id=?", (cid,))
    db.execute("DELETE FROM contas WHERE id=?", (cid,))
    db.commit(); return jsonify({"ok": True})

# ── OPERAÇÕES ─────────────────────────────────────────────────────────
@app.route("/api/operacoes", methods=["GET"])
def ops_listar_todas():
    rows = get_db().execute("""
        SELECT o.*, c.nome as conta_nome 
        FROM operacoes o 
        JOIN contas c ON o.conta_id = c.id 
        ORDER BY o.dt_operacao ASC, o.horario ASC, o.id ASC
    """).fetchall()
    return jsonify([dict(r) for r in rows])

@app.route("/api/contas/<int:cid>/operacoes", methods=["GET"])
def ops_listar(cid):
    rows = get_db().execute(
        "SELECT * FROM operacoes WHERE conta_id=? ORDER BY dt_operacao ASC, horario ASC, id ASC", (cid,)).fetchall()
    return jsonify([dict(r) for r in rows])

@app.route("/api/contas/<int:cid>/operacoes", methods=["POST"])
def ops_criar(cid):
    try:
        d = request.get_json(); db = get_db()
        cur = db.execute("""INSERT INTO operacoes
            (conta_id,dt_operacao,horario,paridade,direcao,timeframe,setup,
             resultado,comissao,ticket,sl,tp,open_price,close_price,lots,duracao,gain_pct,obs)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
            cid, d["dt_operacao"], d.get("horario",""),
            d["paridade"], d["direcao"], d.get("timeframe",""), d.get("setup",""),
            float(d["resultado"]), float(d.get("comissao") or 0),
            d.get("ticket",""),
            float(d["sl"]) if d.get("sl") else None,
            float(d["tp"]) if d.get("tp") else None,
            float(d["open_price"]) if d.get("open_price") else None,
            float(d["close_price"]) if d.get("close_price") else None,
            float(d["lots"]) if d.get("lots") else None,
            d.get("duracao",""), 
            float(d["gain_pct"]) if d.get("gain_pct") else None,
            d.get("obs","")))
        db.commit()
        last_id = cur.lastrowid
        row = None
        if last_id:
            row = db.execute("SELECT * FROM operacoes WHERE id=?", (last_id,)).fetchone()
        return jsonify(safe_dict_row(row)), 201
    except Exception as e:
        print(f"❌ Erro em ops_criar: {e}")
        return jsonify({"error": str(e)}), 500

@app.route("/api/operacoes/<int:oid>", methods=["PUT"])
def ops_atualizar(oid):
    try:
        d = request.get_json(); db = get_db()
        db.execute("""UPDATE operacoes SET dt_operacao=?,horario=?,paridade=?,direcao=?,
            timeframe=?,setup=?,resultado=?,comissao=?,ticket=?,sl=?,tp=?,
            open_price=?,close_price=?,lots=?,duracao=?,gain_pct=?,obs=? WHERE id=?""", (
            d["dt_operacao"], d.get("horario",""),
            d["paridade"], d["direcao"], d.get("timeframe",""), d.get("setup",""),
            float(d["resultado"]), float(d.get("comissao") or 0),
            d.get("ticket",""),
            float(d["sl"]) if d.get("sl") else None,
            float(d["tp"]) if d.get("tp") else None,
            float(d["open_price"]) if d.get("open_price") else None,
            float(d["close_price"]) if d.get("close_price") else None,
            float(d["lots"]) if d.get("lots") else None,
            d.get("duracao",""),
            float(d["gain_pct"]) if d.get("gain_pct") else None,
            d.get("obs",""), oid))
        db.commit()
        row = db.execute("SELECT * FROM operacoes WHERE id=?", (oid,)).fetchone()
        return jsonify(safe_dict_row(row))
    except Exception as e:
        print(f"❌ Erro em ops_atualizar: {e}")
        return jsonify({"error": str(e)}), 500

@app.route("/api/operacoes/<int:oid>", methods=["DELETE"])
def ops_deletar(oid):
    db = get_db(); db.execute("DELETE FROM operacoes WHERE id=?", (oid,)); db.commit()
    return jsonify({"ok": True})

# ── FLUXO DE CAIXA / FECHAMENTO ───────────────────────────────────────
@app.route("/api/fluxo_caixa", methods=["GET"])
def fluxo_listar():
    rows = get_db().execute("""
        SELECT f.*, c.nome as conta_nome 
        FROM fluxo_caixa f 
        LEFT JOIN contas c ON f.conta_id = c.id 
        ORDER BY f.data DESC, f.id DESC
    """).fetchall()
    return jsonify([dict(r) for r in rows])

@app.route("/api/fluxo_caixa", methods=["POST"])
def fluxo_criar():
    d = request.get_json(); db = get_db()
    cid = d.get("conta_id")
    if cid == "" or cid == "null" or cid is None:
        cid = None
    cur = db.execute("""INSERT INTO fluxo_caixa
        (tipo,conta_id,descricao,valor,data)
        VALUES(?,?,?,?,?)""", (
        d["tipo"], cid, d["descricao"], float(d["valor"]), d["data"]))
    db.commit()
    row = db.execute("""
        SELECT f.*, c.nome as conta_nome 
        FROM fluxo_caixa f 
        LEFT JOIN contas c ON f.conta_id = c.id 
        WHERE f.id = ?
    """, (cur.lastrowid,)).fetchone()
    return jsonify(dict(row)), 201

@app.route("/api/fluxo_caixa/<int:fid>", methods=["PUT"])
def fluxo_atualizar(fid):
    d = request.get_json(); db = get_db()
    cid = d.get("conta_id")
    if cid == "" or cid == "null" or cid is None:
        cid = None
    db.execute("""UPDATE fluxo_caixa 
        SET tipo=?, conta_id=?, descricao=?, valor=?, data=? 
        WHERE id=?""", (
        d["tipo"], cid, d["descricao"], float(d["valor"]), d["data"], fid))
    db.commit()
    row = db.execute("""
        SELECT f.*, c.nome as conta_nome 
        FROM fluxo_caixa f 
        LEFT JOIN contas c ON f.conta_id = c.id 
        WHERE f.id = ?
    """, (fid,)).fetchone()
    return jsonify(dict(row))

@app.route("/api/fluxo_caixa/<int:fid>", methods=["DELETE"])
def fluxo_deletar(fid):
    db = get_db()
    db.execute("DELETE FROM fluxo_caixa WHERE id=?", (fid,))
    db.commit()
    return jsonify({"ok": True})

if __name__ == "__main__":
    init_db()
    threading.Thread(target=lambda: (__import__('time').sleep(1), webbrowser.open("http://localhost:9000")), daemon=True).start()
    print("\n✅  Trade Manager rodando em http://localhost:9000\n   Ctrl+C para encerrar.\n")
    app.run(debug=False, port=9000)
