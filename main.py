#!/usr/bin/env python3
"""Entrypoint sandbox make.fun: salin PREDICTED.json ke /output/PREDICTED.json.

Perbaikan kecil: kandidat divalidasi sebagai JSON bind yang lengkap
(handle/order/receipt dengan client_order_id yang cocok antara order dan
receipt) sebelum disalin, dan salinan di /output diverifikasi ulang agar
file korup/terpotong tidak lolos diam-diam ke pemeriksa sandbox.
"""
import json
import os
import shutil


def _valid_bind(path):
    """True bila path berisi bind PREDICTED.json yang utuh dan konsisten."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return False
    if not isinstance(data, dict) or not data.get("handle"):
        return False
    order, receipt = data.get("order"), data.get("receipt")
    if not isinstance(order, dict) or not isinstance(receipt, dict):
        return False
    client_id = order.get("client_order_id")
    return bool(client_id) and receipt.get("client_order_id") == client_id \
        and bool(receipt.get("order_id")) and bool(receipt.get("signature"))


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = ("/bot/PREDICTED.json",
                  os.path.join(here, "PREDICTED.json"),
                  "PREDICTED.json")
    for candidate in candidates:
        if os.path.isfile(candidate) and _valid_bind(candidate):
            os.makedirs("/output", exist_ok=True)
            shutil.copyfile(candidate, "/output/PREDICTED.json")
            if not _valid_bind("/output/PREDICTED.json"):
                raise SystemExit("salinan /output/PREDICTED.json tidak valid")
            return
    raise SystemExit(
        "PREDICTED.json valid tidak ditemukan di: " + ", ".join(candidates))


if __name__ == "__main__":
    main()
