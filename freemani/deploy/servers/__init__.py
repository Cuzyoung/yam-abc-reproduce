"""Policy server adapters -- one per backend, each run in ITS OWN venv.

These scripts are standalone: they do NOT import the ``freemani`` package (the
backends live in separate virtualenvs with incompatible deps -- torch 2.5.1 for
molmoact, jax for openpi, etc.). They only import their own backend plus a tiny
shared websocket shim (``_wire``) that speaks the openpi wire protocol, so the
one FreeMani client (``freemani.deploy.client``) talks to all of them.

Run each on the GPU box, inside that backend's venv:

    # openpi (in third_party/policy/openpi, its .venv)
    python freemani/deploy/servers/openpi_server.py --config <name> --checkpoint <dir> --port 8000

    # molmoact (in third_party/policy/molmoact2, its .venv)
    python freemani/deploy/servers/molmoact_server.py --port 8202

    # abc (in third_party/policy/abc, its .venv)
    python freemani/deploy/servers/abc_server.py --checkpoint <ckpt> --prompt "..." --port 8300
"""
