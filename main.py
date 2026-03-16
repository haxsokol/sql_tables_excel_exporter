from __future__ import annotations

import argparse
import re
from pathlib import Path

import polars as pl


IDENTIFIER_PART = r"(?:\"(?:[^\"]|\"\")+\"|\[[^\]]+\]|`[^`]+`|[A-Za-z_][A-Za-z0-9_$]*)"
TABLE_REF_RE = re.compile(
    rf"(?is)\b(?:from|join)\s+(({IDENTIFIER_PART}(?:\s*\.\s*{IDENTIFIER_PART}){{0,2}}))"
)
BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
LINE_COMMENT_RE = re.compile(r"--[^\r\n]*")
STRING_LITERAL_RE = re.compile(r"(?is)(?:E)?'([^']|'')*'")


def strip_comments(sql: str) -> str:
    without_block = BLOCK_COMMENT_RE.sub(" ", sql)
    return LINE_COMMENT_RE.sub(" ", without_block)


def strip_string_literals(sql: str) -> str:
    return STRING_LITERAL_RE.sub("''", sql)


def normalize_identifier_part(part: str) -> str:
    token = part.strip()
    if token.startswith('"') and token.endswith('"'):
        return token[1:-1].replace('""', '"')
    if token.startswith("[") and token.endswith("]"):
        return token[1:-1]
    if token.startswith("`") and token.endswith("`"):
        return token[1:-1]
    return token


def normalize_qualified_identifier(reference: str) -> str:
    parts = re.findall(IDENTIFIER_PART, reference)
    normalized_parts = [normalize_identifier_part(part) for part in parts]
    return ".".join(normalized_parts)


def skip_spaces(text: str, index: int) -> int:
    while index < len(text) and text[index].isspace():
        index += 1
    return index


def read_identifier(text: str, index: int) -> tuple[str, int]:
    if index >= len(text):
        return "", index

    char = text[index]
    if char == '"':
        end = index + 1
        while end < len(text):
            if text[end] == '"':
                if end + 1 < len(text) and text[end + 1] == '"':
                    end += 2
                    continue
                return text[index : end + 1], end + 1
            end += 1
        return "", index

    if char == "[":
        end = text.find("]", index + 1)
        if end == -1:
            return "", index
        return text[index : end + 1], end + 1

    if char == "`":
        end = text.find("`", index + 1)
        if end == -1:
            return "", index
        return text[index : end + 1], end + 1

    match = re.match(r"[A-Za-z_][A-Za-z0-9_$]*", text[index:])
    if not match:
        return "", index
    return match.group(0), index + match.end()


def skip_parenthesized(text: str, index: int) -> int:
    if index >= len(text) or text[index] != "(":
        return index

    depth = 0
    i = index
    while i < len(text):
        char = text[i]

        if char == '"':
            i += 1
            while i < len(text):
                if text[i] == '"':
                    if i + 1 < len(text) and text[i + 1] == '"':
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            continue

        if char == "'":
            i += 1
            while i < len(text):
                if text[i] == "'":
                    if i + 1 < len(text) and text[i + 1] == "'":
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            continue

        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return i + 1

        i += 1

    return len(text)


def extract_cte_names(sql: str) -> set[str]:
    header = re.match(r"\s*with\b", sql, flags=re.IGNORECASE)
    if not header:
        return set()

    i = header.end()
    recursive = re.match(r"\s*recursive\b", sql[i:], flags=re.IGNORECASE)
    if recursive:
        i += recursive.end()

    cte_names: set[str] = set()
    while i < len(sql):
        i = skip_spaces(sql, i)
        identifier, i = read_identifier(sql, i)
        if not identifier:
            break

        cte_names.add(normalize_identifier_part(identifier).lower())

        i = skip_spaces(sql, i)
        if i < len(sql) and sql[i] == "(":
            i = skip_parenthesized(sql, i)

        i = skip_spaces(sql, i)
        as_keyword = re.match(r"as\b", sql[i:], flags=re.IGNORECASE)
        if not as_keyword:
            break
        i += as_keyword.end()

        i = skip_spaces(sql, i)
        if i >= len(sql) or sql[i] != "(":
            break
        i = skip_parenthesized(sql, i)

        i = skip_spaces(sql, i)
        if i < len(sql) and sql[i] == ",":
            i += 1
            continue
        break

    return cte_names


def unique_preserve_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        key = item.lower()
        if key not in seen:
            seen.add(key)
            result.append(item)
    return result


def extract_tables(sql: str) -> list[str]:
    sql_wo_comments = strip_comments(sql)
    sql_for_scan = strip_string_literals(sql_wo_comments)
    cte_names = extract_cte_names(sql_for_scan)

    tables: list[str] = []
    for match in TABLE_REF_RE.finditer(sql_for_scan):
        raw_table_ref = match.group(1)
        normalized_table_ref = normalize_qualified_identifier(raw_table_ref)
        normalized_lower = normalized_table_ref.lower()

        if normalized_lower in cte_names:
            continue

        if normalized_lower in {"select", "lateral"}:
            continue

        tables.append(normalized_table_ref)

    return unique_preserve_order(tables)


def collect_sql_files(sql_root: Path) -> list[Path]:
    return sorted(
        path
        for path in sql_root.rglob("*.sql")
        if path.is_file() and not path.name.lower().startswith("tpl_")
    )


def build_rows(sql_files: list[Path]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for sql_file in sql_files:
        sql_text = sql_file.read_text(encoding="utf-8", errors="ignore")
        tables = extract_tables(sql_text)
        if not tables:
            rows.append(
                {
                    "database_name": sql_file.parent.name,
                    "sql_file_name": sql_file.name,
                    "tables": "",
                }
            )
            continue

        for table_name in tables:
            rows.append(
                {
                    "database_name": sql_file.parent.name,
                    "sql_file_name": sql_file.name,
                    "tables": table_name,
                }
            )
    return rows


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Extract SQL table names from queries and export to Excel."
    )
    parser.add_argument(
        "sql_root",
        type=Path,
        help="Path to the folder with SQL files, e.g. equal_portfolio_producer/data/input/sql",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=Path("sql_tables.xlsx"),
        help="Output Excel file path.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    sql_root = args.sql_root.resolve()
    output_path = args.output.resolve()

    if not sql_root.exists() or not sql_root.is_dir():
        raise SystemExit(f"SQL folder does not exist or is not a directory: {sql_root}")

    sql_files = collect_sql_files(sql_root)
    if not sql_files:
        raise SystemExit(f"No .sql files found in: {sql_root}")

    rows = build_rows(sql_files)
    df = pl.DataFrame(rows)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    df.write_excel(
        output_path,
        table_style="Table Style Medium 15",
        autofit=True,
    )

    print(f"Done: {output_path}")
    print(f"Processed SQL files: {len(sql_files)}")


if __name__ == "__main__":
    main()
