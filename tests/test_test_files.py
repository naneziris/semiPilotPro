"""Which task a test file belongs to (Loop.refs_in): by the names of its tests."""
import pytest

from semipilot.orchestrator import Loop


def refs(text, *tasks, checks=("tests",)):
    loop = Loop.__new__(Loop)
    loop.cfg = {"checks": [{"name": c} for c in checks]}
    loop.plan = {"tasks": [{"id": f"T{i}", "acceptance_checks": list(t)} for i, t in enumerate(tasks, 1)]}
    return loop.refs_in(text)


@pytest.mark.parametrize("line", ["def test_save():", "  it('save: keeps the set', () => {", 'test("save", async () => {', "func Test_save(t *testing.T) {",
                                  '  t.Run("save", func(t *testing.T) {', "    'save: a very long name on its own line',", '@DisplayName("save")', "fn save() {"])
def test_a_ref_in_the_name_of_a_test_counts(line):
    assert refs(f"// open is another thing\n{line}\n  open()\n", ["save"], ["open"]) == {"save"}


def test_the_longest_ref_counts():
    assert refs("def test_add_twice():\n", ["test_add"], ["test_add_twice"]) == {"test_add_twice"}
    assert refs("def test_add_works():\n", ["test_add"], ["test_add_twice"]) == {"test_add"}
    assert refs("it('AC10 opens')\n", ["AC1"], ["AC10"]) == {"AC10"}


def test_without_a_test_name_the_whole_text_counts_and_a_check_is_no_ref():
    assert refs("# covers save\nx = 1\n", ["save"], ["open"]) == {"save"}
    assert refs("def test_tests():\n", ["tests"]) == set()
