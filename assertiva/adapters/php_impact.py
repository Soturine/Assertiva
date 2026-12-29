"""PHP impact edges by name: a file depends on every file of the project that declares a class or a function it mentions (E3).

Composer loads a class when its name is used, so what a test can run is named by the test or by what it names, as far as that
goes. Names are compared without their namespace, in the code and in its strings, so two classes of one name both count. A name put
together when the program runs, a file loaded by a computed path and a test that starts a program are unknowns. A project a
framework wires (routes, containers, facades) has paths no name shows: only a change to its test files makes a selection there. The
names in configuration files count for every test.
"""

from __future__ import annotations

import json
import re
from pathlib import Path, PurePosixPath

from assertiva.impact import ImpactContribution, ImpactEdge, Relation, UnknownRelation

from .php_tests import is_test_file, read

WIRED = "a PHP change outside the test files selects the full suite: {name} wires this project by its container, routes or hooks, and no name in the code shows those paths"
SCRIPTS = "a PHP change outside the test files selects the full suite: the project has `.phpt` tests, which cannot be chosen by file here"
_FRAMEWORKS = ("laravel/framework", "laravel/lumen-framework", "orchestra/testbench", "symfony/framework-bundle", "symfony/http-kernel", "yiisoft/yii2", "cakephp/cakephp",
               "codeigniter4/framework", "drupal/core", "drupal/core-recommended", "typo3/cms-core", "laminas/laminas-mvc", "api-platform/core", "magento/framework",
               "johnpbloch/wordpress", "wp-phpunit/wp-phpunit", "yoast/wp-test-utils", "neos/flow", "shopware/core", "nette/di", "contao/core-bundle")
_SKIP = {"vendor", "node_modules", ".git"}
_DECLARES = re.compile(r"(?<![\w$>:\\])(?:class|interface|trait|enum)\s+(?P<name>\w+)(?=[\s:{])")
_SPACE = re.compile(r"(?<![\w$>:\\])namespace\s+(?P<name>[\w\\]+)")
_FUNCTION = re.compile(r"(?<![\w$>])function\s+&?\s*(?P<name>\w+)\s*(?=\()")
_CONSTANT = re.compile(r"(?m)^\s*const\s+(?P<name>\w+)\s*=|\bdefine\s*\(\s*['\"](?P<defined>\w+)")
_WORD = re.compile(r"(?<![\w$])[A-Za-z_]\w*")
_CALLED = re.compile(r"(?<![\w$>:])(?P<name>[A-Za-z_]\w*)\s*(?=\()|\buse\s+function\s+[\w\\]*?(?P<used>\w+)\s*(?:;|as\b|,)")
_NOTE = re.compile(r"@(?:dataProvider(?:External)?|depends\w*|uses\w*|covers\w*|mixin)\s+([\w\\]+)")
_LOADS = re.compile(r"(?<![\w$>:])(?:require|include)(?:_once)?\b\s*(?P<what>[^;]+)")
_BESIDE = re.compile(r"\(?\s*(?:__DIR__|dirname\s*\(\s*__FILE__\s*\))\s*\.\s*(['\"])(?P<path>[^'\"$]+)\1\s*\)?\s*\Z")
_PREFIX = r"(?:\\{1,2}(?:\w+\\{1,2})*|(?:\w+\\{1,2})+)"
_BUILT = re.compile(rf"(?P<q>['\"])(?P<space>{_PREFIX})(?P=q)\s*\.|\"(?P<open>{_PREFIX})(?:\{{\$|\$)|\bsprintf\s*\(\s*['\"](?P<printed>{_PREFIX})%s")
_MAKES = re.compile(r"\bnew\s+\$|\$\w+\s*::\s*\w|\b(?:class_exists|is_a|is_subclass_of|call_user_func(?:_array)?|newInstance\w*)\s*\(")
_GUESSES = re.compile(r"\b(?:ucfirst|ucwords|studly\w*|camelize|classify)\s*\(")
_STARTS = re.compile(r"(?<![\w$>:])(?:exec|shell_exec|system|passthru|proc_open|popen|pcntl_exec)\s*\(|\bnew\s+(?:\\?[\w\\]*\\)?Process\s*\(|\bProcess\s*::\s*fromShellCommandline\b")
_TEST_NAME = re.compile(r"Tests?\.php$")
_TEST = re.compile(r"@test\b|#\[\s*(?:\\?[\w\\]*\\)?Test\b|\bfunction\s+test\w*\s*\(|^\s*(?:it|test|arch)\s*\(", re.M)
_SETTINGS = (".yaml", ".yml", ".xml", ".neon", ".ini", ".json", ".toml", ".twig", ".latte", ".phtml", ".tpl")
_TOOLS = re.compile(r"(?:^|/)(?:composer|phpstan|psalm|phpcs|phpmd|infection|rector|package|renovate|phpbench|captainhook|deptrac|sonar|box|phpdoc|codecov)[\w.-]*$|(?:^|/)\.|^docs?/", re.I)


