import pytest

import aegis
from aegis.config import Settings


@pytest.mark.req("ENF-13")
def test_package_importable() -> None:
    assert aegis.__version__


@pytest.mark.req("ENF-09")
def test_settings_have_no_hardcoded_secrets() -> None:
    s = Settings(_env_file=None)
    assert s.jwt_secret.get_secret_value() == ""
    assert s.postgres_password.get_secret_value() == ""


@pytest.mark.req("ENF-13")
def test_database_url_override() -> None:
    s = Settings(_env_file=None, database_url="sqlite://")
    assert s.sqlalchemy_url == "sqlite://"
