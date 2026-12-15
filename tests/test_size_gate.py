import json
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _run(cmd, cwd, text=""):
    return subprocess.run(cmd, check=False, cwd=cwd, input=text, capture_output=True, text=True).returncode


def test_file_length_gate_lets_a_listed_file_shrink_never_grow(tmp_path):
    (tmp_path / "scripts").mkdir()
    _run(["git", "init", "-q"], tmp_path)

    def verdict(listed, lines):
        (tmp_path / "scripts" / "file-length.json").write_text(json.dumps(listed))
        (tmp_path / "mod.py").write_text("x = 1\n" * lines)
        return _run(["node", str(ROOT / "scripts" / "file-length.mjs")], tmp_path)

    assert verdict({}, 500) == 0
    assert verdict({}, 501) == 1
    assert verdict({"mod.py": 600}, 600) == 0
    assert verdict({"mod.py": 600}, 550) == 0
    assert verdict({"mod.py": 600}, 601) == 1


def _complexity(tmp_path, listed, py="", swift=""):
    (tmp_path / "scripts").mkdir(exist_ok=True)
    (tmp_path / "app" / "Sources").mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "app" / ".swiftlint.yml", tmp_path / "app")
    (tmp_path / "scripts" / "complexity.json").write_text(json.dumps(listed))
    (tmp_path / "mod.py").write_text(py)
    (tmp_path / "app" / "Sources" / "old.swift").write_text(swift)
    return _run(["node", str(ROOT / "scripts" / "complexity.mjs")], tmp_path)


def _py(name, branches):
    return f"def {name}(x):\n" + "".join(f"    if x == {i}:\n        return {i}\n" for i in range(branches)) + "    return 0\n\n"


def _swift(name, branches):
    return f"func {name}(_ x: Int) -> Int {{\n" + "".join(f"    if x == {i} {{ return {i} }}\n" for i in range(branches)) + "    return 0\n}\n"


def test_a_listed_python_function_may_shrink_never_grow_and_a_new_one_stays_under_10(tmp_path):
    listed = {"mod.py::f": 13}
    assert _complexity(tmp_path, listed, _py("f", 12)) == 0
    assert _complexity(tmp_path, listed, _py("f", 11)) == 0
    assert _complexity(tmp_path, listed, _py("f", 14)) == 1
    assert _complexity(tmp_path, listed, _py("f", 12) + _py("g", 11)) == 1
    assert _complexity(tmp_path, listed, _py("f", 12) + _py("g", 9)) == 0


def test_a_listed_swift_function_may_shrink_never_grow_and_a_new_one_stays_under_10(tmp_path):
    listed = {"app/Sources/old.swift::func old(_ x: Int) -> Int {": 15}
    assert _complexity(tmp_path, listed, swift=_swift("old", 14)) == 0
    assert _complexity(tmp_path, listed, swift=_swift("old", 12)) == 0
    assert _complexity(tmp_path, listed, swift=_swift("old", 16)) == 1
    assert _complexity(tmp_path, listed, swift=_swift("old", 14) + _swift("new", 11)) == 1
    assert _complexity(tmp_path, {}, swift=_swift("old", 9)) == 0


def test_an_inline_noqa_does_not_hide_a_complex_python_function(tmp_path):
    for noqa in ("# noqa: C901", "# noqa"):
        py = _py("f", 12).replace("def f(x):\n", f"def f(x):  {noqa}\n", 1)
        assert _complexity(tmp_path, {}, py) == 1


def test_an_inline_swiftlint_disable_does_not_hide_a_complex_swift_function(tmp_path):
    for directive in ("// swiftlint:disable cyclomatic_complexity\n", "// swiftlint:disable:next cyclomatic_complexity\n", "// swiftlint:disable all\n"):
        assert _complexity(tmp_path, {}, swift=directive + _swift("old", 12)) == 1
    this = _swift("old", 12).replace("{\n", "{ // swiftlint:disable:this cyclomatic_complexity\n", 1)
    assert _complexity(tmp_path, {}, swift=this) == 1


def test_an_ignore_file_does_not_hide_a_complex_python_function(tmp_path):
    (tmp_path / ".ignore").write_text("mod.py\n")
    assert _complexity(tmp_path, {}, _py("f", 12)) == 1
