#!/usr/bin/env python3
"""Build the static slipfind web site into --out (default: _site)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile
import zipfile

FONT_PACKAGES = (
    ("atkinson-next", "@fontsource-variable/atkinson-hyperlegible-next"),
    ("atkinson-mono", "@fontsource-variable/atkinson-hyperlegible-mono"),
    ("stix-two-math", "@fontsource/stix-two-math"),
)

LICENCE_FILES = ("index.txt", "pyodide-LICENSE.txt", "python-LICENSE.txt")

_URL_RE = re.compile(r"url\((['\"]?)(?:\./)?files/([^)'\"]+)\1\)")


def _fail(msg: str) -> None:
    print(f"build_site.py error: {msg}", file=sys.stderr)
    raise SystemExit(1)


def _check_out_dir(repo_root: Path, out_dir: Path) -> None:
    """Refuse an output path whose replacement would delete anything but a built site."""
    if out_dir in (repo_root, *repo_root.parents):
        _fail(f"--out {out_dir} contains the project")
    if repo_root in out_dir.parents:
        top = out_dir.relative_to(repo_root).parts[0]
        if top in (".git", ".github", "docs", "node_modules", "scripts", "src", "tests", "web"):
            _fail(f"--out {out_dir} is inside the project's own {top} directory")
    if out_dir.exists() and not out_dir.is_dir():
        _fail(f"--out {out_dir} is not a directory")
    if out_dir.is_dir() and any(out_dir.iterdir()) and not (out_dir / "slipfind.zip").is_file():
        _fail(f"--out {out_dir} is not empty and was not made by this script")


def _copy_web_assets(web_dir: Path, out_dir: Path) -> None:
    if not web_dir.is_dir():
        _fail(f"Missing web directory: {web_dir}")
    for name in LICENCE_FILES:
        if not (web_dir / "licences" / name).is_file():
            _fail(f"Missing licence file: {web_dir / 'licences' / name}")
    for item in sorted(web_dir.iterdir()):
        if item.name == "tests" or item.suffix == ".md":
            continue
        if item.name.startswith("."):
            continue
        dest = out_dir / item.name
        if item.is_dir():
            shutil.copytree(
                item,
                dest,
                ignore=shutil.ignore_patterns("*.md", "tests", "__pycache__"),
            )
        else:
            shutil.copy2(item, dest)


def _build_slipfind_zip(src_pkg_dir: Path, dest_zip: Path) -> None:
    if not src_pkg_dir.is_dir():
        _fail(f"Missing package directory: {src_pkg_dir}")
    py_files = sorted(src_pkg_dir.glob("*.py"))
    if not py_files:
        _fail(f"No Python files found in {src_pkg_dir}")
    names = {p.name for p in py_files}
    for required in ("__init__.py", "api.py", "expr.py", "slips.py", "search.py", "units.py", "worked.py"):
        if required not in names:
            _fail(f"Missing required engine module: {src_pkg_dir / required}")

    with zipfile.ZipFile(dest_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in py_files:
            data = path.read_bytes()
            info = zipfile.ZipInfo(
                filename=f"slipfind/{path.name}",
                date_time=(2026, 1, 1, 0, 0, 0),
            )
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, data)


def _copy_pyodide(node_modules: Path, out_pyodide: Path) -> None:
    pyodide_dir = node_modules / "pyodide"
    if not pyodide_dir.is_dir():
        _fail(f"Missing Pyodide package directory: {pyodide_dir} (run npm ci first)")

    required_exact = ("pyodide.mjs", "python_stdlib.zip", "pyodide-lock.json")
    files_to_copy: list[Path] = []
    for name in required_exact:
        cand = pyodide_dir / name
        if not cand.is_file():
            _fail(f"Missing required Pyodide file: {cand}")
        files_to_copy.append(cand)

    asm_files = sorted(pyodide_dir.glob("pyodide.asm.*"))
    if not asm_files:
        _fail(f"Missing pyodide.asm.* files in {pyodide_dir}")
    asm_names = {p.name for p in asm_files}
    if not any(n.endswith(".wasm") for n in asm_names):
        _fail(f"Missing pyodide.asm.*.wasm in {pyodide_dir}")
    if not any(n.endswith((".js", ".mjs")) for n in asm_names):
        _fail(f"Missing pyodide.asm.*.js in {pyodide_dir}")
    files_to_copy.extend(asm_files)

    out_pyodide.mkdir(parents=True, exist_ok=True)
    for src_file in files_to_copy:
        shutil.copy2(src_file, out_pyodide / src_file.name)


def _copy_fonts(node_modules: Path, out_dir: Path) -> None:
    fonts_root = out_dir / "fonts"
    fonts_root.mkdir(parents=True, exist_ok=True)
    css_chunks: list[str] = []

    for slug, pkg_name in FONT_PACKAGES:
        pkg_dir = node_modules / Path(*pkg_name.split("/"))
        if not pkg_dir.is_dir():
            _fail(f"Missing font package: {pkg_dir} (run npm ci first)")

        css_path = pkg_dir / "index.css"
        if not css_path.is_file():
            _fail(f"Missing CSS entry in font package: {css_path}")

        files_dir = pkg_dir / "files"
        woff2_files = sorted(files_dir.glob("*.woff2")) if files_dir.is_dir() else []
        if not woff2_files:
            _fail(f"No .woff2 files found in {files_dir}")

        license_files = [
            p
            for p in sorted(pkg_dir.iterdir())
            if p.is_file() and p.name.upper().startswith(("LICENSE", "LICENCE", "OFL"))
        ]
        if not license_files:
            _fail(f"No licence file found in font package: {pkg_dir}")

        dest_pkg_dir = fonts_root / slug
        dest_pkg_dir.mkdir(parents=True, exist_ok=True)
        for wf in woff2_files:
            shutil.copy2(wf, dest_pkg_dir / wf.name)
        for lf in license_files:
            shutil.copy2(lf, dest_pkg_dir / lf.name)

        raw_css = css_path.read_text(encoding="utf-8")

        def _rewrite(match: re.Match[str]) -> str:
            filename = match.group(2)
            target = dest_pkg_dir / filename
            if not target.is_file():
                _fail(f"Font CSS {css_path} references missing file {filename}")
            return f"url('./fonts/{slug}/{filename}')"

        rewritten = _URL_RE.sub(_rewrite, raw_css)
        css_chunks.append(f"/* {pkg_name} */\n{rewritten.strip()}\n")

    (out_dir / "fonts.css").write_text("\n".join(css_chunks), encoding="utf-8")


def _precompute_examples(repo_root: Path, examples_src: Path, out_dir: Path) -> None:
    if not examples_src.is_file():
        _fail(f"Missing examples source: {examples_src}")

    src_dir = repo_root / "src"
    if str(src_dir) not in sys.path:
        sys.path.insert(0, str(src_dir))

    from slipfind.api import inspect_formula, solve_json

    raw_examples = json.loads(examples_src.read_text(encoding="utf-8"))
    if not isinstance(raw_examples, list) or not raw_examples:
        _fail("examples.json must be a non-empty list")

    precomputed = []
    for ex in raw_examples:
        inspected = inspect_formula(ex["formula"])
        if not inspected.get("ok"):
            _fail(f"Example {ex.get('id')!r} inspect_formula failed: {inspected}")
        payload = json.dumps(
            {
                "formula": ex["formula"],
                "inputs": ex["inputs"],
                "got": ex["got"],
            }
        )
        result = json.loads(solve_json(payload))
        if not result.get("ok"):
            _fail(f"Example {ex.get('id')!r} solve_json failed: {result}")
        precomputed.append(
            {
                "id": ex["id"],
                "title": ex["title"],
                "formula": ex["formula"],
                "inputs": ex["inputs"],
                "got": ex["got"],
                "inspected": inspected,
                "result": result,
            }
        )

    examples_json_text = json.dumps(precomputed, indent=2, ensure_ascii=False) + "\n"
    (out_dir / "examples.json").write_text(examples_json_text, encoding="utf-8")
    (out_dir / "examples.js").write_text(
        f"export const EXAMPLES = {json.dumps(precomputed, ensure_ascii=False)};\n",
        encoding="utf-8",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the static slipfind web site.")
    parser.add_argument(
        "--out",
        default="_site",
        help="Output directory for the built site (default: _site)",
    )
    args = parser.parse_args(argv)

    repo_root = Path(__file__).resolve().parent.parent
    out_dir = Path(args.out)
    if not out_dir.is_absolute():
        out_dir = repo_root / out_dir

    out_dir = out_dir.resolve()
    _check_out_dir(repo_root, out_dir)

    node_modules = repo_root / "node_modules"
    web_dir = repo_root / "web"

    # Build beside the target and swap at the end, so a failed build keeps the old site.
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".slipfind-site-", dir=out_dir.parent) as tmp:
        stage = Path(tmp) / "site"
        stage.mkdir()
        _copy_web_assets(web_dir, stage)
        _build_slipfind_zip(repo_root / "src" / "slipfind", stage / "slipfind.zip")
        _copy_pyodide(node_modules, stage / "pyodide")
        _copy_fonts(node_modules, stage)
        _precompute_examples(repo_root, web_dir / "examples.json", stage)
        if out_dir.exists():
            shutil.rmtree(out_dir)
        stage.rename(out_dir)

    print(f"Built site in {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
