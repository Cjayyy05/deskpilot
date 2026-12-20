"""Synthetic ticket volume for the DeskPilot demo dashboard.

``demo.generate`` writes believable support tickets for the Larkspoke Goods demo shop.
``demo.replay`` sends them to the agent service. ``demo.fake_service`` is a local stand-in
for that service, used by the tests. Nothing here calls a model API.
"""