def _folder(rel: str) -> str:
    return PurePosixPath(rel).parent.as_posix() if "/" in rel else ""


def _join(folder: str, written: str) -> str | None:
    parts = [p for p in folder.split("/") if p]
    for part in written.split("/"):
        if part == "..":
            if not parts:
                return None
            parts.pop()
        elif part not in ("", "."):
            parts.append(part)
    return "/".join(parts)


def _json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _installed(folder: Path, kinds: dict) -> dict[str, set[str]]:
    """Namespace of each installed package that names classes of this project (an extension of it, a shared test suite), and which."""
    own = {p.rstrip("\\") for section in ("autoload", "autoload-dev") for p in (_json(folder / "composer.json").get(section) or {}).get("psr-4") or {} if p}
    out: dict[str, set[str]] = {}
    if not own:
        return out
    ours = re.compile(rf"(?<![\w\\])\\?(?:{'|'.join(re.escape(p) for p in sorted(own))})\\(?:\w+\\)*(\w+)")
    packages = _json(folder / "vendor/composer/installed.json").get("packages") or []
    for package in packages if isinstance(packages, list) else []:
        place = (folder / "vendor/composer" / str(package.get("install-path") or "")).resolve()
        if not package.get("install-path") or not place.is_relative_to((folder / "vendor").resolve()):
            continue
        for prefix, paths in ((package.get("autoload") or {}).get("psr-4") or {}).items():
            used = set()
            for path in [paths] if isinstance(paths, str) else paths:
                for file in sorted((place / path).rglob("*.php"))[:2000] if prefix else ():
                    used |= {name.lower() for name in ours.findall(file.read_text(encoding="utf-8", errors="replace"))} & kinds.keys()
            if used:
                out[prefix.rstrip("\\")] = used
    return out


def _outside_functions(code: str, pairs: dict[int, int]) -> str:
    """What a file does when it is loaded: its code without declarations and their bodies."""
    out, at = [], 0
    for found in re.finditer(r"(?:(?:abstract|final|readonly)\s+)*\b(?:class|interface|trait|enum|function)\b[^;{(]*(?:\([^{;]*)?\{", code):
        end = pairs.get(found.end() - 1)
        if found.start() < at or end is None:
            continue
        out.append(code[at:found.start()])
        at = end
    out.append(code[at:])
    text = "".join(out)
    text = re.sub(r"<\?php|\?>|\b(?:namespace|use|declare|const|return)\b[^;{]*[;{]?|\bif\s*\(\s*!\s*\\?(?:function|class|interface|trait)_exists\s*\([^)]*\)\s*\)\s*:?|\bendif\b|#\[[^\]]*\]", "", text)
    return re.sub(r"[\s{};]+", "", text)


def _functions(source) -> set[str]:
    """The functions declared outside every class."""
    bodies = [(opened, source.end(opened) or opened) for m in _DECLARES.finditer(source.code) if (opened := source.code.find("{", m.end())) >= 0]
    return {m["name"] for m in _FUNCTION.finditer(source.code) if not any(a <= m.start() < b for a, b in bodies)}


