"""Verify published reproduce commands reference existing scripts and declared CLI flags.

Runs without OCP so the bare-Python CI validate job enforces CLI contract integrity.
"""
import ast
import json
import pathlib
import re
import shlex
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
WEB_DATA = ROOT / "web" / "data"


def _resolve_runpy_target(script_path: pathlib.Path, tree: ast.AST) -> pathlib.Path | None:
    """Follow thin wrapper scripts like tools/run_case36_smlib.py that call runpy.run_path."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "run_path":
            for sub in ast.walk(node):
                if isinstance(sub, ast.Constant) and isinstance(sub.value, str) and sub.value.endswith(".py"):
                    candidate = ROOT / sub.value
                    if candidate.is_file():
                        return candidate
    return None


def _extract_flags(script_path: pathlib.Path, subcommand: str | None = None) -> set[str]:
    tree = ast.parse(script_path.read_text(encoding="utf-8"), filename=str(script_path))
    delegated = _resolve_runpy_target(script_path, tree)
    if delegated is not None:
        return _extract_flags(delegated, subcommand=subcommand)

    if subcommand is not None:
        # Map subparser variable names (e.g. `run = sub.add_parser('run')`) to their declared flags.
        parser_vars: dict[str, str] = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
                call = node.value
                if isinstance(call.func, ast.Attribute) and call.func.attr == "add_parser" and call.args:
                    first = call.args[0]
                    if isinstance(first, ast.Constant) and isinstance(first.value, str):
                        for target in node.targets:
                            if isinstance(target, ast.Name):
                                parser_vars[target.id] = first.value
        flags: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "add_argument":
                if isinstance(node.func.value, ast.Name) and parser_vars.get(node.func.value.id) == subcommand:
                    for arg in node.args:
                        if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and arg.value.startswith("--"):
                            flags.add(arg.value)
        if flags:
            return flags

    flags = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "add_argument":
            for arg in node.args:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and arg.value.startswith("--"):
                    flags.add(arg.value)
    return flags


class ReproduceCommandContractTests(unittest.TestCase):
    def test_all_published_reproduce_commands_match_script_cli_flags(self):
        checked = 0
        failures = []
        flag_cache: dict[tuple[pathlib.Path, str | None], set[str]] = {}

        for path in sorted(WEB_DATA.rglob("*.json")):
            text = path.read_text(encoding="utf-8", errors="ignore")
            for match in re.finditer(r'"([a-zA-Z0-9_]*(?:reproduce|command|cli)[a-zA-Z0-9_]*)"\s*:\s*"([^"]+)"', text):
                cmd = match.group(2).strip()
                if not cmd.startswith(("python ", "python3 ")):
                    continue
                parts = shlex.split(cmd)
                if len(parts) < 2 or parts[1] in ("-m", "-c", "-"):
                    continue
                script = ROOT / parts[1]
                checked += 1
                if not script.is_file():
                    failures.append(f"{path.relative_to(ROOT)}: missing script `{parts[1]}` in `{cmd}`")
                    continue
                subcommand = None
                rest = parts[2:]
                if parts[1] == "bench.py" and rest and not rest[0].startswith("-"):
                    subcommand = rest[0]
                    rest = rest[1:]
                key = (script, subcommand)
                if key not in flag_cache:
                    flag_cache[key] = _extract_flags(script, subcommand=subcommand)
                declared = flag_cache[key]
                for tok in rest:
                    if tok.startswith("--"):
                        flag = tok.split("=", 1)[0]
                        if flag not in declared:
                            failures.append(
                                f"{path.relative_to(ROOT)}: undeclared flag `{flag}` for `{parts[1]}` "
                                f"(subcommand={subcommand}) in `{cmd}` (declared={sorted(declared)})"
                            )

        self.assertGreater(checked, 100, "Expected to verify >100 published reproduce commands")
        self.assertEqual(failures, [], "\n".join(failures))


if __name__ == "__main__":
    unittest.main()
