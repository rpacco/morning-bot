"""
One-time setup helpers for the Telegram approval bot.

Run from the repository root:

    python -m scripts.telegram_setup secret          # generate TELEGRAM_WEBHOOK_SECRET
    python -m scripts.telegram_setup chat-id         # find TELEGRAM_CHAT_ID (send /start to the bot first)
    python -m scripts.telegram_setup ping            # send a test message to TELEGRAM_CHAT_ID
    python -m scripts.telegram_setup set-webhook URL # point button presses to the deployed function
    python -m scripts.telegram_setup webhook-info    # check the webhook status / last error

Reads TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID and TELEGRAM_WEBHOOK_SECRET from the
environment.
"""
import argparse
import os
import secrets
import sys

from utils.telegram_client import TelegramClient, TelegramError


def _client(need_chat: bool = True) -> TelegramClient:
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        sys.exit("Defina TELEGRAM_BOT_TOKEN (token do @BotFather).")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if need_chat and not chat_id:
        sys.exit("Defina TELEGRAM_CHAT_ID (use o comando chat-id).")
    return TelegramClient(token=token, chat_id=chat_id or "unset")


def cmd_secret(_: argparse.Namespace) -> None:
    print(secrets.token_urlsafe(32))


def cmd_chat_id(_: argparse.Namespace) -> None:
    tg = _client(need_chat=False)
    try:
        updates = tg.get_updates()
    except TelegramError as exc:
        sys.exit(f"{exc}\nSe já existe webhook configurado, rode delete-webhook antes.")
    chats = {}
    for update in updates:
        chat = (update.get("message") or {}).get("chat") or {}
        if chat.get("id") is not None:
            chats[chat["id"]] = chat.get("username") or chat.get("first_name") or chat.get("title") or ""
    if not chats:
        sys.exit("Nenhuma mensagem encontrada. Mande /start para o bot no Telegram e rode de novo.")
    for chat_id, name in chats.items():
        print(f"{chat_id}\t{name}")


def cmd_ping(_: argparse.Namespace) -> None:
    _client().send_message("✅ Bot de aprovação do EconDataViz conectado.")
    print("Mensagem enviada.")


def cmd_set_webhook(args: argparse.Namespace) -> None:
    secret = os.environ.get("TELEGRAM_WEBHOOK_SECRET")
    if not secret:
        sys.exit("Defina TELEGRAM_WEBHOOK_SECRET (o mesmo valor usado no deploy).")
    _client(need_chat=False).set_webhook(args.url, secret)
    print("Webhook configurado.")


def cmd_delete_webhook(_: argparse.Namespace) -> None:
    _client(need_chat=False).delete_webhook()
    print("Webhook removido.")


def cmd_webhook_info(_: argparse.Namespace) -> None:
    info = _client(need_chat=False).get_webhook_info()
    for key in ("url", "pending_update_count", "last_error_date", "last_error_message"):
        if key in info:
            print(f"{key}: {info[key]}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Configuração do bot de aprovação no Telegram.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("secret", help="Gera um valor para TELEGRAM_WEBHOOK_SECRET").set_defaults(func=cmd_secret)
    sub.add_parser("chat-id", help="Lista os chats que mandaram mensagem ao bot").set_defaults(func=cmd_chat_id)
    sub.add_parser("ping", help="Envia uma mensagem de teste").set_defaults(func=cmd_ping)
    p = sub.add_parser("set-webhook", help="Aponta os botões para a Cloud Function")
    p.add_argument("url", help="URL da função telegram_webhook")
    p.set_defaults(func=cmd_set_webhook)
    sub.add_parser("delete-webhook", help="Remove o webhook").set_defaults(func=cmd_delete_webhook)
    sub.add_parser("webhook-info", help="Mostra o status do webhook").set_defaults(func=cmd_webhook_info)
    args = parser.parse_args()
    try:
        args.func(args)
    except TelegramError as exc:
        sys.exit(str(exc))


if __name__ == "__main__":
    main()
