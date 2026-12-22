"""
Links to the conversation on X about an indicator that was just released.

The bot never replies on X: X's automation rules forbid automated replies to
posts found by keyword search. These links only open X's own search, already
filtered, so a person can find the posts and reply by hand.

Each draft gets:
    🔥 Repercussão hoje   top posts in Portuguese about the indicator since
                          the draft's date, from any account;
    🔎 Contas da lista    latest posts about it from the people listed in
                          config/x_watchlist.txt (split into several buttons
                          when the list is long);
    📣 Perfis de notícia  the same for the large news profiles listed in
                          config/x_watchlist_noticias.txt, whose posts get
                          many replies within minutes.
"""
import logging
import re
from pathlib import Path
from typing import Iterable, Optional, Sequence
from urllib.parse import quote

logger = logging.getLogger(__name__)

X_SEARCH_URL = "https://x.com/search"
_CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"
WATCHLIST_PATH = _CONFIG_DIR / "x_watchlist.txt"
NEWS_WATCHLIST_PATH = _CONFIG_DIR / "x_watchlist_noticias.txt"

# One button label per account list, in the order the buttons appear.
WATCHLISTS: list[tuple[str, Path]] = [
    ("🔎 Contas da lista", WATCHLIST_PATH),
    ("📣 Perfis de notícia", NEWS_WATCHLIST_PATH),
]

# X documents no limit for its web search, but its search API caps a query
# at 512 characters; each link stays under that, so a long account list is
# split across buttons instead.
MAX_QUERY_CHARS = 450
MAX_WATCHLIST_BUTTONS = 4

_HANDLE = re.compile(r"^[A-Za-z0-9_]{1,15}$")

# Search terms per indicator, matched against the indicator name the
# collectors pass to deliver_draft (case-insensitive). The first match wins,
# so the more specific patterns come first: IPCA-15 before IPCA, IBC-Br
# before PIB, interest rates before credit. Multi-word terms are grouped in
# parentheses because X's OR binds tighter than the implicit AND.
_SEARCH_TERMS: list[tuple[str, list[str]]] = [
    (r"IPCA-15|Amplo 15", ['"IPCA-15"', '"IPCA 15"']),
    (r"IPCA|Consumidor Amplo", ["IPCA"]),
    (r"IGP-M", ['"IGP-M"']),
    (r"IGP-DI", ['"IGP-DI"']),
    (r"Preços ao Produtor", ['"preços ao produtor"', "(IPP IBGE)"]),
    (r"Comércio", ['"vendas no varejo"', "(varejo IBGE)"]),
    (r"Serviços", ['"volume de serviços"', '"setor de serviços"']),
    (r"Industrial|Produção Física", ['"produção industrial"']),
    (r"IBC-Br", ['"IBC-Br"']),
    (r"PIB", ["PIB"]),
    (r"fiscais|Primário", ['"resultado primário"', '"dívida bruta"', '"contas públicas"']),
    (r"Balanço de Pagamentos|Transações correntes", ['"transações correntes"', '"balanço de pagamentos"']),
    (r"Investimentos diretos", ['"investimento direto"', '"investimentos diretos"']),
    (r"Agregados Monetários|\bM2\b", ['"agregados monetários"', '"meios de pagamento"']),
    (r"Juros", ['"spread bancário"', '"juros do crédito"', '"taxa média de juros"']),
    (r"Crédito", ['"saldo de crédito"', '"estoque de crédito"', '"concessões de crédito"']),
    (r"diesel", ["(diesel defasagem)", "(diesel Abicom)"]),
    (r"gasolina", ["(gasolina defasagem)", "(gasolina Abicom)"]),
    (r"celular", ['"roubo de celular"', '"roubos de celular"', '"furto de celular"']),
    (r"roubos", ["(roubos SSP)", '(roubos "São Paulo")']),
]


def search_terms(indicator: str) -> list[str]:
    """X search terms for an indicator; falls back to its quoted name."""
    for pattern, terms in _SEARCH_TERMS:
        if re.search(pattern, indicator, flags=re.IGNORECASE):
            return terms
    name = indicator.split(":")[-1].strip().replace('"', "")
    return [f'"{name}"']


def x_search_url(query: str, *, latest: bool) -> str:
    """X search link: latest posts first, or X's "top" ranking."""
    return f"{X_SEARCH_URL}?q={quote(query, safe='')}&f={'live' if latest else 'top'}"


def load_watchlist(path: Path = WATCHLIST_PATH) -> list[str]:
    """
    Handles from the watchlist file: one per line, with or without "@";
    blank lines and "#" comments are ignored, invalid handles are skipped.
    """
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []

    handles: list[str] = []
    for line in lines:
        handle = line.split("#", 1)[0].strip().lstrip("@")
        if not handle:
            continue
        if not _HANDLE.match(handle):
            logger.warning("Ignoring invalid X handle in %s: %r", path.name, handle)
            continue
        if handle.lower() not in (h.lower() for h in handles):
            handles.append(handle)
    return handles


def _chunks(handles: list[str], budget: int) -> list[list[str]]:
    """Split handles so that "(from:a OR from:b ...)" fits in `budget` chars."""
    chunks: list[list[str]] = []
    current: list[str] = []
    for handle in handles:
        candidate = current + [handle]
        if current and len(_from_clause(candidate)) > budget:
            chunks.append(current)
            candidate = [handle]
        current = candidate
    if current:
        chunks.append(current)
    return chunks


def _from_clause(handles: Iterable[str]) -> str:
    return "(" + " OR ".join(f"from:{h}" for h in handles) + ")"


def engagement_rows(
    indicator: str,
    date: str,
    watchlists: Optional[Sequence[tuple[str, list[str]]]] = None,
) -> list[list[dict]]:
    """
    Inline keyboard rows with X search links for a draft.

    Args:
        indicator:  Indicator name, as passed to deliver_draft.
        date:       The draft's date (YYYY-MM-DD): only posts since then.
        watchlists: (button label, handles) per account list; defaults to
                    the files in WATCHLISTS. Each list gets its own rows.
    """
    terms = search_terms(indicator)
    topic = terms[0] if len(terms) == 1 else "(" + " OR ".join(terms) + ")"
    base = f"{topic} since:{date}"

    rows = [[{"text": "🔥 Repercussão hoje", "url": x_search_url(f"{base} lang:pt -filter:replies", latest=False)}]]

    if watchlists is None:
        watchlists = [(label, load_watchlist(path)) for label, path in WATCHLISTS]

    for label, handles in watchlists:
        chunks = _chunks(handles, MAX_QUERY_CHARS - len(base) - 1)
        if len(chunks) > MAX_WATCHLIST_BUTTONS:
            logger.warning(
                "List %r too long: searching only the first %d groups of accounts.", label, MAX_WATCHLIST_BUTTONS
            )
            chunks = chunks[:MAX_WATCHLIST_BUTTONS]

        buttons = [
            {
                "text": label + (f" {i}/{len(chunks)}" if len(chunks) > 1 else ""),
                "url": x_search_url(f"{base} {_from_clause(chunk)}", latest=True),
            }
            for i, chunk in enumerate(chunks, start=1)
        ]
        rows.extend(buttons[i:i + 2] for i in range(0, len(buttons), 2))
    return rows


def search_rows(reply_markup: Optional[dict]) -> list[list[dict]]:
    """The X search rows of an existing keyboard (kept after "✅ Postei")."""
    rows = (reply_markup or {}).get("inline_keyboard") or []
    return [
        row for row in rows
        if row and all(str(button.get("url", "")).startswith(X_SEARCH_URL) for button in row)
    ]
