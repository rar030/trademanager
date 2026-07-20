#!/bin/bash

# Configurações do App
APP_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
APP_FILE="app.py"
PID_FILE="$APP_DIR/app.pid"
LOG_FILE="$APP_DIR/app.log"
PORT=9000

# Cores para o terminal
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
NC='\033[0m' # Sem Cor

cd "$APP_DIR"

# Função para verificar se o processo está rodando pelo PID
is_running_pid() {
    if [ -f "$PID_FILE" ]; then
        PID=$(cat "$PID_FILE")
        if ps -p "$PID" > /dev/null 2>&1; then
            return 0 # Rodando
        fi
    fi
    return 1 # Não rodando
}

# Função para verificar se a porta está em uso
is_port_in_use() {
    if command -v lsof >/dev/null 2>&1; then
        lsof -i :"$PORT" -t >/dev/null 2>&1
        return $?
    elif command -v ss >/dev/null 2>&1; then
        ss -lptn "sport = :$PORT" | grep -q "$PORT"
        return $?
    elif command -v netstat >/dev/null 2>&1; then
        netstat -lptn | grep -q ":$PORT"
        return $?
    fi
    return 1 # Se não tiver as ferramentas, assume que não está em uso
}

# Função para obter o PID da porta 9000 caso o arquivo PID suma
get_pid_by_port() {
    if command -v lsof >/dev/null 2>&1; then
        lsof -i :"$PORT" -t | head -n 1
    elif command -v fuser >/dev/null 2>&1; then
        fuser "$PORT"/tcp 2>/dev/null | awk '{print $NF}'
    fi
}

start_app() {
    echo -e "${CYAN}Iniciando o Trade Manager...${NC}"
    
    # Verifica se já está rodando
    if is_running_pid; then
        PID=$(cat "$PID_FILE")
        echo -e "${YELLOW}Aviso: O aplicativo já está rodando com o PID $PID.${NC}"
        return 0
    fi

    if is_port_in_use; then
        PORT_PID=$(get_pid_by_port)
        if [ ! -z "$PORT_PID" ]; then
            echo -e "${RED}Erro: A porta $PORT já está em uso pelo processo PID $PORT_PID.${NC}"
            echo "$PORT_PID" > "$PID_FILE"
            echo -e "${YELLOW}Arquivo PID sincronizado com o processo existente.${NC}"
            return 1
        else
            echo -e "${RED}Erro: A porta $PORT já está em uso por outro processo.${NC}"
            return 1
        fi
    fi

    # Garante que as dependências do Flask estão instaladas no ambiente
    # (Opcional, mas ajuda a garantir o funcionamento)
    if [ ! -f "$APP_FILE" ]; then
        echo -e "${RED}Erro: Arquivo $APP_FILE não encontrado no diretório $APP_DIR.${NC}"
        return 1
    fi

    # Inicia o app em background
    nohup python3 "$APP_FILE" > "$LOG_FILE" 2>&1 &
    NEW_PID=$!
    echo "$NEW_PID" > "$PID_FILE"

    # Espera um pouco para garantir que iniciou sem erros
    sleep 1.5

    if ps -p "$NEW_PID" > /dev/null 2>&1; then
        echo -e "${GREEN}✔ Trade Manager iniciado com sucesso! (PID: $NEW_PID)${NC}"
        echo -e "${GREEN}✔ Log gravado em: $LOG_FILE${NC}"
        echo -e "${GREEN}✔ Acesse: http://localhost:$PORT${NC}"
    else
        echo -e "${RED}❌ Falha ao iniciar o aplicativo. Verifique os logs em: $LOG_FILE${NC}"
        if [ -f "$PID_FILE" ]; then rm "$PID_FILE"; fi
    fi
}

stop_app() {
    echo -e "${CYAN}Parando o Trade Manager...${NC}"
    
    # 1. Tenta parar usando o arquivo de PID
    if [ -f "$PID_FILE" ]; then
        PID=$(cat "$PID_FILE")
        if ps -p "$PID" > /dev/null 2>&1; then
            kill "$PID"
            sleep 1
            # Se ainda estiver rodando, força
            if ps -p "$PID" > /dev/null 2>&1; then
                echo -e "${YELLOW}Forçando parada (SIGKILL) do PID $PID...${NC}"
                kill -9 "$PID"
            fi
            echo -e "${GREEN}✔ Processo $PID parado.${NC}"
        else
            echo -e "${YELLOW}Processo com PID $PID já não estava rodando.${NC}"
        fi
        rm "$PID_FILE"
    fi

    # 2. Varredura extra por porta (caso o PID tenha sumido ou não bata)
    if is_port_in_use; then
        PORT_PID=$(get_pid_by_port)
        if [ ! -z "$PORT_PID" ]; then
            echo -e "${YELLOW}Detectado processo residual na porta $PORT (PID: $PORT_PID). Parando...${NC}"
            kill "$PORT_PID" 2>/dev/null
            sleep 1
            if kill -0 "$PORT_PID" 2>/dev/null; then
                kill -9 "$PORT_PID" 2>/dev/null
            fi
            echo -e "${GREEN}✔ Processo na porta $PORT parado.${NC}"
        fi
    fi

    echo -e "${GREEN}✔ Trade Manager foi parado.${NC}"
}

status_app() {
    if is_running_pid; then
        PID=$(cat "$PID_FILE")
        echo -e "${GREEN}● Trade Manager está ATIVO (rodando com PID $PID)${NC}"
        echo -e "${GREEN}  Porta: $PORT | URL: http://localhost:$PORT${NC}"
        return 0
    fi

    if is_port_in_use; then
        PORT_PID=$(get_pid_by_port)
        echo -e "${YELLOW}● Trade Manager está ATIVO (detectado na porta $PORT, PID: $PORT_PID)${NC}"
        echo -e "${YELLOW}  Aviso: Arquivo PID não estava sincronizado. Corrigindo...${NC}"
        echo "$PORT_PID" > "$PID_FILE"
        return 0
    fi

    echo -e "${RED}● Trade Manager está INATIVO (parado)${NC}"
    return 3
}

show_logs() {
    if [ -f "$LOG_FILE" ]; then
        echo -e "${CYAN}Exibindo as últimas 20 linhas de log ($LOG_FILE):${NC}"
        echo "--------------------------------------------------------"
        tail -n 20 "$LOG_FILE"
        echo "--------------------------------------------------------"
        echo -e "${CYAN}Para monitorar em tempo real, use: tail -f $LOG_FILE${NC}"
    else
        echo -e "${RED}Nenhum arquivo de log encontrado em $LOG_FILE.${NC}"
    fi
}

case "$1" in
    start)
        start_app
        ;;
    stop)
        stop_app
        ;;
    restart)
        stop_app
        sleep 1
        start_app
        ;;
    status)
        status_app
        ;;
    logs)
        show_logs
        ;;
    *)
        echo -e "${YELLOW}Uso: $0 {start|stop|restart|status|logs}${NC}"
        exit 1
        ;;
esac

exit 0
