"""Pool kept claims from two judgment sheets into ONE shuffled sheet with the version hidden, for blind judging.

    python evaluation/blind_pool.py pool  synthesis_judgments_test.json synthesis_judgments_test_v3.json   # writes the blind sheet + key
    python evaluation/blind_pool.py score                                                                 # after judging: per-version results

The judge fills in `judgment` (supported / partly / unsupported) and `note` in synthesis_blind_test.json without opening
synthesis_blind_key.json. Identical claim texts from both versions appear once and the judgment counts for both.
"""

import json
import random
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
BLIND, KEY = HERE / "synthesis_blind_test.json", HERE / "synthesis_blind_key.json"


def pool(sheet_a: str, sheet_b: str, seed: int = 20261228) -> None:
    rows, key = {}, {}
    for version, name in (("A", sheet_a), ("B", sheet_b)):
        for case, entry in json.loads((HERE / name).read_text(encoding="utf-8")).items():
            if case.startswith("_"):
                continue
            for claim in entry["claims"]:
                ident = f"{case}|{claim['text']}"
                rows.setdefault(ident, {"case": case, "question": entry["question"], "text": claim["text"], "kind": claim["kind"],
                                        "citations": claim["citations"], "judgment": None, "note": ""})
                key.setdefault(ident, []).append(version)
    items = list(rows.items())
    random.Random(seed).shuffle(items)
    blind = {f"x{n:03d}": row for n, (_, row) in enumerate(items, 1)}
    BLIND.write_text(json.dumps(blind, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    KEY.write_text(json.dumps({"versions": {"A": sheet_a, "B": sheet_b},
                               "claims": {bid: key[ident] for bid, (ident, _) in zip(blind, items)}}, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {len(blind)} claims to {BLIND.name}; key in {KEY.name}")


def score() -> None:
    blind = json.loads(BLIND.read_text(encoding="utf-8"))
    key = json.loads(KEY.read_text(encoding="utf-8"))
    for version, name in key["versions"].items():
        judged = [blind[bid]["judgment"] for bid, versions in key["claims"].items() if version in versions]
        counts = Counter(judged)
        print(f"{version} ({name}): {len(judged)} claims | " + ", ".join(f"{j} {counts.get(j, 0)}" for j in ("supported", "partly", "unsupported", None)))


if __name__ == "__main__":
    if sys.argv[1] == "pool":
        pool(sys.argv[2], sys.argv[3])
    else:
        score()
