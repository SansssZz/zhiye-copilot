import json
from pathlib import Path

from corpus import cases

if __name__ == "__main__":
    scores = json.loads(Path("versions/retrieval.json").read_text())
    Path("site/samples.js").write_text(
        "const policies="
        + json.dumps([row[:2] for row in cases], ensure_ascii=False)
        + ";const ranking="
        + json.dumps(scores, ensure_ascii=False)
        + ";"
    )
