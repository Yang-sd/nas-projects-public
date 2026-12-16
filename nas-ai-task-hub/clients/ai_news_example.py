#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "python"))

from ai_hub import AiHubClient, ApiError


class ArticleTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.ignored_depth = 0
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, _attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "noscript"}:
            self.ignored_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "noscript"} and self.ignored_depth:
            self.ignored_depth -= 1

    def handle_data(self, data: str) -> None:
        if not self.ignored_depth:
            self.parts.append(data)

    def text(self) -> str:
        joined = " ".join(self.parts)
        return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]+", " ", joined)


def clean_article(raw: str) -> str:
    parser = ArticleTextExtractor()
    parser.feed(raw)
    return re.sub(r"\s+", " ", parser.text()).strip()


def main() -> int:
    parser = argparse.ArgumentParser(description="Reference AI News integration")
    parser.add_argument("input", type=Path, help="JSONL with id and content fields")
    parser.add_argument("output", type=Path)
    parser.add_argument("--base-url", default="http://nas-ai-task-gateway:8080")
    parser.add_argument("--token-file", default="/run/secrets/ai_hub_token")
    args = parser.parse_args()

    client = AiHubClient.from_token_files(
        args.base_url, args.token_file, client_id="ai-news-reference"
    )
    results = []
    for line in args.input.read_text(encoding="utf-8").splitlines():
        article = json.loads(line)
        clean = clean_article(str(article.get("content", "")))
        record = {**article, "cleanContent": clean}
        try:
            record["summary"] = client.simple_task("news_summary", clean)["result"]
            record["classification"] = client.simple_task(
                "news_classification", clean
            )["result"]
            record["aiStatus"] = "completed"
        except (ApiError, OSError, ValueError) as error:
            record["aiStatus"] = "deferred"
            record["aiError"] = type(error).__name__
        results.append(record)
    args.output.write_text(
        "\n".join(json.dumps(item, ensure_ascii=False) for item in results) + "\n",
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
