import os

import pytest

from assertiva.candidate import CandidateChangeKind
from assertiva.workspace import (
    ApprovalRequiredError,
    ProjectModifiedError,
    StaleBaselineError,
    Approval,
    apply_changes,
    capture_baseline,
    change_set,
    create_workspace,
    read_only_guard,
    remove_workspace,
    tree_fingerprint,
)

from conftest import write


def test_tree_fingerprint_detects_any_file_change_outside_git_metadata(calc_project):
    before = tree_fingerprint(calc_project)
    write(calc_project / ".pytest_cache" / "v" / "x", "cache")
    assert tree_fingerprint(calc_project) != before


def test_read_only_guard_raises_when_project_is_modified(calc_project):
    with pytest.raises(ProjectModifiedError) as excinfo:
        with read_only_guard(calc_project):
            write(calc_project / "stray.txt", "oops")
    assert "stray.txt" in excinfo.value.paths


@pytest.mark.parametrize("project", ["calc_project", "git_calc_project"])
def test_candidate_uses_exact_baseline(project, request):
    root = request.getfixturevalue(project)
    baseline = capture_baseline(root)
    workspace = create_workspace(baseline)
    try:
        assert capture_baseline(workspace).files == baseline.files
        assert not workspace.resolve().is_relative_to(root.resolve())
    finally:
        remove_workspace(baseline, workspace)


def test_dirty_git_baseline_includes_uncommitted_work(git_calc_project):
    write(git_calc_project / "calc.py", "def add(a, b):\n    return b + a\n")
    write(git_calc_project / "notes_untracked.py", "X = 1\n")
    baseline = capture_baseline(git_calc_project)
    assert baseline.dirty is True
    workspace = create_workspace(baseline)
    try:
        assert capture_baseline(workspace).files == baseline.files
    finally:
        remove_workspace(baseline, workspace)


def test_candidate_changes_only_isolated_workspace(git_calc_project):
    original = tree_fingerprint(git_calc_project)
    baseline = capture_baseline(git_calc_project)
    workspace = create_workspace(baseline)
    try:
        write(workspace / "tests" / "test_new.py", "def test_new():\n    assert 1 + 1 == 2\n")
        (workspace / "calc.py").write_text("def add(a, b):\n    return a + b  # edited\n", encoding="utf-8")
        changes = change_set(baseline, workspace)
    finally:
        remove_workspace(baseline, workspace)
    assert tree_fingerprint(git_calc_project) == original
    assert {(c.path, c.kind) for c in changes} == {
        ("tests/test_new.py", CandidateChangeKind.ADD),
        ("calc.py", CandidateChangeKind.MODIFY),
    }


def test_retirement_candidate_preserves_original(calc_project):
    baseline = capture_baseline(calc_project)
    workspace = create_workspace(baseline)
    try:
        (workspace / "tests" / "test_calc.py").unlink()
        changes = change_set(baseline, workspace)
    finally:
        remove_workspace(baseline, workspace)
    [retire] = changes
    assert retire.kind is CandidateChangeKind.RETIRE_CANDIDATE
    assert retire.original_preserved
    assert retire.original_fingerprint == baseline.files["tests/test_calc.py"]
    assert (calc_project / "tests" / "test_calc.py").exists()


def test_apply_requires_explicit_human_approval(calc_project):
    baseline = capture_baseline(calc_project)
    workspace = create_workspace(baseline)
    try:
        write(workspace / "tests" / "test_new.py", "def test_new():\n    assert 1 + 1 == 2\n")
        changes = change_set(baseline, workspace)
        with pytest.raises(ApprovalRequiredError):
            apply_changes(calc_project, baseline, workspace, changes, approval=None)
        with pytest.raises(ApprovalRequiredError):
            apply_changes(calc_project, baseline, workspace, changes, Approval(frozenset(), "reviewer"))
    finally:
        remove_workspace(baseline, workspace)
    assert not (calc_project / "tests" / "test_new.py").exists()


def test_retirement_never_applies_without_approval(calc_project):
    baseline = capture_baseline(calc_project)
    workspace = create_workspace(baseline)
    try:
        write(workspace / "tests" / "test_new.py", "def test_new():\n    assert 1 + 1 == 2\n")
        (workspace / "tests" / "test_calc.py").unlink()
        changes = change_set(baseline, workspace)
        add = next(c for c in changes if c.kind is CandidateChangeKind.ADD)
        applied = apply_changes(calc_project, baseline, workspace, changes, Approval(frozenset({add.change_id}), "reviewer"))
    finally:
        remove_workspace(baseline, workspace)
    assert [c.change_id for c in applied] == [add.change_id]
    assert (calc_project / "tests" / "test_new.py").exists()
    assert (calc_project / "tests" / "test_calc.py").exists()


