"""T-CFG: 設定の読み込みと検証"""
import pytest

from kabu_reorder.config import Config, ConfigError, from_env, load_env_file


def test_cfg_01_defaults_point_to_test_port():
    cfg = from_env({"KABU_API_PASSWORD": "pw"}, env_file="")
    assert cfg.env == "test"
    assert cfg.base_url == "http://localhost:18081/kabusapi"
    assert cfg.expire_rec_types == frozenset({3})
    assert cfg.allow_market is False


def test_cfg_02_prod_port_and_overrides():
    cfg = from_env({"KABU_API_PASSWORD": "pw", "KABU_ENV": "prod",
                    "KABU_EXPIRE_REC_TYPES": "3,7", "KABU_ALLOW_MARKET": "1"}, env_file="")
    assert cfg.base_url == "http://localhost:18080/kabusapi"
    assert cfg.expire_rec_types == frozenset({3, 7})
    assert cfg.allow_market is True


def test_cfg_03_missing_password_is_error():
    with pytest.raises(ConfigError):
        from_env({}, env_file="")


@pytest.mark.parametrize("key,value", [
    ("KABU_ENV", "live"),
    ("KABU_CASH_BUY_FUND_TYPE", "ZZ"),
    ("KABU_MAX_ORDERS_PER_RUN", "0"),
    ("KABU_MAX_ORDERS_PER_RUN", "abc"),
    ("KABU_NEW_EXPIRE_DAY", "123"),
    ("KABU_ALLOW_MARKET", "maybe"),
])
def test_cfg_04_invalid_values_are_rejected(key, value):
    with pytest.raises(ConfigError):
        from_env({"KABU_API_PASSWORD": "pw", key: value}, env_file="")


def test_cfg_05_env_file_is_read_and_environment_wins(tmp_path):
    f = tmp_path / ".env"
    f.write_text("# comment\nKABU_API_PASSWORD='filepw'\nKABU_ENV=prod\n", encoding="utf-8")
    assert load_env_file(str(f)) == {"KABU_API_PASSWORD": "filepw", "KABU_ENV": "prod"}
    cfg = from_env({"KABU_ENV": "test"}, env_file=str(f))
    assert cfg.api_password == "filepw"
    assert cfg.env == "test"


def test_cfg_06_passwords_not_in_repr():
    cfg = Config(api_password="secret-api", order_password="secret-order")
    assert "secret-api" not in repr(cfg)
    assert "secret-order" not in repr(cfg)
