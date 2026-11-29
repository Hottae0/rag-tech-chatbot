"""Stage the Lambda ZIP and S3 frontend files without connecting to AWS."""

import argparse
import re
import shutil
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
LAMBDA_FILES = (
    "backend/lambda_function.py", "backend/generation.py",
    "retrieval/bm25_search.py", "retrieval/paper_search.py", "data/papers.jsonl",
)
WEB_FILES = ("index.html", "rag.js", "style.css", "graph-search.html", "app.js", "catalog.json")


def check_api_base(value):
    try:
        url = urlsplit(value)
        if (
            url.scheme != "https" or not url.hostname or url.username is not None
            or url.password is not None or url.query or url.fragment
            or not re.fullmatch(r"https://[a-zA-Z0-9.-]+(?::[0-9]+)?(?:/[a-zA-Z0-9_/-]*)?", value)
        ):
            raise ValueError
        _ = url.port
    except ValueError:
        raise argparse.ArgumentTypeError("use the HTTPS API Gateway Invoke URL including any stage path") from None
    return value.rstrip("/")


def package(directory, api_base):
    directory.mkdir(parents=True, exist_ok=False)
    with ZipFile(directory / "lambda.zip", "w", compression=ZIP_DEFLATED) as package_file:
        for filename in LAMBDA_FILES:
            package_file.write(ROOT / filename, filename)
        package_file.writestr("lambda_function.py", "from backend.lambda_function import lambda_handler\n")

    web = directory / "web"
    web.mkdir()
    for filename in WEB_FILES:
        shutil.copyfile(ROOT / "frontend" / filename, web / filename)
    index = web / "index.html"
    template = index.read_text(encoding="utf-8")
    index.write_text(template.replace('name="techbridge-api-base" content=""',
                                     f'name="techbridge-api-base" content="{api_base}"'), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True, help="a new directory for release files")
    parser.add_argument("--api-base", type=check_api_base, required=True)
    args = parser.parse_args()
    package(args.output_dir, args.api_base)
    print(f"Staged Lambda and frontend files in {args.output_dir}")
