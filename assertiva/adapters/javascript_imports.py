"""Which file of the project an import of a JavaScript or TypeScript file names: by a relative path, by an alias of
`tsconfig.json`, Jest (`moduleNameMapper`), Vite or Vitest (`resolve.alias`) or Node (`imports` of `package.json`), or as a
package of the same workspace. A configuration written as code is read for the names and paths it spells out, never run.
An installed package is not a file of the project: whether it is there depends on the machine, and the result must not."""

from __future__ import annotations

import fnmatch
import json
import os
import re
from pathlib import Path

import yaml

from .test_facts import _block, _strip_strings_and_comments, _top_level_items, _walk

_SUFFIXES = (".js", ".mjs", ".cjs", ".jsx", ".ts", ".mts", ".cts", ".tsx")


def _file(folder: Path, spec: str) -> Path | None:
    base = Path(os.path.normpath(folder / spec))
    stem = base.with_suffix("") if base.suffix in _SUFFIXES else base  # TypeScript writes `./x.js` for `x.ts`
    candidates = (base, *(stem.with_name(stem.name + suffix) for suffix in _SUFFIXES), *(base / f"index{suffix}" for suffix in _SUFFIXES))
    return next((c for c in candidates if c.suffix in _SUFFIXES and c.is_file()), None)


_CONFIGS = ("tsconfig.json", "jsconfig.json")


def _config(path: Path, root: Path, seen: tuple[Path, ...] = ()) -> dict:
    """`baseUrl` and `paths` of a TypeScript configuration, its own or those of the ones it extends or refers to; the
    folders they start from are made absolute. A file that cannot be read says nothing."""
    path = Path(os.path.normpath(path))
    if path in seen or len(seen) > 8 or root not in path.parents:
        return {}
    try:
        text = _strip_strings_and_comments(path.read_text(encoding="utf-8-sig", errors="replace"), strings=False)
        config = json.loads(re.sub(r",(?=\s*[}\]])", "", text))
    except (OSError, ValueError):
        return {}
    if not isinstance(config, dict):
        return {}

    def others(names) -> list[dict]:
        named = [n for n in names if isinstance(n, str) and n.startswith(".")]
        found = [path.parent / n for n in named]
        return [_config(f / "tsconfig.json" if f.is_dir() else f if f.suffix == ".json" else f.with_name(f.name + ".json"), root, (*seen, path)) for f in found]

    extended, out = config.get("extends"), {}
    for other in others(extended if isinstance(extended, list) else [extended]):
        out.update(other)
    options = config.get("compilerOptions")
    options = options if isinstance(options, dict) else {}
    if isinstance(options.get("baseUrl"), str):
        out["base"] = path.parent / options["baseUrl"]
    if isinstance(options.get("paths"), dict):
        out["paths"] = {alias: [t.replace("${configDir}", ".") for t in targets if isinstance(t, str)]
                        for alias, targets in options["paths"].items() if isinstance(targets, list)}
        out["from"] = out.get("base", path.parent)
    if not out:  # a file that only lists the projects of the folder
        references = config.get("references")
        for other in others(r.get("path") for r in references if isinstance(r, dict)) if isinstance(references, list) else ():
            out = {**other, **out}
    return out


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return ""


def _json(path: Path) -> dict:
    try:
        data = json.loads(_read(path))
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _strings(code: str) -> list[str]:
    return [m.group(2) for m in re.finditer(r"([\"'`])((?:(?!\1)[^\\\n]|\\.)*)\1", code)]


_SLOW = re.compile(r"[+*}]\)[+*{]")  # `(a+)+`: an expression of the project is not worth a reader that never ends
_KEY = re.compile(r"\s*(?:([\"'`])(?P<quoted>(?:(?!\1)[^\\\n]|\\.)*)\1|(?P<plain>[\w$]+))\s*:")


def _entries(text: str, clean: str, name: str) -> list[tuple[str, str]]:
    """(key, code of its value) of each `name: { … }` a configuration written as code spells out."""
    out = []
    for m in re.finditer(rf"\b{name}\s*:\s*(?=\{{)", clean):
        span = _block(clean, m.end())
        for low, high in _top_level_items(clean, span[0] + 1, span[1] - 1) if span else ():
            key = _KEY.match(text, low, high)
            if key:
                out.append((key.group("quoted") if key.group("quoted") is not None else key.group("plain"), text[key.end():high]))
    return out


