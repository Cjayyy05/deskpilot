"""Phase 0 placeholder. Replace with real tests from Phase 1 on."""

import sys


def test_python_version_is_313():
    # tau-bench supports Python >=3.12,<3.14; the project pins 3.13.
    assert sys.version_info[:2] == (3, 13)


def test_agent_packages_import():
    import agent.core
    import agent.domains.shop
    import agent.service

    assert agent.core.__doc__
    assert agent.domains.shop.__doc__
    assert agent.service.__doc__