class PhpImpactAdapter:
    adapter_id = "php-impact"

    def names(self, path: str, text: str) -> set[str] | None:
        """What other files can mention of this one."""
        if not path.endswith((".php", ".inc")):
            return None
        source = read(text)
        return ({m["name"] for m in _DECLARES.finditer(source.code)} | _functions(source) | {m["name"] or m["defined"] for m in _CONSTANT.finditer(source.raw)}
                | ({"what it does when it is loaded"} if _outside_functions(source.code, source.pairs) else set()))

    def impact(self, root: Path, revision: str, files: list[str]) -> ImpactContribution:
        root, out = Path(root), ImpactContribution()
        own = [f for f in files if not _SKIP & set(PurePosixPath(f).parts)]
        code = [f for f in own if f.endswith((".php", ".inc"))]
        tests = {f for f in code if is_test_file(f) and (_TEST_NAME.search(f) or _TEST.search((root / f).read_text(encoding="utf-8", errors="replace")))}
        if not tests:
            return out
        manifests = [f for f in own if PurePosixPath(f).name == "composer.json"]
        for manifest in manifests:
            data = _json(root / manifest)
            named = {data.get("name"), *(data.get("require") or {}), *(data.get("require-dev") or {})}
            if found := next((n for n in _FRAMEWORKS if n in named), None):
                out.limitations.append(WIRED.format(name=found))
                break
        if any(f.endswith(".phpt") for f in own):
            out.limitations.append(SCRIPTS)

        def edge(source, target, relation, tier, provenance):
            out.edges.append(ImpactEdge(source, target, relation, revision, tier, provenance))

        def unknown(node, reason):
            out.unknowns.append(UnknownRelation(node, reason, revision, "PHP source"))

        known, sources = set(own), {}
        kinds: dict[str, set[str]] = {}
        calls: dict[str, set[str]] = {}
        spaces: dict[str, set[str]] = {}
        active: set[str] = set()
        for rel in code:
            source = sources[rel] = read((root / rel).read_text(encoding="utf-8", errors="replace"))
            for found in _DECLARES.finditer(source.code):
                kinds.setdefault(found["name"].lower(), set()).add(rel)
            for name in _functions(source):
                calls.setdefault(name.lower(), set()).add(rel)
            for found in _CONSTANT.finditer(source.raw):
                kinds.setdefault((found["name"] or found["defined"]).lower(), set()).add(rel)
            space = _SPACE.search(source.code)
            spaces.setdefault((space["name"] if space else "").lower(), set()).add(rel)
            if _outside_functions(source.code, source.pairs):
                active.add(rel)
        out.nodes, out.tests = set(code), tests

        for rel in code:
            source, folder = sources[rel], _folder(rel)
            words = {w.lower() for w in _WORD.findall(source.raw if rel in tests else source.code)}
            words |= {w.lower() for text in re.findall(r"'[^'\n]*'|\"[^\"\n]*\"", source.raw) for w in _WORD.findall(text)}
            words |= {w.lower() for name in _NOTE.findall(source.raw) for w in _WORD.findall(name)}
            named = {target for word in words & kinds.keys() for target in kinds[word]}
            used = {(m["name"] or m["used"]).lower() for m in _CALLED.finditer(source.code)} | {w for w in words if w in calls and f"'{w}'" in source.raw.lower()}
            named |= {target for name in used & calls.keys() for target in calls[name]}
            for target in sorted(named - {rel}):
                edge(rel, target, Relation.IMPORTS, "E3", "mentions a name the file declares")
            for found in _LOADS.finditer(source.code):
                what = source.raw[found.start("what"):found.end("what")].strip()
                beside = _BESIDE.match(what)
                target = _join(folder, beside["path"]) if beside else None
                if target in known:
                    out.nodes.add(target)
                    edge(rel, target, Relation.IMPORTS, "E3", "loads the file")
                elif not beside and "autoload" not in what and not re.search(r"vendor", what):
                    unknown(rel, "loads a file by a path computed when it runs")
            prefixes = {(m["space"] or m["open"] or m["printed"]).replace("\\\\", "\\").strip("\\").lower() for m in _BUILT.finditer(source.raw)}
            for prefix in prefixes:
                inside = {t for space, there in spaces.items() if prefix and (space == prefix or space.startswith(prefix + "\\")) for t in there}
                for target in sorted(inside - {rel}):
                    edge(rel, target, Relation.IMPORTS, "E3", "puts together the name of a class of this namespace")
            if _MAKES.search(source.code) and ("" in prefixes or not prefixes and _GUESSES.search(source.code)):
                unknown(rel, "puts together the name of a class when it runs")
            if rel in tests and _STARTS.search(source.code):
                unknown(rel, "the test starts another program: the code behind it is not named")

        for manifest in manifests:
            for prefix, names in _installed(root / _folder(manifest), kinds).items():
                users = [rel for rel in code if prefix in sources[rel].code.replace("\\\\", "\\")]
                for target in sorted({t for name in names for t in kinds[name]}) if users else ():
                    for rel in users:
                        if rel != target:
                            edge(rel, target, Relation.IMPORTS, "E3", "an installed package it uses mentions the class")

        always = set()
        for manifest in manifests:
            data = _json(root / manifest)
            for section in ("autoload", "autoload-dev"):
                for written in (data.get(section) or {}).get("files") or []:
                    if (target := _join(_folder(manifest), str(written))) in active:
                        always.add(target)
        for config in own:
            name = PurePosixPath(config).name
            if re.fullmatch(r"\.?phpunit(?:\.dist)?\.xml(?:\.dist)?", name):
                out.nodes.add(config)
                for test in tests:
                    edge(test, config, Relation.USES_CONFIG, "E1", "PHPUnit's configuration")
                text = (root / config).read_text(encoding="utf-8", errors="replace")
                for written in re.findall(r"\bbootstrap\s*=\s*\"([^\"]+)\"|<(?:extension|bootstrap|listener)\s[^>]*\bclass(?:Name)?\s*=\s*\"([^\"]+)\"", text):
                    always |= {t for t in [_join(_folder(config), written[0])] if t in known and t.endswith(".php")} if written[0] else kinds.get(written[1].rpartition("\\")[2].lower(), set())
                always |= {t for name in re.findall(r"\w+\\{1,2}(\w+)\b(?!\\)", text) for t in kinds.get(name.lower(), ())}  # a constant or a variable of the tests
            elif PurePosixPath(config).suffix in _SETTINGS and not _TOOLS.search(config):
                text = (root / config).read_text(encoding="utf-8", errors="replace")[:1 << 20]
                always |= {t for name in re.findall(r"\w+\\{1,2}(\w+)\b(?!\\)", text) for t in kinds.get(name.lower(), ())}
        for name in ("Pest.php", "TestCase.php"):
            always |= {f for f in code if PurePosixPath(f).name == name and name == "Pest.php"}
        for target in sorted(always):
            for test in tests - {target}:
                edge(test, target, Relation.USES_HELPER, "E3", "loaded or named before every test")
        if out.limitations:  # what reaches the rest of the project is not all named: a change to anything but a test file is not mapped
            out.nodes, out.unknowns = set(tests), [u for u in out.unknowns if u.node in tests]
            uses: dict[str, set[str]] = {}
            for e in out.edges:
                uses.setdefault(e.source, set()).add(e.target)
            out.edges = []
            for test in sorted(tests):
                seen, todo = {test}, [test]
                while todo:
                    new = uses.get(todo.pop(), set()) - seen
                    seen |= new
                    todo += new
                for target in sorted((seen & tests) - {test}):
                    edge(test, target, Relation.IMPORTS, "E3", "mentions a name the file declares, by itself or through another file")
        return out
