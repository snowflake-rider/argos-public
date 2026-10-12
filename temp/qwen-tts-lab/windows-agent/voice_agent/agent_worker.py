"""Bound the agent's lifetime independently of the HTTP server and GPU workers."""
import argparse
import json
import os
from pathlib import Path

from .agent import run_agent


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    request = json.loads(args.input.read_text())
    result = run_agent(
        request["text"], request["latitude"], request["longitude"],
        ollama_url=os.environ["OLLAMA_URL"], model=os.environ["OLLAMA_MODEL"],
    )
    args.output.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
