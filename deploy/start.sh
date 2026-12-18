#!/usr/bin/env bash
# tmuxセッション pshare でサーバーを起動する（Ubuntu側で実行）
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -f .env ]; then
    (umask 077; echo "PSHARE_TOKEN=$(openssl rand -hex 24)" > .env)
    echo ".env を作り、トークンを生成しました。発表用Macの設定に同じ値を書いてください。"
fi
if tmux has-session -t '=pshare' 2>/dev/null; then
    echo "すでに起動しています。確認: tmux attach -t pshare"
    exit 1
fi
uv sync --locked --no-dev
tmux new-session -d -s pshare -c "$PWD" 'uv run --no-sync --env-file .env pshare-server; echo "サーバーが停止しました"; exec bash'
echo "起動しました。確認: tmux attach -t pshare（抜けるときは Ctrl+b d）"
