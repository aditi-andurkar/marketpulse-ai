
import logging
import time
from datetime import datetime, timezone
from urllib.parse import (
    parse_qsl,
    urlencode,
    urlsplit,
    urlunsplit,
)

import requests

from marketpulse.ingestion.query_config import load_ingestion_config


GDELT_API_URL = "https://api.gdeltproject.org/api/v2/doc/doc"

REQUEST_TIMEOUT = 30
REQUEST_DELAY_SECONDS = 6

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)

logger = logging.getLogger(__name__)


def canonicalize_url(url: str) -> str:
    """
    Normalize URLs to help identify duplicate articles.
    """

    if not url:
        return ""

    parts = urlsplit(url.strip())

    # Remove common tracking parameters.
    tracking_prefixes = ("utm_",)
    tracking_parameters = {
        "fbclid",
        "gclid",
        "mc_cid",
        "mc_eid",
    }

    query_parameters = [
        (key, value)
        for key, value in parse_qsl(parts.query)
        if key.lower() not in tracking_parameters
        and not key.lower().startswith(tracking_prefixes)
    ]

    normalized_query = urlencode(query_parameters)

    return urlunsplit((
        parts.scheme.lower(),
        parts.netloc.lower(),
        parts.path.rstrip("/"),
        normalized_query,
        "",  # Remove URL fragment.
    ))


def normalize_article(
    article: dict,
    query_config: dict,
) -> dict:
    """
    Convert a GDELT article into our standard article format.
    """

    published_at = article.get("seendate")

    return {
        "title": article.get("title"),
        "url": canonicalize_url(article.get("url", "")),
        "published_at": published_at,
        "source": article.get("domain"),
        "language": article.get("language"),
        "source_country": article.get("sourcecountry"),

        "query_ids": [query_config["id"]],
        "categories": [query_config["category"]],
        "related_assets": query_config.get("related_assets", []),

        "ingested_at": datetime.now(timezone.utc).isoformat(),

        # Preserve the original GDELT response for auditing.
        "raw_payload": article,
    }


def fetch_query(
    session: requests.Session,
    query_config: dict,
) -> list[dict]:
    """
    Fetch articles for one configured ingestion query.
    """

    query_id = query_config["id"]

    params = {
        "query": " ".join(query_config["search_query"].split()),
        "mode": "ArtList",
        "format": "json",
        "maxrecords": query_config.get("max_records", 50),
        "sort": "DateDesc",
        "timespan": f'{query_config.get("lookback_hours", 24)}h',
    }

    logger.info("Fetching news for query: %s", query_id)

    response = session.get(
        GDELT_API_URL,
        params=params,
        timeout=REQUEST_TIMEOUT,
    )

    if response.status_code == 429:
        logger.error("GDELT response body: %s", response.text[:1000])

    response.raise_for_status()

    data = response.json()

    if not isinstance(data, dict):
        raise ValueError(
            f"Unexpected GDELT response for query: {query_id}"
        )

    articles = data.get("articles", [])

    normalized_articles = [
        normalize_article(article, query_config)
        for article in articles
        if article.get("url")
    ]

    logger.info(
        "Query '%s' returned %d articles",
        query_id,
        len(normalized_articles),
    )

    return normalized_articles


def merge_duplicate(
    existing: dict,
    incoming: dict,
) -> None:
    """
    Merge query metadata when the same article
    is discovered by multiple queries.
    """

    for field in ("query_ids", "categories", "related_assets"):
        existing[field] = list(
            set(existing[field]) | set(incoming[field])
        )


def fetch_all_news() -> list[dict]:
    """
    Execute every enabled ingestion query and
    return globally deduplicated articles.
    """

    config = load_ingestion_config()

    enabled_queries = [
        query
        for query in config["queries"]
        if query.get("enabled", False)
    ]

    logger.info(
        "Starting ingestion. Enabled queries: %d",
        len(enabled_queries),
    )

    collected_articles = {}
    failed_queries = []

    with requests.Session() as session:

        for index, query_config in enumerate(enabled_queries):

            try:
                articles = fetch_query(
                    session,
                    query_config,
                )

                for article in articles:

                    url = article["url"]

                    if url in collected_articles:
                        merge_duplicate(
                            collected_articles[url],
                            article,
                        )
                    else:
                        collected_articles[url] = article

            except (requests.RequestException, ValueError) as exc:
                logger.exception(
                    "Failed to fetch query '%s': %s",
                    query_config["id"],
                    exc,
                )

                failed_queries.append(query_config["id"])

            # Avoid sending requests too rapidly.
            if index < len(enabled_queries) - 1:
                time.sleep(REQUEST_DELAY_SECONDS)

    result = list(collected_articles.values())

    logger.info("----------------------------------")
    logger.info("INGESTION SUMMARY")
    logger.info("Queries configured: %d", len(enabled_queries))
    logger.info("Queries failed: %d", len(failed_queries))
    logger.info("Unique articles collected: %d", len(result))
    logger.info("----------------------------------")

    if failed_queries:
        logger.warning(
            "Failed query IDs: %s",
            ", ".join(failed_queries),
        )

    return result


if __name__ == "__main__":

    articles = fetch_all_news()

    print(f"\nTotal unique articles: {len(articles)}")

    for article in articles[:10]:
        print("\n----------------------------------")
        print(f"Title: {article['title']}")
        print(f"Source: {article['source']}")
        print(f"URL: {article['url']}")
        print(f"Categories: {article['categories']}")
        print(f"Discovered by: {article['query_ids']}")
        print(f"Related assets: {article['related_assets']}")