def _jest(folder: Path) -> list[tuple[re.Pattern, list[Path | str], Path]]:
    """`moduleNameMapper`: (the expression a name must match, where it leads, the folder it starts from)."""
    found: list[tuple[dict, str | None]] = []
    for config in (_json(folder / "package.json").get("jest"), _json(folder / "jest.config.json")):
        if isinstance(config, dict) and isinstance(config.get("moduleNameMapper"), dict):
            found.append(({k: v if isinstance(v, list) else [v] for k, v in config["moduleNameMapper"].items()}, config.get("rootDir")))
    for suffix in _SUFFIXES:
        text = _read(folder / f"jest.config{suffix}")
        if "moduleNameMapper" in text:
            text = _strip_strings_and_comments(text, strings=False)
            clean = _strip_strings_and_comments(text)
            given = re.search(r"\brootDir\s*:\s*", clean)
            root = (_strings(text[given.end():given.end() + 200].split("\n")[0]) or [None])[0] if given else None
            found.append(({k.replace("\\\\", "\\"): _strings(v) for k, v in _entries(text, clean, "moduleNameMapper")}, root))
    out = []
    for names, root in found:
        start = folder / root.replace("<rootDir>", ".") if isinstance(root, str) else folder
        for name, targets in names.items():
            if _SLOW.search(name):
                continue
            try:
                pattern = re.compile(name)
            except re.error:
                continue
            out.append((pattern, [t.replace("<rootDir>/", "./").replace("<rootDir>", ".") for t in targets if isinstance(t, str)], start))
    return out


def _vite(folder: Path, root: Path) -> list[tuple[str | re.Pattern, Path]]:
    """`resolve.alias` of Vite or Vitest: (the name or expression, the folder or file it stands for)."""
    out: list[tuple[str | re.Pattern, Path]] = []

    def leads(code: str) -> Path | None:
        parts = _strings(code)  # `path.resolve(__dirname, 'test', 'pages')`, `new URL('./test/pages', import.meta.url)`
        if not parts:
            return None
        first = parts[0]
        return root.joinpath(first.lstrip("/"), *parts[1:]) if first.startswith("/") else folder.joinpath(*parts)

    for name in ("vite.config", "vitest.config"):
        for suffix in _SUFFIXES:
            text = _read(folder / f"{name}{suffix}")
            if "alias" not in text:
                continue
            text = _strip_strings_and_comments(text, strings=False)
            clean = _strip_strings_and_comments(text)
            for alias, code in _entries(text, clean, "alias"):
                if to := leads(code):
                    out.append((alias, to))
            for m in re.finditer(r"\bfind\s*:\s*", clean):  # `[{ find: '@pages', replacement: … }]`
                given = re.compile(r"[^{}]*?\breplacement\s*:\s*").match(clean, m.end())
                find = re.compile(r"/((?:[^/\\\n]|\\.)+)/|([\"'`])(.*?)\2").match(text, m.end())
                to = leads(re.split(r"[}\n]", text[given.end():])[0]) if given and find else None
                if to is None or _SLOW.search(find.group(1) or ""):
                    continue
                try:
                    out.append((re.compile(find.group(1)) if find.group(1) else find.group(3), to))
                except re.error:
                    continue
    return out


def _conditions(target) -> list[str]:
    """The files a value of `imports` or `exports` names, whatever the condition; not the ones that only declare types."""
    if isinstance(target, str):
        return [target]
    if isinstance(target, list):
        return [t for each in target for t in _conditions(each)]
    return [t for key, each in target.items() if key != "types" for t in _conditions(each)] if isinstance(target, dict) else []


def _by_star(names: dict, spec: str) -> list[tuple[str, str]]:
    """(name, what its `*` stands for) of the entries that match ``spec``: an exact one first, then the longest beginning."""
    out = []
    for name in names:
        before, star, after = name.partition("*")
        if spec == name if not star else len(spec) >= len(before + after) and spec.startswith(before) and spec.endswith(after):
            out.append((not star, len(before), name, spec[len(before):len(spec) - len(after)] if star else ""))
    return [(name, rest) for *_, name, rest in sorted(out, reverse=True)]


def workspace_packages(root: Path) -> dict[str, Path]:
    """The packages of the workspace, by name: what `workspaces` or `pnpm-workspace.yaml` declares."""
    declared = _json(root / "package.json").get("workspaces")
    globs = declared.get("packages") if isinstance(declared, dict) else declared
    globs = [g for g in globs if isinstance(g, str)] if isinstance(globs, list) else []
    try:
        pnpm = yaml.safe_load(_read(root / "pnpm-workspace.yaml")) or {}
    except yaml.YAMLError:
        pnpm = {}
    globs += [g for g in pnpm.get("packages") or () if isinstance(g, str)] if isinstance(pnpm, dict) else []
    out: dict[str, Path] = {}
    every: list[Path] | None = None
    for glob in globs:
        glob = glob.removeprefix("./").rstrip("/")
        if not glob or glob.startswith(("!", "/", "..")):
            continue
        if "**" in glob:  # any depth: never through what is installed or built
            every = _walk(root, lambda p: p.name == "package.json") if every is None else every
            manifests = [p for p in every if fnmatch.fnmatch(p.parent.relative_to(root).as_posix() + "/", glob.replace("**", "*") + "*/")]
        else:
            try:
                manifests = sorted(root.glob(f"{glob}/package.json"))
            except (ValueError, NotImplementedError):
                continue
        for manifest in manifests:
            if "node_modules" not in manifest.parts and isinstance(name := _json(manifest).get("name"), str):
                out.setdefault(name, manifest.parent)
    return out


