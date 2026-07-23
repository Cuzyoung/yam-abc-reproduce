"""Unified policy deployment for the YAM station.

One transport-agnostic client (this package) drives the robot from any policy
server that speaks the FreeMani observation/action contract (see ``contract``).
Each policy backend (openpi, molmoact, abc) is hosted by its own server process
in its own virtualenv on the GPU box; the client here never imports torch/jax
and is identical regardless of which policy it talks to.

Client side (runs in the FreeMani env, on the robot host):
    from freemani.deploy.client import WebsocketPolicyClient
    from freemani.deploy.loop import DeployLoop

Server side (each runs in its backend's venv, on the GPU box):
    freemani/deploy/servers/openpi_server.py
    freemani/deploy/servers/molmoact_server.py
    freemani/deploy/servers/abc_server.py

See freemani/deploy/README.md for the end-to-end deployment story.
"""

from __future__ import annotations

__all__ = ["contract", "client", "loop"]
