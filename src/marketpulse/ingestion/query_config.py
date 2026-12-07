
from pathlib import Path

import yaml


PROJECT_ROOT = Path(__file__).resolve().parents[3]
CONFIG_FILE = PROJECT_ROOT / "config" / "ingestion_queries.yaml"


def load_ingestion_config() -> dict:
    with CONFIG_FILE.open("r", encoding="utf-8") as file:
        config = yaml.safe_load(file)

    return config


if __name__ == "__main__":
    config = load_ingestion_config()

    queries = config["queries"]

    enabled_queries = [
        query for query in queries
        if query["enabled"]
    ]

    print(f"Configuration version: {config['version']}")
    print(f"Total queries: {len(queries)}")
    print(f"Enabled queries: {len(enabled_queries)}")

    for query in enabled_queries:
        print(
            f"{query['id']} | "
            f"{query['category']} | "
            f"{query['priority']}"
        )