def entry_points(folder: Path) -> list[Path]:
    """The files on disk that a package's manifest names as what other code imports."""
    manifest = _json(folder / "package.json")
    found, pending = [], [manifest.get("main"), manifest.get("module"), manifest.get("exports")]
    while pending:
        value = pending.pop()
        if isinstance(value, (dict, list)):
            pending += value.values() if isinstance(value, dict) else value
        elif isinstance(value, str) and "*" not in value and ".." not in Path(value).parts and not Path(value).is_absolute():
            if (path := folder / value) != folder and path.exists():
                found.append(path)
    return found


def _in_a_package(folder: Path, inside: str) -> Path | None:
    """The file a package offers: its `exports`, its `main`, or, when that was not built, its source."""
    manifest = _json(folder / "package.json")
    exports = manifest.get("exports")
    if isinstance(exports, (str, list)) or isinstance(exports, dict) and not any(k.startswith(".") for k in exports):
        exports = {".": exports}
    spec, targets = f"./{inside}" if inside else ".", []
    for name, rest in _by_star(exports, spec) if isinstance(exports, dict) else ():
        targets += [t.replace("*", rest) for t in _conditions(exports[name])]
    if inside:
        targets += [inside, f"src/{inside}"]
    else:
        targets += [manifest[k] for k in ("source", "module", "main") if isinstance(manifest.get(k), str)] + [".", "src"]
    return next((f for t in targets if (f := _file(folder, t))), None)


def named_file(folder: Path, spec: str, root: Path, cache: dict) -> Path | None:
    """The file of the project an import names, or None."""
    if spec.startswith("."):
        return _file(folder, spec)
    if not spec:
        return None
    if ("folders", folder) not in cache:
        cache["folders", folder] = [p for p in (folder, *folder.parents) if p == root or root in p.parents]
    inside = cache["folders", folder]
    found = _typescript(folder, spec, root, cache, inside)
    for here in inside if found is None else ():
        found = _by_a_tool(here, spec, root, cache)
        if found:
            break
    if found is None:
        if "packages" not in cache:
            cache["packages"] = workspace_packages(root)
        scope = "/".join(spec.split("/")[:2 if spec.startswith("@") else 1])
        package = cache["packages"].get(scope)
        found = _in_a_package(package, spec[len(scope) + 1:]) if package else None
    return found


def _typescript(folder: Path, spec: str, root: Path, cache: dict, inside: list[Path]) -> Path | None:
    """As the closest `tsconfig.json` (or `jsconfig.json`) reads it."""
    if ("config", folder) not in cache:
        found = next((p / name for p in inside for name in _CONFIGS if (p / name).is_file()), None)
        cache["config", folder] = _config(found, root) if found else {}
    config = cache["config", folder]
    for alias, rest in _by_star(config.get("paths", {}), spec)[:1]:
        return next((f for t in config["paths"][alias] if (f := _file(config["from"], t.replace("*", rest)))), None)
    return _file(config["base"], spec) if "base" in config else None


def _by_a_tool(here: Path, spec: str, root: Path, cache: dict) -> Path | None:
    """As the configuration of Node, Jest, Vite or Vitest in one folder reads it."""
    if ("tools", here) not in cache:
        imports = _json(here / "package.json").get("imports")
        cache["tools", here] = (imports if isinstance(imports, dict) else {}, _jest(here), _vite(here, root))
    imports, jest, vite = cache["tools", here]
    for name, rest in _by_star(imports, spec)[:1] if spec.startswith("#") else ():
        return next((f for t in _conditions(imports[name]) if (f := _file(here, t.replace("*", rest)))), None)
    for pattern, targets, start in jest:
        if m := pattern.search(spec):
            named = [re.sub(r"\$(\d)", lambda g: (m.group(int(g.group(1))) or "") if int(g.group(1)) <= pattern.groups else "", t) for t in targets]
            return next((f for t in named if (f := _file(start, t))), None)
    for alias, to in vite:
        end = (m.end() if (m := alias.match(spec)) else None) if isinstance(alias, re.Pattern) else len(alias) if spec == alias or spec.startswith(alias + "/") else None
        if end is not None:
            return _file(to, "./" + spec[end:].lstrip("/")) if spec[end:].strip("/") else _file(to.parent, to.name)
    return None
