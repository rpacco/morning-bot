"""
One-time setup helpers for the Telegram approval bot.

Run from the repository root:

    python -m scripts.telegram_setup secret          # generate TELEGRAM_WEBHOOK_SECRET
    python -m scripts.telegram_setup chat-id         # find TELEGRAM_CHAT_ID (send /start to the bot first)
    python -m scripts.telegram_setup ping            # send a test message to TELEGRAM_CHAT_ID
    python -m scripts.telegram_setup set-webhook URL # point button presses to the deployed function
    python -m scripts.telegram_setup webhook-info    # check the webhook status / last error
    python -m scripts.telegram_setup test-draft      # send a sample draft with the approval buttons
    python -m scripts.telegram_setup suggest LINK    # print reply suggestions for a post (needs OPENROUTER_API_KEY or ANTHROPIC_API_KEY)

Reads TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID and TELEGRAM_WEBHOOK_SECRET from the
environment or from the .env file at the repository root (gitignored).
test-draft also writes to Firestore, so it needs Google credentials
(GOOGLE_APPLICATION_CREDENTIALS=gcp-credentials.json in .env, for example).
"""
import argparse
import os
import secrets
import sys

from utils.telegram_client import TelegramClient, TelegramError

try:  # local convenience; python-dotenv is not a production dependency
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass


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


def cmd_test_draft(_: argparse.Namespace) -> None:
    import io
    from datetime import datetime

    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from utils.delivery import deliver_draft

    _client()  # exits with a clear message if the token or chat id is missing

    fig, ax = plt.subplots(figsize=(6, 3.5))
    ax.bar(["jan", "fev", "mar"], [1.0, 1.5, 1.2], color="royalblue")
    ax.set_title("Rascunho de teste")
    chart = io.BytesIO()
    fig.savefig(chart, format="jpg")
    plt.close(fig)

    stamp = datetime.now().strftime("%d-%m %Hh%M")
    text = f"🧪 Rascunho de teste ({stamp}). Não poste: toque em ✅ Postei ou 🗑 Descartar para testar os botões."
    deliver_draft("teste", f"Teste {stamp}", text, chart)
    print("Rascunho enviado. Toque num botão no Telegram; o botão deve virar '✅ Postado · ...'.")
    print("Se nada acontecer, rode webhook-info para ver o último erro.")


def cmd_suggest(args: argparse.Namespace) -> None:
    from datetime import date

    from utils.reply_suggestions import SuggestionError, fetch_post_text, find_post_link, suggest_replies

    if args.modelo:
        os.environ["OPENROUTER_MODELS"] = args.modelo
    link = find_post_link(args.link)
    if link is None:
        sys.exit("Isso não é um link de post do X.")
    post_text = fetch_post_text(link) or args.texto
    if not post_text:
        sys.exit("Não consegui ler o post: passe o texto dele com --texto.")

    # Our recent posts, as the webhook would read them from Firestore.
    today = date.today().isoformat()
    our_posts = []
    for url in args.nosso_post or []:
        own = find_post_link(url)
        own_text = fetch_post_text(own) if own else None
        if not own_text:
            sys.exit(f"Não consegui ler o nosso post {url}.")
        our_posts.append({"indicator": "post informado", "date": today, "status": "posted",
                          "text": own_text, "post_url": own.url})
    if args.rascunho:
        our_posts.append({"indicator": "rascunho informado", "date": today, "status": "pending",
                          "text": args.rascunho})
    try:
        suggestions = suggest_replies(link.handle, post_text, our_posts, note=args.nota or "")
    except SuggestionError as exc:
        sys.exit(f"Sem sugestões: {exc}")

    print(f"Post de @{link.handle}:\n{post_text}\n")
    related = suggestions.related
    print(f"Nosso post relacionado: {related.get('post_url') or related.get('indicator')}\n" if related
          else "Nenhum dos nossos posts trata do assunto.\n")
    for i, suggestion in enumerate(suggestions.items, start=1):
        print(f"{i} · {suggestion.angle} ({len(suggestion.text)} caracteres)\n{suggestion.text}\n")
    print(f"Modelo: {suggestions.model}")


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
    sub.add_parser("test-draft", help="Envia um rascunho de teste com os botões").set_defaults(func=cmd_test_draft)
    p = sub.add_parser("suggest", help="Mostra sugestões de resposta para um post do X, sem enviar nada")
    p.add_argument("link", help="Link do post no X")
    p.add_argument("--nosso-post", action="append", help="Link de um post nosso recente (pode repetir)")
    p.add_argument("--rascunho", help="Texto de um rascunho ainda não publicado")
    p.add_argument("--nota", help="Nota para o Claude, como o ângulo desejado")
    p.add_argument("--texto", help="Texto do post, se o embed do X não conseguir lê-lo")
    p.add_argument("--modelo", help="Modelo do OpenRouter a usar, para comparar (ex.: google/gemma-4-31b-it:free)")
    p.set_defaults(func=cmd_suggest)
    args = parser.parse_args()
    try:
        args.func(args)
    except TelegramError as exc:
        sys.exit(str(exc))


if __name__ == "__main__":
    main()
