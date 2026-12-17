"""Which key presses the gate lets by without asking the online checker."""
from freefall.commands import parse_line
from freefall.safety.gate import SAFE_COMBOS, SafetyGate


def checked(keys):
    return SafetyGate().needs_risk_check(parse_line("press " + keys))


def test_new_safe_combos_skip_the_online_check():
    for keys in ("option+left", "shift+option+right", "cmd+left", "shift+cmd+right", "control+down", "control+left", "control+right",
                 "control+cmd+shift+3", "control+cmd+shift+4", "control+cmd+q", "control+cmd+space", "cmd+option+h", "cmd+m", "cmd+h"):
        assert not checked(keys), keys


def test_no_delete_combo_is_safe():
    assert not any({"delete", "forwarddelete"} & combo for combo in SAFE_COMBOS)
    for keys in ("option+delete", "cmd+option+delete", "option+forwarddelete", "cmd+up", "cmd+down"):
        assert checked(keys), keys
