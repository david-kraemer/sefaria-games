"""AST invariant tests enforcing workspace layer and module boundaries."""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGES = ROOT / "packages"

FORBIDDEN_IMPORTS: dict[str, frozenset[str]] = {
    "sefaria": frozenset({"engine", "games", "server", "fastapi", "uvicorn", "argon2"}),
    "engine": frozenset({"games", "server", "fastapi", "uvicorn", "argon2"}),
    "games": frozenset({"server", "fastapi", "uvicorn", "argon2"}),
}


def _imported_roots(tree: ast.Module) -> set[tuple[int, str | None, tuple[str, ...]]]:
    """Return ``(level, module, imported_names)`` for every import statement."""
    found: set[tuple[int, str | None, tuple[str, ...]]] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.add((0, alias.name, ()))
        elif isinstance(node, ast.ImportFrom):
            names = tuple(alias.name for alias in node.names)
            found.add((node.level, node.module, names))
    return found


def _package_python_files(layer: str) -> list[Path]:
    return sorted((PACKAGES / layer / "src").rglob("*.py"))


def test_layer_dependency_boundaries() -> None:
    for layer, forbidden in FORBIDDEN_IMPORTS.items():
        for path in _package_python_files(layer):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for level, module, _ in _imported_roots(tree):
                if level == 0 and module is not None:
                    root = module.split(".", 1)[0]
                    assert root not in forbidden, (
                        f"{path.relative_to(ROOT)} imports forbidden module {module!r}"
                    )


def test_sibling_games_never_import_each_other() -> None:
    games_root = PACKAGES / "games" / "src" / "games"
    game_dirs = sorted(p for p in games_root.iterdir() if p.is_dir() and not p.name.startswith("_"))
    game_names = {p.name for p in game_dirs}

    for game_dir in game_dirs:
        siblings = game_names - {game_dir.name}
        for path in sorted(game_dir.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            rel_depth = len(path.relative_to(game_dir).parts)
            for level, module, names in _imported_roots(tree):
                if level == 0 and module is not None:
                    parts = module.split(".")
                    if len(parts) >= 2 and parts[0] == "games" and parts[1] in siblings:
                        raise AssertionError(
                            f"{path.relative_to(ROOT)} imports sibling game {module!r}"
                        )
                    if module == "games":
                        for name in names:
                            assert name not in siblings, (
                                f"{path.relative_to(ROOT)} imports sibling game {name!r}"
                            )
                elif level >= rel_depth:
                    if module is not None and module.split(".")[0] in siblings:
                        raise AssertionError(
                            f"{path.relative_to(ROOT)} relatively imports sibling {module!r}"
                        )
                    if module is None:
                        for name in names:
                            assert name not in siblings, (
                                f"{path.relative_to(ROOT)} relatively imports sibling {name!r}"
                            )


def test_init_files_are_strictly_linear_star_reexports() -> None:
    for path in sorted(PACKAGES.rglob("src/**/__init__.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for stmt in tree.body:
            assert isinstance(stmt, ast.ImportFrom), (
                f"{path.relative_to(ROOT)} contains non-import statement"
            )
            assert stmt.level == 1 and stmt.module is not None, (
                f"{path.relative_to(ROOT)} must only use relative `from .mod import *`"
            )
            assert len(stmt.names) == 1 and stmt.names[0].name == "*", (
                f"{path.relative_to(ROOT)} must only use `from .mod import *`"
            )


def test_modules_define_all_and_avoid_future_annotations() -> None:
    for path in sorted(PACKAGES.rglob("src/**/*.py")):
        if path.name == "__init__.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        has_all = False
        for stmt in tree.body:
            if isinstance(stmt, ast.ImportFrom) and stmt.module == "__future__":
                for alias in stmt.names:
                    assert alias.name != "annotations", (
                        f"{path.relative_to(ROOT)} must not use future annotations"
                    )
            if isinstance(stmt, ast.Assign):
                for target in stmt.targets:
                    if isinstance(target, ast.Name) and target.id == "__all__":
                        has_all = True
            elif (
                isinstance(stmt, ast.AnnAssign)
                and isinstance(stmt.target, ast.Name)
                and stmt.target.id == "__all__"
            ):
                has_all = True
        assert has_all, f"{path.relative_to(ROOT)} is missing `__all__`"


def test_game_plugins_export_game_prefixed_non_colliding_symbols() -> None:
    games_root = PACKAGES / "games" / "src" / "games"
    seen: dict[str, str] = {}

    for game_dir in sorted(
        p for p in games_root.iterdir() if p.is_dir() and not p.name.startswith("_")
    ):
        init_path = game_dir / "__init__.py"
        init_tree = ast.parse(init_path.read_text(encoding="utf-8"), filename=str(init_path))
        prefix = game_dir.name.replace("_", "").lower()

        for stmt in init_tree.body:
            if not isinstance(stmt, ast.ImportFrom) or stmt.module is None:
                continue
            mod_path = game_dir / f"{stmt.module}.py"
            mod_tree = ast.parse(mod_path.read_text(encoding="utf-8"), filename=str(mod_path))
            for symbol in _extract_all(mod_tree):
                assert symbol.replace("_", "").lower().startswith(prefix), (
                    f"{mod_path.relative_to(ROOT)} exports {symbol!r} through "
                    f"{init_path.relative_to(ROOT)} without {game_dir.name!r} prefix"
                )
                assert symbol not in seen, (
                    f"Symbol {symbol!r} exported by both {seen[symbol]!r} and {game_dir.name!r}"
                )
                seen[symbol] = game_dir.name


def test_packages_never_import_sqlalchemy_orm_or_sqlite3() -> None:
    for path in sorted(PACKAGES.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for level, module, names in _imported_roots(tree):
            if level != 0 or module is None:
                continue
            assert module != "sqlite3" and not module.startswith("sqlite3."), (
                f"{path.relative_to(ROOT)} must not import raw sqlite3 ({module!r})"
            )
            assert module != "sqlalchemy.orm" and not module.startswith("sqlalchemy.orm."), (
                f"{path.relative_to(ROOT)} must not import sqlalchemy.orm ({module!r})"
            )
            if module == "sqlalchemy":
                assert "orm" not in names, (
                    f"{path.relative_to(ROOT)} must not import orm from sqlalchemy"
                )


def _extract_all(tree: ast.Module) -> list[str]:
    for stmt in tree.body:
        value: ast.expr | None = None
        if (
            isinstance(stmt, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == "__all__" for t in stmt.targets)
        ) or (
            isinstance(stmt, ast.AnnAssign)
            and isinstance(stmt.target, ast.Name)
            and stmt.target.id == "__all__"
        ):
            value = stmt.value
        if isinstance(value, (ast.List, ast.Tuple)):
            return [
                elt.value
                for elt in value.elts
                if isinstance(elt, ast.Constant) and isinstance(elt.value, str)
            ]
    return []