def test_approved_retirement_is_applied(calc_project):
    baseline = capture_baseline(calc_project)
    workspace = create_workspace(baseline)
    try:
        (workspace / "tests" / "test_calc.py").unlink()
        changes = change_set(baseline, workspace)
        apply_changes(calc_project, baseline, workspace, changes, Approval(frozenset({changes[0].change_id}), "reviewer"))
    finally:
        remove_workspace(baseline, workspace)
    assert not (calc_project / "tests" / "test_calc.py").exists()


def test_stale_baseline_refuses_apply(calc_project):
    baseline = capture_baseline(calc_project)
    workspace = create_workspace(baseline)
    try:
        (workspace / "tests" / "test_calc.py").write_text("def test_x():\n    assert 3 == 3\n", encoding="utf-8")
        write(workspace / "tests" / "test_new.py", "def test_new():\n    assert 1 + 1 == 2\n")
        changes = change_set(baseline, workspace)
        user_edit = "def test_user():\n    assert 'user' == 'user'\n"
        (calc_project / "tests" / "test_calc.py").write_text(user_edit, encoding="utf-8")
        approval = Approval(frozenset(c.change_id for c in changes), "reviewer")
        with pytest.raises(StaleBaselineError) as excinfo:
            apply_changes(calc_project, baseline, workspace, changes, approval)
    finally:
        remove_workspace(baseline, workspace)
    assert "tests/test_calc.py" in excinfo.value.paths
    # Refusal is atomic: no approved change was partially applied.
    assert (calc_project / "tests" / "test_calc.py").read_text(encoding="utf-8") == user_edit
    assert not (calc_project / "tests" / "test_new.py").exists()


def test_candidate_edited_after_qualification_refuses_apply(calc_project):
    baseline = capture_baseline(calc_project)
    workspace = create_workspace(baseline)
    try:
        write(workspace / "tests" / "test_new.py", "def test_new():\n    assert 1 + 1 == 2\n")
        changes = change_set(baseline, workspace)
        write(workspace / "tests" / "test_new.py", "def test_new():\n    pass\n")
        with pytest.raises(StaleBaselineError):
            apply_changes(calc_project, baseline, workspace, changes, Approval(frozenset({changes[0].change_id}), "reviewer"))
    finally:
        remove_workspace(baseline, workspace)
    assert not (calc_project / "tests" / "test_new.py").exists()


def test_git_worktree_is_cleaned_up(git_calc_project):
    from conftest import git

    def worktrees():
        listing = git(git_calc_project, "worktree", "list", "--porcelain")
        return {line.split(" ", 1)[1] for line in listing.splitlines() if line.startswith("worktree ")}

    baseline = capture_baseline(git_calc_project)
    workspace = create_workspace(baseline)
    try:
        assert workspace.as_posix() in worktrees()
    finally:
        remove_workspace(baseline, workspace)
    assert not workspace.exists()
    assert workspace.as_posix() not in worktrees()


def test_tool_caches_in_linked_dependencies_stay_in_the_copy(tmp_path):
    """Found dogfooding a Vite/Vitest project: linking node_modules whole let Vitest write
    node_modules/.vite/deps/_metadata.json into the audited project through the link, and the
    read-only guard then rejected the whole audit after the run (exit 3, no report)."""
    from assertiva.workspace import is_link, link_installed, remove_tree, tree_fingerprint

    origin = tmp_path / "project"
    (origin / "node_modules" / "vitest").mkdir(parents=True)
    (origin / "node_modules" / "vitest" / "index.js").write_text("export {}", encoding="utf-8")
    (origin / "node_modules" / ".vite" / "deps").mkdir(parents=True)
    (origin / "node_modules" / ".vite" / "deps" / "_metadata.json").write_text("{}", encoding="utf-8")
    (origin / "node_modules" / ".package-lock.json").write_text("{}", encoding="utf-8")
    before = tree_fingerprint(origin)
    copy = tmp_path / "copy"
    copy.mkdir()

    assert link_installed(copy, origin, ["node_modules"], local_only=(".vite",)) == ["node_modules"]

    modules = copy / "node_modules"
    assert modules.is_dir() and not is_link(modules)
    assert is_link(modules / "vitest") and (modules / "vitest" / "index.js").is_file()
    assert (modules / ".package-lock.json").is_file()
    assert not (modules / ".vite").exists()  # the tool recreates its cache in the copy
    (modules / ".vite" / "deps").mkdir(parents=True)
    (modules / ".vite" / "deps" / "_metadata.json").write_text('{"changed": true}', encoding="utf-8")
    remove_tree(copy)

    assert tree_fingerprint(origin) == before  # nothing reached the project, removal followed nothing


