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
    public_endpoints = ['login', 'static', 'current_session']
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
        
        # Check in database
        db = get_db()
        row = db.execute("SELECT * FROM usuarios WHERE username = ?", (user,)).fetchone()
        if row and row["password"] == pwd:
            session["logged_in"] = True
            session["user"] = row["username"]
            session["role"] = row["role"]
            if request.is_json:
                return jsonify({"ok": True})
            return redirect(url_for("index"))
        elif user == ADMIN_USER and pwd == ADMIN_PASS:
            session["logged_in"] = True
            session["user"] = user
            session["role"] = "admin"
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
        if db_url.startswith("postgres://"):
            db_url = db_url.replace("postgres://", "postgresql://", 1)
        import psycopg2
        conn = psycopg2.connect(db_url)
        return True, conn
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

def ensure_columns(db):
    # Ensure usuarios table
    if db.is_pg:
        db.execute("""CREATE TABLE IF NOT EXISTS usuarios (
            id SERIAL PRIMARY KEY,
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user',
            criado_em TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")
    else:
        db.execute("""CREATE TABLE IF NOT EXISTS usuarios (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user',
            criado_em TEXT NOT NULL DEFAULT (datetime('now')))""")
    db.commit()

    # Seed default users if empty
    users = db.execute("SELECT * FROM usuarios").fetchall()
    if not users:
        db.execute("INSERT INTO usuarios (username, password, role) VALUES (?, ?, ?)", ("rodrigo", "rodrigo", "admin"))
        db.execute("INSERT INTO usuarios (username, password, role) VALUES (?, ?, ?)", ("admin", "123456", "admin"))
        db.commit()

    # Check and add usuario column
    for table in ["backtests", "contas", "fluxo_caixa"]:
        col_exists = False
        try:
            if db.is_pg:
                check_q = f"SELECT 1 FROM information_schema.columns WHERE table_name='{table}' AND column_name='usuario'"
                col_exists = bool(db.execute(check_q).fetchone())
            else:
                db.execute(f"SELECT usuario FROM {table} LIMIT 1")
                col_exists = True
        except Exception:
            col_exists = False

        if not col_exists:
            try:
                db.execute(f"ALTER TABLE {table} ADD COLUMN usuario TEXT")
                db.commit()
                db.execute(f"UPDATE {table} SET usuario = ?", ("rodrigo",))
                db.commit()
            except Exception as e:
                print(f"Error adding column to {table}: {e}")

    # Check and add consistencia_regra column to contas
    col_cons_exists = False
    try:
        if db.is_pg:
            check_q = "SELECT 1 FROM information_schema.columns WHERE table_name='contas' AND column_name='consistencia_regra'"
            col_cons_exists = bool(db.execute(check_q).fetchone())
        else:
            db.execute("SELECT consistencia_regra FROM contas LIMIT 1")
            col_cons_exists = True
    except Exception:
        col_cons_exists = False

    if not col_cons_exists:
        try:
            db.execute("ALTER TABLE contas ADD COLUMN consistencia_regra REAL DEFAULT 0")
            db.commit()
        except Exception as e:
            print(f"Error adding consistencia_regra column to contas: {e}")

    # Check and add tipo column to operacoes
    col_tipo_op_exists = False
    try:
        if db.is_pg:
            check_q = "SELECT 1 FROM information_schema.columns WHERE table_name='operacoes' AND column_name='tipo'"
            col_tipo_op_exists = bool(db.execute(check_q).fetchone())
        else:
            db.execute("SELECT tipo FROM operacoes LIMIT 1")
            col_tipo_op_exists = True
    except Exception:
        col_tipo_op_exists = False

    if not col_tipo_op_exists:
        try:
            db.execute("ALTER TABLE operacoes ADD COLUMN tipo TEXT DEFAULT 'trade'")
            db.commit()
        except Exception as e:
            print(f"Error adding tipo column to operacoes: {e}")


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
            consistencia_regra REAL DEFAULT 0,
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

        db.execute("""CREATE TABLE IF NOT EXISTS diario_trader (
            id SERIAL PRIMARY KEY,
            usuario TEXT,
            data_diario TEXT NOT NULL,
            modo_trader TEXT NOT NULL,
            estado TEXT,
            disciplina TEXT,
            ativo TEXT,
            setup TEXT,
            resultado TEXT,
            r_multiplo REAL NOT NULL DEFAULT 0,
            rr_ratio TEXT,
            entrada TEXT,
            gestao TEXT,
            operacao TEXT,
            fomo TEXT,
            revenge TEXT,
            overtrade TEXT,
            moveu_sl TEXT,
            saiu_antes TEXT,
            nota INTEGER DEFAULT 10,
            obs TEXT,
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
            consistencia_regra REAL DEFAULT 0,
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

        db.execute("""CREATE TABLE IF NOT EXISTS diario_trader (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            usuario TEXT,
            data_diario TEXT NOT NULL,
            modo_trader TEXT NOT NULL,
            estado TEXT,
            disciplina TEXT,
            ativo TEXT,
            setup TEXT,
            resultado TEXT,
            r_multiplo REAL NOT NULL DEFAULT 0,
            rr_ratio TEXT,
            entrada TEXT,
            gestao TEXT,
            operacao TEXT,
            fomo TEXT,
            revenge TEXT,
            overtrade TEXT,
            moveu_sl TEXT,
            saiu_antes TEXT,
            nota INTEGER DEFAULT 10,
            obs TEXT,
            criado_em TEXT NOT NULL DEFAULT (datetime('now')))""")
            
    # ── Projeções de longo prazo ──
    _pk = "id SERIAL PRIMARY KEY" if is_pg else "id INTEGER PRIMARY KEY AUTOINCREMENT"
    _ts = "criado_em TIMESTAMP DEFAULT CURRENT_TIMESTAMP" if is_pg else "criado_em TEXT NOT NULL DEFAULT (datetime('now'))"
    db.execute(f"""CREATE TABLE IF NOT EXISTS projecoes (
        {_pk},
        usuario TEXT,
        nome TEXT NOT NULL,
        capital_inicial REAL NOT NULL,
        pontos_mes REAL NOT NULL,
        capital_por_lote REAL NOT NULL DEFAULT 500,
        lote_step REAL NOT NULL DEFAULT 0.01,
        valor_ponto REAL NOT NULL DEFAULT 1,
        lote_max REAL NOT NULL DEFAULT 0,
        mes_inicio INTEGER NOT NULL,
        ano_inicio INTEGER NOT NULL,
        meses INTEGER NOT NULL DEFAULT 24,
        modo TEXT NOT NULL DEFAULT 'lote',
        pct_mes REAL NOT NULL DEFAULT 10,
        trades_mes INTEGER NOT NULL DEFAULT 20,
        assertividade REAL NOT NULL DEFAULT 0,
        gain_pts REAL NOT NULL DEFAULT 0,
        loss_pts REAL NOT NULL DEFAULT 0,
        spread_pts REAL NOT NULL DEFAULT 0,
        reais TEXT,
        obs TEXT,
        {_ts})""")
    for _col, _def in (("modo", "TEXT NOT NULL DEFAULT 'lote'"), ("pct_mes", "REAL NOT NULL DEFAULT 10"), ("trades_mes", "INTEGER NOT NULL DEFAULT 20"),
                       ("assertividade", "REAL NOT NULL DEFAULT 0"), ("gain_pts", "REAL NOT NULL DEFAULT 0"), ("loss_pts", "REAL NOT NULL DEFAULT 0"), ("spread_pts", "REAL NOT NULL DEFAULT 0")):
        if is_pg:
            db.execute(f"ALTER TABLE projecoes ADD COLUMN IF NOT EXISTS {_col} {_def}")
        else:
            _cols = [r["name"] for r in db.execute("PRAGMA table_info(projecoes)").fetchall()]
            if _col not in _cols:
                db.execute(f"ALTER TABLE projecoes ADD COLUMN {_col} {_def}")
    ensure_columns(db)
    db.commit()
    db.close()

init_db()



@app.route("/api/db_status", methods=["GET"])
def db_status():
    db = get_db()
    return jsonify({
        "is_pg": db.is_pg,
        "type": "PostgreSQL (Nuvem)" if db.is_pg else "SQLite (Efêmero)"
    })


# ── BACKTEST ──────────────────────────────────────────────────────────
@app.route("/")
def index(): return render_template("index.html")

@app.route("/api/backtests", methods=["GET"])
def bt_listar():
    if session.get("role") == "admin":
        rows = get_db().execute("SELECT * FROM backtests ORDER BY dt_ini ASC, id ASC").fetchall()
    else:
        rows = get_db().execute("SELECT * FROM backtests WHERE usuario = ? ORDER BY dt_ini ASC, id ASC", (session["user"],)).fetchall()
    return jsonify([dict(r) for r in rows])

@app.route("/api/backtests", methods=["POST"])
def bt_criar():
    d = request.get_json()
    ops = int(d["total_ops"]); ac = int(d.get("total_acertos") or 0)
    taxa = round((ac/ops)*100,2) if ops>0 else 0
    db = get_db()
    cur = db.execute("""INSERT INTO backtests
        (par,tf,lote,saldo_ini,saldo_fin,total_ops,total_acertos,taxa_acerto,risco,rr_medio,dd_max,dt_ini,dt_fin,obs,usuario)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
        d.get("par",""), d.get("tf","H1"), d.get("lote","Dinâmico"),
        float(d["saldo_ini"]), float(d["saldo_fin"]), ops, ac, taxa, float(d["risco"]),
        float(d["rr_medio"]) if d.get("rr_medio") else None,
        float(d["dd_max"]) if d.get("dd_max") else None,
        d.get("dt_ini"), d.get("dt_fin"), d.get("obs",""), session["user"]))
    db.commit()
    rid = cur.lastrowid
    if not rid:
        try:
            row = cur.fetchone()
            rid = row.get("id") if row else None
        except Exception:
            pass
    if not rid:
        rid = db.execute("SELECT id FROM backtests ORDER BY id DESC LIMIT 1").fetchone()["id"]
    return jsonify(dict(db.execute("SELECT * FROM backtests WHERE id=?", (rid,)).fetchone())), 201

@app.route("/api/backtests/<int:bid>", methods=["PUT"])
def bt_atualizar(bid):
    d = request.get_json()
    ops = int(d["total_ops"]); ac = int(d.get("total_acertos") or 0)
    taxa = round((ac/ops)*100,2) if ops>0 else 0
    db = get_db()
    row = db.execute("SELECT usuario FROM backtests WHERE id = ?", (bid,)).fetchone()
    if not row:
        return jsonify({"error": "Backtest não encontrado"}), 404
    if session.get("role") != "admin" and row["usuario"] != session["user"]:
        return jsonify({"error": "Não autorizado"}), 403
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
    db = get_db()
    row = db.execute("SELECT usuario FROM backtests WHERE id = ?", (bid,)).fetchone()
    if not row:
        return jsonify({"error": "Backtest não encontrado"}), 404
    if session.get("role") != "admin" and row["usuario"] != session["user"]:
        return jsonify({"error": "Não autorizado"}), 403
    db.execute("DELETE FROM backtests WHERE id=?", (bid,))
    db.commit()
    return jsonify({"ok": True})

# ── CONTAS ────────────────────────────────────────────────────────────
@app.route("/api/contas", methods=["GET"])
def contas_listar():
    if session.get("role") == "admin":
        rows = get_db().execute("SELECT * FROM contas ORDER BY criado_em DESC").fetchall()
    else:
        rows = get_db().execute("SELECT * FROM contas WHERE usuario = ? ORDER BY criado_em DESC", (session["user"],)).fetchall()
    return jsonify([dict(r) for r in rows])

@app.route("/api/contas", methods=["POST"])
def contas_criar():
    d = request.get_json(); db = get_db()
    consistencia_regra = float(d.get("consistencia_regra") or 0)
    cur = db.execute("""INSERT INTO contas
        (nome,corretora,valor,dd_diario,dd_total,meta_lucro,comissao_padrao,consistencia_regra,dt_inicio,obs,usuario)
        VALUES(?,?,?,?,?,?,?,?,?,?,?)""", (
        d["nome"], d.get("corretora",""), float(d["valor"]),
        float(d["dd_diario"]), float(d["dd_total"]), float(d["meta_lucro"]),
        float(d.get("comissao_padrao") or 0), consistencia_regra,
        d.get("dt_inicio"), d.get("obs",""), session["user"]))
    db.commit()
    rid = cur.lastrowid
    if not rid:
        try:
            row = cur.fetchone()
            rid = row.get("id") if row else None
        except Exception:
            pass
    if not rid:
        rid = db.execute("SELECT id FROM contas ORDER BY id DESC LIMIT 1").fetchone()["id"]
    return jsonify(dict(db.execute("SELECT * FROM contas WHERE id=?", (rid,)).fetchone())), 201

@app.route("/api/contas/<int:cid>", methods=["PUT"])
def contas_atualizar(cid):
    d = request.get_json(); db = get_db()
    row = db.execute("SELECT usuario FROM contas WHERE id = ?", (cid,)).fetchone()
    if not row:
        return jsonify({"error": "Conta não encontrada"}), 404
    if session.get("role") != "admin" and row["usuario"] != session["user"]:
        return jsonify({"error": "Não autorizado"}), 403
    consistencia_regra = float(d.get("consistencia_regra") or 0)
    db.execute("""UPDATE contas SET nome=?,corretora=?,valor=?,dd_diario=?,dd_total=?,
        meta_lucro=?,comissao_padrao=?,consistencia_regra=?,dt_inicio=?,obs=? WHERE id=?""", (
        d["nome"], d.get("corretora",""), float(d["valor"]),
        float(d["dd_diario"]), float(d["dd_total"]), float(d["meta_lucro"]),
        float(d.get("comissao_padrao") or 0), consistencia_regra,
        d.get("dt_inicio"), d.get("obs",""), cid))
    db.commit()
    return jsonify(dict(db.execute("SELECT * FROM contas WHERE id=?", (cid,)).fetchone()))


@app.route("/api/contas/<int:cid>", methods=["DELETE"])
def contas_deletar(cid):
    db = get_db()
    row = db.execute("SELECT usuario FROM contas WHERE id = ?", (cid,)).fetchone()
    if not row:
        return jsonify({"error": "Conta não encontrada"}), 404
    if session.get("role") != "admin" and row["usuario"] != session["user"]:
        return jsonify({"error": "Não autorizado"}), 403
    db.execute("UPDATE fluxo_caixa SET conta_id=NULL WHERE conta_id=?", (cid,))
    db.execute("DELETE FROM operacoes WHERE conta_id=?", (cid,))
    db.execute("DELETE FROM contas WHERE id=?", (cid,))
    db.commit(); return jsonify({"ok": True})

# ── OPERAÇÕES ─────────────────────────────────────────────────────────
@app.route("/api/operacoes", methods=["GET"])
def ops_listar_todas():
    if session.get("role") == "admin":
        rows = get_db().execute("""
            SELECT o.*, c.nome as conta_nome 
            FROM operacoes o 
            JOIN contas c ON o.conta_id = c.id 
            ORDER BY o.dt_operacao ASC, o.horario ASC, o.id ASC
        """).fetchall()
    else:
        rows = get_db().execute("""
            SELECT o.*, c.nome as conta_nome 
            FROM operacoes o 
            JOIN contas c ON o.conta_id = c.id 
            WHERE c.usuario = ?
            ORDER BY o.dt_operacao ASC, o.horario ASC, o.id ASC
        """, (session["user"],)).fetchall()
    return jsonify([dict(r) for r in rows])

@app.route("/api/contas/<int:cid>/operacoes", methods=["GET"])
def ops_listar(cid):
    db = get_db()
    row = db.execute("SELECT usuario FROM contas WHERE id = ?", (cid,)).fetchone()
    if not row:
        return jsonify({"error": "Conta não encontrada"}), 404
    if session.get("role") != "admin" and row["usuario"] != session["user"]:
        return jsonify({"error": "Não autorizado"}), 403
    rows = db.execute(
        "SELECT * FROM operacoes WHERE conta_id=? ORDER BY dt_operacao ASC, horario ASC, id ASC", (cid,)).fetchall()
    return jsonify([dict(r) for r in rows])

@app.route("/api/contas/<int:cid>/operacoes", methods=["POST"])
def ops_criar(cid):
    d = request.get_json(); db = get_db()
    row = db.execute("SELECT usuario FROM contas WHERE id = ?", (cid,)).fetchone()
    if not row:
        return jsonify({"error": "Conta não encontrada"}), 404
    if session.get("role") != "admin" and row["usuario"] != session["user"]:
        return jsonify({"error": "Não autorizado"}), 403
    cur = db.execute("""INSERT INTO operacoes
        (conta_id,dt_operacao,horario,paridade,direcao,timeframe,setup,
         resultado,comissao,ticket,sl,tp,open_price,close_price,lots,duracao,gain_pct,obs,tipo)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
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
        d.get("obs",""),
        d.get("tipo","trade")))
    db.commit()
    rid = cur.lastrowid
    if not rid:
        try:
            row = cur.fetchone()
            rid = row.get("id") if row else None
        except Exception:
            pass
    if not rid:
        rid = db.execute("SELECT id FROM operacoes ORDER BY id DESC LIMIT 1").fetchone()["id"]
    return jsonify(dict(db.execute("SELECT * FROM operacoes WHERE id=?", (rid,)).fetchone())), 201

@app.route("/api/operacoes/<int:oid>", methods=["PUT"])
def ops_atualizar(oid):
    d = request.get_json(); db = get_db()
    row = db.execute("""
        SELECT c.usuario FROM operacoes o 
        JOIN contas c ON o.conta_id = c.id 
        WHERE o.id = ?
    """, (oid,)).fetchone()
    if not row:
        return jsonify({"error": "Operação não encontrada"}), 404
    if session.get("role") != "admin" and row["usuario"] != session["user"]:
        return jsonify({"error": "Não autorizado"}), 403
    db.execute("""UPDATE operacoes SET dt_operacao=?,horario=?,paridade=?,direcao=?,
        timeframe=?,setup=?,resultado=?,comissao=?,ticket=?,sl=?,tp=?,
        open_price=?,close_price=?,lots=?,duracao=?,gain_pct=?,obs=?,tipo=? WHERE id=?""", (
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
        d.get("obs",""),
        d.get("tipo","trade"), oid))
    db.commit()
    return jsonify(dict(db.execute("SELECT * FROM operacoes WHERE id=?", (oid,)).fetchone()))

@app.route("/api/operacoes/<int:oid>", methods=["DELETE"])
def ops_deletar(oid):
    db = get_db()
    row = db.execute("""
        SELECT c.usuario FROM operacoes o 
        JOIN contas c ON o.conta_id = c.id 
        WHERE o.id = ?
    """, (oid,)).fetchone()
    if not row:
        return jsonify({"error": "Operação não encontrada"}), 404
    if session.get("role") != "admin" and row["usuario"] != session["user"]:
        return jsonify({"error": "Não autorizado"}), 403
    db.execute("DELETE FROM operacoes WHERE id=?", (oid,))
    db.commit()
    return jsonify({"ok": True})

# ── FLUXO DE CAIXA / FECHAMENTO ───────────────────────────────────────
@app.route("/api/fluxo_caixa", methods=["GET"])
def fluxo_listar():
    if session.get("role") == "admin":
        rows = get_db().execute("""
            SELECT f.*, c.nome as conta_nome 
            FROM fluxo_caixa f 
            LEFT JOIN contas c ON f.conta_id = c.id 
            ORDER BY f.data DESC, f.id DESC
        """).fetchall()
    else:
        rows = get_db().execute("""
            SELECT f.*, c.nome as conta_nome 
            FROM fluxo_caixa f 
            LEFT JOIN contas c ON f.conta_id = c.id 
            WHERE f.usuario = ?
            ORDER BY f.data DESC, f.id DESC
        """, (session["user"],)).fetchall()
    return jsonify([dict(r) for r in rows])

@app.route("/api/fluxo_caixa", methods=["POST"])
def fluxo_criar():
    d = request.get_json(); db = get_db()
    cid = d.get("conta_id")
    if cid == "" or cid == "null" or cid is None:
        cid = None
    cur = db.execute("""INSERT INTO fluxo_caixa
        (tipo,conta_id,descricao,valor,data,usuario)
        VALUES(?,?,?,?,?,?)""", (
        d["tipo"], cid, d["descricao"], float(d["valor"]), d["data"], session["user"]))
    db.commit()
    rid = cur.lastrowid
    if not rid:
        try:
            row = cur.fetchone()
            rid = row.get("id") if row else None
        except Exception:
            pass
    if not rid:
        rid = db.execute("SELECT id FROM fluxo_caixa ORDER BY id DESC LIMIT 1").fetchone()["id"]
    row = db.execute("""
        SELECT f.*, c.nome as conta_nome 
        FROM fluxo_caixa f 
        LEFT JOIN contas c ON f.conta_id = c.id 
        WHERE f.id = ?
    """, (rid,)).fetchone()
    return jsonify(dict(row)), 201

@app.route("/api/fluxo_caixa/<int:fid>", methods=["PUT"])
def fluxo_atualizar(fid):
    d = request.get_json(); db = get_db()
    row = db.execute("SELECT usuario FROM fluxo_caixa WHERE id = ?", (fid,)).fetchone()
    if not row:
        return jsonify({"error": "Registro não encontrado"}), 404
    if session.get("role") != "admin" and row["usuario"] != session["user"]:
        return jsonify({"error": "Não autorizado"}), 403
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
    row = db.execute("SELECT usuario FROM fluxo_caixa WHERE id = ?", (fid,)).fetchone()
    if not row:
        return jsonify({"error": "Registro não encontrado"}), 404
    if session.get("role") != "admin" and row["usuario"] != session["user"]:
        return jsonify({"error": "Não autorizado"}), 403
    db.execute("DELETE FROM fluxo_caixa WHERE id=?", (fid,))
    db.commit()
    return jsonify({"ok": True})

# ── GESTÃO DE USUÁRIOS (ADMIN ONLY) ───────────────────────────────────
@app.route("/api/users", methods=["GET"])
def users_listar():
    if session.get("role") != "admin":
        return jsonify({"error": "Não autorizado"}), 403
    rows = get_db().execute("SELECT id, username, role, criado_em FROM usuarios ORDER BY username ASC").fetchall()
    return jsonify([dict(r) for r in rows])

@app.route("/api/users", methods=["POST"])
def users_criar():
    if session.get("role") != "admin":
        return jsonify({"error": "Não autorizado"}), 403
    d = request.get_json()
    username = d.get("username", "").strip()
    password = d.get("password", "").strip()
    role = d.get("role", "user").strip()
    if not username or not password:
        return jsonify({"error": "Preencha usuário e senha."}), 400
    db = get_db()
    try:
        cur = db.execute("INSERT INTO usuarios (username, password, role) VALUES (?, ?, ?)", (username, password, role))
        db.commit()
        rid = cur.lastrowid
        if not rid:
            try:
                row = cur.fetchone()
                rid = row.get("id") if row else None
            except Exception:
                pass
        if not rid:
            rid = db.execute("SELECT id FROM usuarios ORDER BY id DESC LIMIT 1").fetchone()["id"]
        return jsonify(dict(db.execute("SELECT id, username, role, criado_em FROM usuarios WHERE id=?", (rid,)).fetchone())), 201
    except Exception as e:
        return jsonify({"error": "Usuário já existe ou erro no banco."}), 400

@app.route("/api/users/<int:uid>", methods=["PUT"])
def users_atualizar(uid):
    if session.get("role") != "admin":
        return jsonify({"error": "Não autorizado"}), 403
    d = request.get_json()
    username = d.get("username", "").strip()
    password = d.get("password", "").strip()
    role = d.get("role", "user").strip()
    db = get_db()
    if password:
        db.execute("UPDATE usuarios SET username=?, password=?, role=? WHERE id=?", (username, password, role, uid))
    else:
        db.execute("UPDATE usuarios SET username=?, role=? WHERE id=?", (username, role, uid))
    db.commit()
    return jsonify({"ok": True})

@app.route("/api/users/<int:uid>", methods=["DELETE"])
def users_deletar(uid):
    if session.get("role") != "admin":
        return jsonify({"error": "Não autorizado"}), 403
    db = get_db()
    row = db.execute("SELECT username FROM usuarios WHERE id=?", (uid,)).fetchone()
    if not row:
        return jsonify({"error": "Usuário não encontrado."}), 404
    username = row["username"]
    if username in ["rodrigo", "admin"]:
        return jsonify({"error": "Não é permitido excluir os administradores principais."}), 400
    db.execute("DELETE FROM usuarios WHERE id=?", (uid,))
    db.commit()
    return jsonify({"ok": True})

@app.route("/api/session", methods=["GET"])
def current_session():
    return jsonify({
        "logged_in": bool(session.get("logged_in")),
        "user": session.get("user"),
        "role": session.get("role")
    })

# ── DIÁRIO DO TRADER ──────────────────────────────────────────────────
@app.route("/api/diario", methods=["GET"])
def diario_listar():
    if "user" not in session:
        return jsonify({"error": "Unauthorized"}), 401
    rows = get_db().execute("SELECT * FROM diario_trader WHERE usuario = ? ORDER BY data_diario DESC, id DESC", (session["user"],)).fetchall()
    return jsonify([dict(r) for r in rows])

@app.route("/api/diario", methods=["POST"])
def diario_criar():
    if "user" not in session:
        return jsonify({"error": "Unauthorized"}), 401
    d = request.get_json()
    db = get_db()
    db.execute("""INSERT INTO diario_trader (
        usuario, data_diario, modo_trader, estado, disciplina, ativo, setup, resultado, r_multiplo, rr_ratio, entrada, gestao, operacao, fomo, revenge, overtrade, moveu_sl, saiu_antes, nota, obs
    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
        session["user"],
        d["data_diario"],
        d["modo_trader"],
        d.get("estado"),
        d.get("disciplina"),
        d.get("ativo"),
        d.get("setup"),
        d.get("resultado"),
        float(d.get("r_multiplo") or 0),
        d.get("rr_ratio"),
        d.get("entrada"),
        d.get("gestao"),
        d.get("operacao"),
        d.get("fomo"),
        d.get("revenge"),
        d.get("overtrade"),
        d.get("moveu_sl"),
        d.get("saiu_antes"),
        int(d.get("nota") or 10),
        d.get("obs")
    ))
    db.commit()
    return jsonify({"success": True})

@app.route("/api/diario/<int:did>", methods=["DELETE"])
def diario_deletar(did):
    if "user" not in session:
        return jsonify({"error": "Unauthorized"}), 401
    db = get_db()
    row = db.execute("SELECT * FROM diario_trader WHERE id = ?", (did,)).fetchone()
    if not row:
        return jsonify({"error": "Not found"}), 404
    if row["usuario"] != session["user"] and session.get("role") != "admin":
        return jsonify({"error": "Forbidden"}), 403
    db.execute("DELETE FROM diario_trader WHERE id = ?", (did,))
    db.commit()
    return jsonify({"success": True})

# ── PROJEÇÕES DE LONGO PRAZO ──────────────────────────────────────────
_PROJ_CAMPOS = ("nome","capital_inicial","pontos_mes","capital_por_lote","lote_step","valor_ponto","lote_max","mes_inicio","ano_inicio","meses","modo","pct_mes","trades_mes","assertividade","gain_pts","loss_pts","spread_pts","reais","obs")

def _proj_vals(d):
    import json as _json
    reais = d.get("reais")
    if reais is not None and not isinstance(reais, str):
        reais = _json.dumps(reais)
    return (
        (d.get("nome") or "Projeção").strip(),
        float(d.get("capital_inicial") or 0),
        float(d.get("pontos_mes") or 0),
        float(d.get("capital_por_lote") or 500),
        float(d.get("lote_step") or 0.01),
        float(d.get("valor_ponto") or 1),
        float(d.get("lote_max") or 0),
        int(d.get("mes_inicio") or 1),
        int(d.get("ano_inicio") or 2027),
        max(1, min(600, int(d.get("meses") or 24))),
        d.get("modo") if d.get("modo") in ("pct", "fixo") else "lote",
        float(d.get("pct_mes") if d.get("pct_mes") not in (None, "") else 10),
        max(1, int(d.get("trades_mes") or 20)),
        max(0.0, min(100.0, float(d.get("assertividade") or 0))),
        max(0.0, float(d.get("gain_pts") or 0)),
        max(0.0, float(d.get("loss_pts") or 0)),
        max(0.0, float(d.get("spread_pts") or 0)),
        reais or "{}",
        d.get("obs") or "",
    )

def _proj_get_autorizada(pid):
    row = get_db().execute("SELECT * FROM projecoes WHERE id = ?", (pid,)).fetchone()
    if not row:
        return None, (jsonify({"error": "Projeção não encontrada"}), 404)
    if session.get("role") != "admin" and row["usuario"] != session["user"]:
        return None, (jsonify({"error": "Não autorizado"}), 403)
    return row, None

@app.route("/api/projecoes", methods=["GET"])
def projecoes_listar():
    rows = get_db().execute("SELECT * FROM projecoes WHERE usuario = ? ORDER BY id ASC", (session["user"],)).fetchall()
    return jsonify([dict(r) for r in rows])

@app.route("/api/projecoes", methods=["POST"])
def projecoes_criar():
    d = request.get_json() or {}
    db = get_db()
    cur = db.execute("INSERT INTO projecoes (" + ",".join(_PROJ_CAMPOS) + ",usuario) VALUES (" + ",".join("?" * (len(_PROJ_CAMPOS) + 1)) + ")",
                     _proj_vals(d) + (session["user"],))
    db.commit()
    rid = cur.lastrowid or db.execute("SELECT id FROM projecoes WHERE usuario = ? ORDER BY id DESC LIMIT 1", (session["user"],)).fetchone()["id"]
    return jsonify(dict(db.execute("SELECT * FROM projecoes WHERE id = ?", (rid,)).fetchone())), 201

@app.route("/api/projecoes/<int:pid>", methods=["PUT"])
def projecoes_atualizar(pid):
    row, err = _proj_get_autorizada(pid)
    if err: return err
    d = dict(row); d.update(request.get_json() or {})
    db = get_db()
    db.execute("UPDATE projecoes SET " + ",".join(f"{c}=?" for c in _PROJ_CAMPOS) + " WHERE id = ?", _proj_vals(d) + (pid,))
    db.commit()
    return jsonify(dict(db.execute("SELECT * FROM projecoes WHERE id = ?", (pid,)).fetchone()))

@app.route("/api/projecoes/<int:pid>", methods=["DELETE"])
def projecoes_deletar(pid):
    row, err = _proj_get_autorizada(pid)
    if err: return err
    db = get_db()
    db.execute("DELETE FROM projecoes WHERE id = ?", (pid,))
    db.commit()
    return jsonify({"ok": True})

if __name__ == "__main__":
    init_db()
    threading.Thread(target=lambda: (__import__('time').sleep(1), webbrowser.open("http://localhost:9000")), daemon=True).start()
    print("\n✅  Trade Manager rodando em http://localhost:9000\n   Ctrl+C para encerrar.\n")
    app.run(debug=False, port=9000)

