"""The public page is generated (scripts/build_site.py). These tests cover what it reads from the repository and what it
must never publish; the whole build, with the example run for real, is the `Site` workflow."""

import importlib.util
import json
import os
import re
from pathlib import Path

import pytest

from assertiva import __version__

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "build_site.py"


@pytest.fixture(scope="module")
def site():
    spec = importlib.util.spec_from_file_location("build_site", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


TEMPLATE = (ROOT / "site" / "index.template.html").read_text(encoding="utf-8")


def test_the_current_version_is_the_first_release_the_page_lists(site):
    releases = site.releases()
    assert releases[0]["version"] == __version__
    assert all(re.fullmatch(r"\d{4}-\d\d-\d\d", r["date"]) for r in releases)


def test_every_supported_stack_of_the_readme_is_on_the_page_in_both_languages(site):
    html = site.stacks()
    for language, words in enumerate((("Executa", "Mutação em Python"), ("Runs it", "Python mutation"))):
        page = site.pick(html, language)
        assert "[[" not in page and all(word in page for word in words)
    # a README row reworded without its translation would silently show English on the Portuguese page
    rows = re.findall(r'class="stack-name">\[\[(.*?)\|\|(.*?)\]\]', html)
    assert set(site._ROW_PT) <= {en for _, en in rows}
    assert {en for pt, en in rows if pt == en} == {"JS/TS: Jest, Vitest, node --test, Playwright; StrykerJS"}  # only names


def test_every_value_the_template_asks_for_is_built(site):
    asked = set(re.findall(r"\{\{(\w+)\}\}", TEMPLATE))
    source = SCRIPT.read_text(encoding="utf-8")
    built = set(re.findall(r'"(\w+)": ', source[source.index("    values = {"):source.index("    template = ")])) | {f"n_{k}" for k in site.counts()}
    assert asked and asked <= built


@pytest.mark.parametrize("language", [0, 1])
def test_each_language_is_whole_and_its_links_exist(site, language):
    page = site.pick(TEMPLATE, language)
    assert "[[" not in page and "]]" not in page
    ids = set(re.findall(r'\bid="([^"]+)"', page))
    assert {h for h in re.findall(r'href="#([^"]+)"', page)} <= ids
    for asset in re.findall(r'(?:href|src)="(?:\.\./)?([\w/.-]+\.(?:css|js|svg|woff2|png))"', page):
        assert (ROOT / "site" / asset).is_file(), asset


def test_a_real_path_is_hidden_in_every_form_a_report_writes_it(site):
    real = r"C:\Users\someone & co\work" if os.name == "nt" else "/home/someone & co/work"
    posix = real.replace("\\", "/")
    text = "|".join([real, posix, json.dumps(real)[1:-1], real.replace("&", "&amp;")])
    assert site._hide(text, {real: "~"}) == "~|~|~|~"


def test_only_what_a_run_needs_is_left_in_the_environment(site, tmp_path):
    saved = dict(os.environ)
    try:
        os.environ["SOME_SESSION_TOKEN"] = "synthetic"
        site._plain_environment(tmp_path)
        assert "SOME_SESSION_TOKEN" not in os.environ
        assert os.environ["ASSERTIVA_HOME"] == str(tmp_path) and os.environ["PATH"] == saved["PATH"]
    finally:
        os.environ.clear()
        os.environ.update(saved)


def test_the_page_loads_nothing_from_other_sites():
    for name in ("index.template.html", "site.css", "site.js"):
        text = (ROOT / "site" / name).read_text(encoding="utf-8")
        assert not re.findall(r'(?:src|srcset)="https?:|url\(["\']?https?:|@import|<link[^>]+href="https?:', text), name
