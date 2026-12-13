from __future__ import annotations

from kurumi.core.bot import KurumiBot
from kurumi.core.config import load_settings
from kurumi.core.logging import setup_logging


def main() -> None:
    settings = load_settings()
    setup_logging(settings.log_level)
    bot = KurumiBot(settings)
    bot.run(settings.discord_token, log_handler=None)


if __name__ == "__main__":
    main()
