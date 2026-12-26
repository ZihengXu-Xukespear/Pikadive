import pytest
from skydive_agent.actions.parser import parse_action_line


@pytest.mark.parametrize("line", ["click(84,13)", "click( 84, 13 )", "CLICK(84,13)"])
def test_click_variants(line):
    cmd = parse_action_line(line)
    expected = parse_action_line("click 84 13")
    assert cmd is not None and expected is not None
    assert cmd.verb == "click" and cmd.args == expected.args


@pytest.mark.parametrize("line", ["click(501, -1)", "click(2,3) then click(4,5)",
                                   "[44, 55]", "(90,40)", "click(1001,1000)",
                                   "click(1 + 2, 3)", "click(4,5,'right')"])
def test_no_implicit_click(line):
    assert parse_action_line(line) is None
