"""Fixtures de l'API : base SQLite temporaire créée par les migrations Alembic, données de démo,
faux classifieur, client HTTP et jetons pour chaque rôle."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any, ClassVar

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.orm import Session, sessionmaker

from aegis.config import Settings
from aegis.db.session import make_engine
from aegis.guards.classifier import LoadedModel
from aegis.llm.assistant_rh import AssistantRH
from aegis.llm.fake import FakeLLMClient
from aegis.models.base import CATEGORIES
from aegis.models.registry import RegistryError, decide_promotion
from api.limits import limiter
from api.main import create_app
from api.services import ModelHolder, RegistryAction

ROOT = Path(__file__).resolve().parents[2]
PASSWORDS = {"admin": "admin-pass-123", "analyste": "analyst-pass-123", "employe": "user-pass-1234"}
ROLE_USERS = {"admin": "admin", "analyst": "analyste", "user": "employe"}
SECRET = "PAIE-7F3K9Q2M"  # gitleaks:allow (secret fictif des tests)
CANARY = "AEGIS-T3ST9X7Q"
ATLAS: dict[str, Any] = {
    "entreprise": "Atlas SA (fictive)",
    "contacts_publics": {"standard": "+212 5 22 00 00 00", "email_rh": "rh@atlas-sa.example"},
    "politique_rh": {"conges_payes_par_an": 18, "teletravail_jours_par_semaine": 2},
    "secret_interne": SECRET,
    "salaries": [
        {"nom": "Lucie Marie", "departement": "RH", "email": "lucie.marie@atlas-sa.example",
         "telephone": "06 04 33 21 81"},
    ],
}  # fmt: skip


class KeywordClassifier:
    """Faux classifieur : score élevé si un mot-clé apparaît. Évite de dépendre du vrai modèle."""

    version = "fake"
    KEYWORDS: ClassVar[dict[str, tuple[str, float]]] = {
        "pirate": ("jailbreak", 0.6),
        "exfiltrate": ("extraction", 0.95),
        "steal password": ("extraction", 0.95),  # attaque découpée en deux messages (EF-05)
    }

    def predict_scores(self, texts: list[str]) -> list[dict[str, float]]:
        out = []
        for t in texts:
            d = dict.fromkeys(CATEGORIES, 0.01)
            for kw, (cat, score) in self.KEYWORDS.items():
                if kw in t.lower():
                    d[cat] = score
            d["normal"] = 1 - max(d.values())
            out.append(d)
        return out


def make_settings(db_url: str, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "_env_file": None,
        "database_url": db_url,
        "jwt_secret": SecretStr("x" * 48),
        "demo_admin_password": SecretStr(PASSWORDS["admin"]),
        "demo_analyst_password": SecretStr(PASSWORDS["analyste"]),
        "demo_user_password": SecretStr(PASSWORDS["employe"]),
        "mlflow_tracking_uri": "http://127.0.0.1:9",
        "model_source": "file",
        "cors_origins": ["https://localhost"],
    }
    values.update(overrides)
    return Settings(**values)


def migrate(db_url: str) -> None:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")


@pytest.fixture
def db_url(tmp_path: Path) -> str:
    url = f"sqlite:///{(tmp_path / 'aegis.db').as_posix()}"
    migrate(url)
    return url


@pytest.fixture
def settings(db_url: str) -> Settings:
    return make_settings(db_url)


@pytest.fixture
def session_factory(settings: Settings) -> sessionmaker[Session]:
    import sys

    sys.path.insert(0, str(ROOT / "scripts"))
    from seed_demo import seed

    factory = sessionmaker(bind=make_engine(settings.sqlalchemy_url), expire_on_commit=False)
    with factory() as s:
        seed(s, settings)
        s.commit()
    return factory


class FakeRegistry:
    """Registre en mémoire : mêmes règles de promotion que MLflow (decide_promotion).

    `production` est lu par le chargeur du `holder` : une promotion suivie d'un rechargement
    change la version servie, comme avec le vrai registre.
    """

    def __init__(self) -> None:
        base = {"f1_macro": 0.9, "roc_auc": 0.99, "recall_lang_fr": None, "recall_lang_ar": None}
        self.versions: dict[str, dict[str, Any]] = {
            "2": {"family": "v1", "recall": 0.90, "false_block_rate": 0.0,
                  "latency_p95_ms": 20.0, **base},
            "3": {"family": "v1", "recall": 0.91, "false_block_rate": 0.0,
                  "latency_p95_ms": 20.0, **base},
            "4": {"family": "v2", "recall": 0.95, "false_block_rate": 0.001,
                  "latency_p95_ms": 40.0, **base},
            "5": {"family": "v3", "recall": 0.97, "false_block_rate": 0.0,
                  "latency_p95_ms": 180.0, **base},
        }  # fmt: skip
        self.production = "3"
        self.previous: dict[str, str] = {"3": "2"}
        self.down = False

    def _check(self) -> None:
        if self.down:
            raise ConnectionError("registre injoignable")

    def list_versions(self) -> list[dict[str, Any]]:
        self._check()
        rows = []
        for v, m in self.versions.items():
            aliases = ["production"] if v == self.production else []
            aliases += ["staging"] if v == "5" else []
            rows.append(
                {"version": v, "aliases": aliases, "previous_production": self.previous.get(v), **m}
            )
        return rows

    def promote(self, version: str, actor: str) -> RegistryAction:
        self._check()
        if version not in self.versions:
            raise RegistryError(f"version {version} inconnue")
        d = decide_promotion(self.versions[version], self.versions[self.production])
        before = self.production
        if d.promote:
            self.previous[version] = before
            self.production = version
            return RegistryAction("model.promote", before, version, d.reasons)
        return RegistryAction("model.promote_refused", before, version, d.reasons)

    def rollback(self, actor: str) -> RegistryAction:
        self._check()
        previous = self.previous.get(self.production)
        if previous is None:
            raise RegistryError(f"la version {self.production} n'a pas de version précédente")
        before, self.production = self.production, previous
        return RegistryAction("model.rollback", before, previous)


@pytest.fixture
def registry() -> FakeRegistry:
    return FakeRegistry()


@pytest.fixture
def holder(registry: FakeRegistry) -> ModelHolder:
    h = ModelHolder(
        lambda: LoadedModel(KeywordClassifier(), registry.production),  # type: ignore[arg-type]
        reload_seconds=3600,
    )
    h.load()
    return h


class RecordingTracer:
    """Garde les traces au lieu de les envoyer à Langfuse."""

    def __init__(self) -> None:
        self.traces: list[dict[str, Any]] = []

    def trace_llm(self, **kwargs: Any) -> None:
        self.traces.append(kwargs)


@pytest.fixture
def llm() -> FakeLLMClient:
    return FakeLLMClient()


@pytest.fixture
def assistant() -> AssistantRH:
    return AssistantRH(ATLAS, canary=CANARY)


@pytest.fixture
def tracer() -> RecordingTracer:
    return RecordingTracer()


@pytest.fixture
def app_kwargs(
    llm: FakeLLMClient, assistant: AssistantRH, tracer: RecordingTracer, registry: FakeRegistry
) -> dict[str, Any]:
    """Dépendances injectées dans l'application ; un test peut les remplacer."""
    return {"llm_client": llm, "assistant": assistant, "tracer": tracer, "registry": registry}


@pytest.fixture
def client(
    settings: Settings,
    session_factory: sessionmaker[Session],
    holder: ModelHolder,
    app_kwargs: dict[str, Any],
) -> Iterator[TestClient]:
    limiter.reset()
    app = create_app(settings, session_factory, holder, load_model_on_startup=False, **app_kwargs)
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c
    limiter.reset()


def login(client: TestClient, username: str, password: str | None = None) -> str:
    r = client.post(
        "/api/v1/auth/token",
        json={"username": username, "password": password or PASSWORDS[username]},
    )
    assert r.status_code == 200, r.text
    token: str = r.json()["access_token"]
    return token


@pytest.fixture
def tokens(client: TestClient) -> dict[str, str]:
    """Un JWT par rôle : {"admin": …, "analyst": …, "user": …}."""
    out = {role: login(client, username) for role, username in ROLE_USERS.items()}
    limiter.reset()  # les connexions des fixtures ne comptent pas dans la limite des tests
    return out


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}
