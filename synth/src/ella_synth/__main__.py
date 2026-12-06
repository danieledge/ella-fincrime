from __future__ import annotations

import argparse

from .generate import generate


def main() -> None:
    p = argparse.ArgumentParser(description="Generate the synthetic world.")
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--out", default="data/synth")
    a = p.parse_args()
    w = generate(a.out, a.seed)
    print(f"wrote {len(w.alert_ids)} alerts to {w.out_dir}")


if __name__ == "__main__":
    main()
