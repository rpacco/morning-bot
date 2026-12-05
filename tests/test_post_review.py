from utils.post_review import X_FREE_LIMIT, review_post_text, x_weighted_length


def test_clean_text_passes():
    text = (
        "## Inflação: IPCA-15, referência 03-2026:\n\n"
        "📈 Alta de 3.90% em 12 meses.\n📈 Alta de 0.44% mensal.\n\n"
        "Fonte: IBGE @ibgecomunica"
    )
    review = review_post_text(text)
    assert review.ok
    assert review.warnings == []


def test_nan_from_pandas_is_an_error():
    # Same shape as the post published on 2026-03-30.
    text = "📊 Créditos do Sistema Financeiro\n\nValor Total: nan Bi\nLivre: NaN Bi"
    review = review_post_text(text)
    assert not review.ok
    assert '"nan"' in review.errors[0]


def test_none_inf_and_placeholders_are_errors():
    review = review_post_text("Saldo: None | Juros: inf% | Ref: {referencia}")
    assert not review.ok
    joined = " ".join(review.errors)
    assert '"none"' in joined and '"inf"' in joined
    assert "{referencia}" in joined


def test_words_containing_bad_tokens_are_not_flagged():
    review = review_post_text("Inflação e financiamento seguem em alta; nenhum dado novo.")
    assert review.ok


def test_long_text_is_only_a_warning():
    review = review_post_text("a" * (X_FREE_LIMIT + 1))
    assert review.ok
    assert review.warnings


def test_empty_text_is_an_error():
    assert not review_post_text("   ").ok


def test_weighted_length_counts_emoji_as_two():
    assert x_weighted_length("abc") == 3
    assert x_weighted_length("📈") == 2
    assert x_weighted_length("ção") == 3
