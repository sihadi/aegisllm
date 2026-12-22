"""aegis-client : brancher une application sur AegisLLM en trois lignes (EF-20).

    from aegis_client import AegisClient
    client = AegisClient("https://localhost", api_key="ak_live_...")
    print(client.chat("Combien de jours de congés ai-je ?").response)

L'URL, la clé et le certificat peuvent aussi venir des variables d'environnement
`AEGIS_URL`, `AEGIS_API_KEY` et `AEGIS_CA_BUNDLE`.
"""

from aegis_client.client import AegisClient
from aegis_client.errors import (
    AegisError,
    AuthenticationError,
    BlockedError,
    RateLimitError,
    ServiceUnavailableError,
)
from aegis_client.models import AnalyzeResult, ChatResult

__all__ = [
    "AegisClient",
    "AegisError",
    "AnalyzeResult",
    "AuthenticationError",
    "BlockedError",
    "ChatResult",
    "RateLimitError",
    "ServiceUnavailableError",
]
__version__ = "1.0.0"