def test_dependency_directories_without_caches_are_still_linked_whole(tmp_path):
    from assertiva.workspace import is_link, link_installed

    origin = tmp_path / "project"
    (origin / "node_modules" / "jest").mkdir(parents=True)
    copy = tmp_path / "copy"
    copy.mkdir()
    link_installed(copy, origin, ["node_modules"])
    assert is_link(copy / "node_modules")


def test_node_adapters_keep_their_caches_in_the_copy_through_runnable_copy(tmp_path):
    """The core never names a tool: Node adapters declare the caches they write (Vite, Vitest)."""
    from conftest import commit_all

    from assertiva.adapters.vitest import VitestAdapter
    from assertiva.evidence import local_cache_entries, runnable_copy
    from assertiva.workspace import is_link, remove_tree, tree_fingerprint

    origin = tmp_path / "project"
    write(origin / "package.json", '{"devDependencies": {"vitest": "4.0.0"}}')
    write(origin / ".gitignore", "node_modules/\n")
    write(origin / "node_modules" / "vitest" / "index.js", "")
    write(origin / "node_modules" / ".vite" / "deps" / "_metadata.json", "{}")
    commit_all(origin)  # installed dependencies are ignored, so the copy links them instead of copying
    before = tree_fingerprint(origin)
    assert ".vite" in local_cache_entries([VitestAdapter()])

    copy = runnable_copy(origin, [VitestAdapter()], origin)
    try:
        assert not is_link(copy / "node_modules") and is_link(copy / "node_modules" / "vitest")
        write(copy / "node_modules" / ".vite" / "deps" / "_metadata.json", '{"changed": true}')
    finally:
        remove_tree(copy)
    assert tree_fingerprint(origin) == before


def test_vitest_5_module_cache_stays_in_the_copy(tmp_path):
    """Found dogfooding a TypeScript monorepo on Vitest 5.1: its file-system module cache defaults to
    node_modules/.vitest-cache at the workspace root (DEFAULT_CACHE_DIRNAME in vitest's cli-api). The entry was
    not declared, so the copy linked it and the run wrote 235 cache files into the audited project; the
    read-only guard then stopped the audit (exit 3, no report)."""
    from assertiva.adapters.vitest import VitestAdapter
    from assertiva.evidence import local_cache_entries
    from assertiva.workspace import is_link, link_installed, remove_tree, tree_fingerprint

    assert ".vitest-cache" in local_cache_entries([VitestAdapter()])
    origin = tmp_path / "project"
    write(origin / "node_modules" / "vitest" / "index.js", "")
    write(origin / "node_modules" / ".vite" / "deps" / "_metadata.json", "{}")
    write(origin / "node_modules" / ".vitest-cache" / "0a1b", "cached module")
    before = tree_fingerprint(origin)
    copy = tmp_path / "copy"
    copy.mkdir()
    link_installed(copy, origin, ["node_modules"], local_only=tuple(local_cache_entries([VitestAdapter()])))
    try:
        assert not os.path.lexists(copy / "node_modules" / ".vitest-cache")
        assert is_link(copy / "node_modules" / "vitest")
        write(copy / "node_modules" / ".vitest-cache" / "0a1b", "rewritten by the run")
        write(copy / "node_modules" / ".vitest-cache" / "ffee", "new entry")
    finally:
        remove_tree(copy)
    assert tree_fingerprint(origin) == before


def test_caches_created_by_the_first_run_stay_in_the_copy(tmp_path):
    """A freshly installed node_modules has no cache yet. Linking it whole then let the first run create
    .vite / .vitest-cache inside the project through the link: the declared caches must stay local whether or
    not they already exist."""
    from assertiva.workspace import is_link, link_installed, remove_tree, tree_fingerprint

    origin = tmp_path / "project"
    write(origin / "node_modules" / "vitest" / "index.js", "")
    write(origin / "node_modules" / ".bin" / "vitest", "#!/bin/sh")
    before = tree_fingerprint(origin)
    copy = tmp_path / "copy"
    copy.mkdir()
    assert link_installed(copy, origin, ["node_modules"], local_only=(".vite", ".vitest-cache")) == ["node_modules"]
    modules = copy / "node_modules"
    try:
        assert modules.is_dir() and not is_link(modules)
        assert is_link(modules / "vitest") and is_link(modules / ".bin")
        write(modules / ".vitest-cache" / "0a1b", "created by the first run")
        write(modules / ".vite" / "deps" / "_metadata.json", "{}")
    finally:
        remove_tree(copy)
    assert tree_fingerprint(origin) == before
