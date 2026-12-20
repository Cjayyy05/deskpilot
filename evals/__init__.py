"""DeskPilot evals: the golden set, its graders, the runner and the scorecard.

Nothing in this package imports the shop pipeline at import time. The runner takes any
``Callable[[TicketInput], TicketResult]``; the command line loads the real pipeline only when
asked to, inside a function. See ``evals/README.md``.
"""
