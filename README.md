# Backtest Analyzer

Painel de análise de backtests com banco de dados SQLite local.

## Instalação (apenas na primeira vez)

Abra o terminal na pasta do projeto e execute:

```
pip install -r requirements.txt
```

## Como rodar

Você pode gerenciar o aplicativo usando o script de controle `control.sh`:

```bash
# Iniciar o aplicativo em segundo plano
./control.sh start

# Parar o aplicativo
./control.sh stop

# Reiniciar o aplicativo
./control.sh restart

# Verificar se está rodando
./control.sh status

# Visualizar os logs recentes
./control.sh logs
```

O navegador abrirá automaticamente em http://localhost:9000.

Se preferir rodar manualmente no primeiro plano:
```bash
python app.py
```
Para encerrar no primeiro plano: pressione Ctrl+C no terminal.

## Onde ficam os dados

Os dados são salvos em `backtest.db` na mesma pasta.
Faça backup desse arquivo para não perder os registros.

## Estrutura

```
backtest_app/
├── app.py              ← servidor Flask
├── requirements.txt    ← dependências
├── backtest.db         ← banco SQLite (criado automaticamente)
└── templates/
    └── index.html      ← interface do painel
```
# trademanager
