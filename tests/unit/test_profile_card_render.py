from __future__ import annotations

from PIL import Image

from kurumi.ui.cards.profile_card import KurumiProfileCardData, render_profile_card


def test_render_profile_card_produces_valid_png() -> None:
    data = KurumiProfileCardData(
        display_name="Danilo",
        username="daknii",
        title="estrela carmesim",
        bio="construindo a kurumi",
        accent_hex="#D64550",
        level=5,
        xp=120,
        xp_next=475,
        rank_pos=1,
        wallet_coins=1250,
        bank_coins=3000,
        daily_streak=4,
        achievements=["primeiros passos", "rotina diária"],
    )
    buf = render_profile_card(data)
    with Image.open(buf) as img:
        assert img.format == "PNG"
        assert img.size == (900, 470)
