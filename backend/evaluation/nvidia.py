"""Local NVIDIA prototype benchmark using a fixed example."""

import argparse
import getpass
import os
import time

import httpx

from app.tools.evidence import check_draft, collect, source_block

MODEL = "nvidia/nemotron-3.5-lightning-30b-a3b"
URL = "https://integrate.api.nvidia.com/v1/chat/completions"


def benchmark(client, key, model):
    sources = collect(
        [
            {"href": "https://example.org/route-a", "body": "The amber route covers 7 km."},
            {"href": "https://example.org/route-b", "body": "The blue route covers 12 km."},
        ]
    )
    prompt = source_block(sources) + (
        "\nWhich route is shorter? Give both distances on one line, "
        "citing both sources with [S1] and [S2]. No URLs."
    )
    start = time.monotonic()
    response = client.post(
        URL,
        headers={"Authorization": "Bearer " + key},
        json={
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": 512,
            "stream": False,
        },
    )
    elapsed = round(time.monotonic() - start, 2)
    if response.status_code != 200:
        raise RuntimeError(f"NVIDIA HTTP {response.status_code} after {elapsed}s")
    draft = response.json()["choices"][0]["message"]["content"]
    if not isinstance(draft, str) or not draft.strip():
        raise ValueError("Empty response")
    _, issues, cited = check_draft(draft, sources)
    return {
        "model": model,
        "seconds": elapsed,
        "citation_checks_passed": not issues and cited == ["S1", "S2"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default=MODEL)
    args = parser.parse_args()
    key = (os.getenv("NVIDIA_API_KEY") or getpass.getpass("NVIDIA API key (hidden): ")).strip()
    if not key:
        raise SystemExit("No key supplied.")
    try:
        with httpx.Client(timeout=45) as client:
            print(benchmark(client, key, args.model))
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from None
    except (ValueError, httpx.HTTPError, KeyError, IndexError, TypeError):
        raise SystemExit("NVIDIA request failed or returned invalid output.") from None


if __name__ == "__main__":
    main()
