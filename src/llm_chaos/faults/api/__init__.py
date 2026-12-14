"""API-layer faults (api.*), executed by the gateway proxy.

Params are in params.py (LC-011). ``rules.py`` holds what an active fault does to a request and
``executors.py`` the executors of api.latency, api.error and api.stream_cut (LC-016), which add
and remove rules in the proxy. api.request_mutation is LC-036.
"""
