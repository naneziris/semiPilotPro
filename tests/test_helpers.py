"""0.10: the test-writer may write shared helpers, and leaves nothing behind."""
from conftest import ADD_OK, MUL_OK, TEST_FILE_GOOD, TEST_FILE_MUL, step, write
from semipilot.config import load_config

HELPER = "def pair():\n    return 2, 3\n# test_mul uses this\n"
USES = "from tests.helpers.numbers import pair\n\n"


def go(h, *more):
    h.cfg["tests"]["patterns"] = ["**/test_*.py", *h.cfg["tests"]["helpers"]]
    h.scenario(test_writer=[step(actions=[write("tests/test_calc.py", USES + TEST_FILE_GOOD), write("tests/test_mul.py", USES + TEST_FILE_MUL),
                                          write("tests/helpers/numbers.py", HELPER), *more])])
    return h.run(skip_questions=True)[1]


def test_a_helper_stays_is_locked_and_is_nobodys_test(hsc):
    assert go(hsc) == "completed", hsc.progress()["stop_detail"]
    p = hsc.progress()
    assert "tests/helpers/numbers.py" in p["test_lock"] and not any("non-test" in w or "several tasks" in w for w in p["warnings"])
    assert set(p["red_check"].values()) == {"red"}
    prompt = next(c["prompt"] for c in hsc.calls() if "You are the test-writer" in c["prompt"])
    assert "test-helpers/" in prompt and "(none yet)" in prompt


def test_the_next_change_is_told_what_is_there(hsc):
    (hsc.repo / "tests/helpers").mkdir(parents=True)
    (hsc.repo / "tests/helpers/db.ts").write_text("export async function signedIn() {}\nexport const TESTER = 1;\nconst own = 2;\n")
    hsc.git("add", "-A")
    hsc.git("commit", "-q", "-m", "a helper")
    assert go(hsc) == "completed"
    prompt = next(c["prompt"] for c in hsc.calls() if "You are the test-writer" in c["prompt"])
    assert "- `tests/helpers/db.ts`: signedIn, TESTER\n" in prompt


def test_leftovers_go_and_the_report_says_so(hsc):
    assert go(hsc, write("tests/test_zz_scratch.py", "def test_nothing():\n    pass\n")) == "completed"
    assert not (hsc.repo / "tests/test_zz_scratch.py").exists()
    assert any("tests/test_zz_scratch.py" in w for w in hsc.progress()["warnings"])


def test_a_project_with_its_own_patterns_has_the_helpers_too(tmp_path):
    (tmp_path / ".semipilot").mkdir()
    (tmp_path / ".semipilot/config.yaml").write_text('tests:\n  patterns: ["**/*.test.ts"]\n')
    assert "tests/helpers/**" in load_config(tmp_path)["tests"]["patterns"]
    (tmp_path / ".semipilot/config.yaml").write_text('tests:\n  patterns: ["**/*.test.ts"]\n  helpers: []\n')
    assert load_config(tmp_path)["tests"]["patterns"] == ["**/*.test.ts"]
