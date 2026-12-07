"""Point the Power BI DataRoot parameter at this clone's generated files.

Power Query needs an absolute folder path, so the committed
``expressions.tmdl`` holds a placeholder. Run this once after cloning (and
after ``uv run ecomm-rfm all``), then open the report and select Refresh now:

    uv run python scripts/set_data_root.py
    uv run python scripts/set_data_root.py --path D:\\elsewhere\\data\\output
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
EXPRESSIONS = (PROJECT / "powerbi" / "MongoDBRFM.SemanticModel" / "definition"
               / "expressions.tmdl")
PLACEHOLDER = r"C:\path\to\mongodb-rfm-analysis\data\output"


def set_data_root(path: str) -> None:
    text = EXPRESSIONS.read_text(encoding="utf-8")
    head = text.split("\n", 1)
    if not head[0].startswith("expression DataRoot = "):
        raise SystemExit(f"Unexpected first line in {EXPRESSIONS}")
    if '"' in path:
        raise SystemExit("The path must not contain double quotes.")
    line = (f'expression DataRoot = "{path}" meta [IsParameterQuery=true, '
            f'List={{"{path}"}}, DefaultValue="{path}", '
            f'IsParameterQueryRequired=true, Type="Text"]')
    EXPRESSIONS.write_text(line + "\n" + head[1], encoding="utf-8", newline="\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--path", help="folder holding the generated CSV/JSON "
                        "files (default: this clone's data/output)")
    parser.add_argument("--placeholder", action="store_true",
                        help="reset to the placeholder path used in git")
    args = parser.parse_args()
    if args.placeholder:
        path = PLACEHOLDER
    else:
        path = args.path or str(PROJECT / "data" / "output")
        path = re.sub(r"[\\/]+$", "", str(Path(path).resolve()))
    set_data_root(path)
    print(f"DataRoot = {path}")


if __name__ == "__main__":
    main()
