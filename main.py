#!/usr/bin/env python3
"""Entrypoint sandbox make.fun: salin PREDICTED.json ke /output/PREDICTED.json."""
import os
import shutil


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    for candidate in ("/bot/PREDICTED.json", os.path.join(here, "PREDICTED.json"),
                      "PREDICTED.json"):
        if os.path.exists(candidate):
            os.makedirs("/output", exist_ok=True)
            shutil.copyfile(candidate, "/output/PREDICTED.json")
            return
    raise SystemExit("PREDICTED.json tidak ditemukan")


if __name__ == "__main__":
    main()
