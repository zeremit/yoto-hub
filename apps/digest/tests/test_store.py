import pytest

from digest.store import ConfigStore


def test_store_merges_sqlite_overrides_preserving_env_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "secret-gem-key")
    yaml_path = tmp_path / "digest.yaml"
    yaml_path.write_text(
        """
child:
  name: Тима
llm:
  provider: gemini
  gemini:
    api_key: ${GEMINI_API_KEY}
    model: gemini-3.8-flash
    thinking_level: low
    timeout: 45
schedule:
  weekly:
    mon:
      - time: "08:30"
        title: садик
    fri: []
""",
        encoding="utf-8",
    )

    store = ConfigStore(yaml_path, tmp_path / "digest.db")
    assert store.db_version() == 0
    cfg0 = store.load()
    assert cfg0["llm"]["gemini"]["model"] == "gemini-3.8-flash"
    assert cfg0["llm"]["gemini"]["api_key"] == "secret-gem-key"

    # Save llm overrides (even if api_key was accidentally included, it is stripped)
    v1 = store.save_section("llm", {"gemini": {
        "api_key": "should-not-persist",
        "model": "gemini-3.5-flash-lite",
        "thinking_level": "minimal",
    }})
    assert v1 == 1
    assert "api_key" not in store.overrides()["llm"]["gemini"]

    cfg1 = store.load()
    assert cfg1["llm"]["gemini"]["model"] == "gemini-3.5-flash-lite"
    assert cfg1["llm"]["gemini"]["thinking_level"] == "minimal"
    assert cfg1["llm"]["gemini"]["timeout"] == 45  # preserved from YAML
    assert cfg1["llm"]["gemini"]["api_key"] == "secret-gem-key"  # preserved from env

    # Replacing schedule section supports deleting items/days
    v2 = store.save_section("schedule", {"weekly": {"mon": [{"time": "18:00", "title": "шахматы"}]}})
    assert v2 == 2
    assert store.load()["schedule"] == {"weekly": {"mon": [{"time": "18:00", "title": "шахматы"}]}}

    # Reset single section restores YAML defaults and bumps version
    v3 = store.reset_section("llm")
    assert v3 == 3
    assert store.load()["llm"]["gemini"]["model"] == "gemini-3.8-flash"

    tables = {t["name"]: t for t in store.dump_tables()}
    assert set(tables) == {"config_overrides", "store_meta"}
    assert any(r[0] == "schedule" for r in tables["config_overrides"]["rows"])

    with pytest.raises(ValueError):
        store.save_section("child", {"name": "hack"})
