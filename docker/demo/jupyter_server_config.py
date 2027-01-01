# Jupyter shows the editor below <its own address>/typst/
c.ServerProxy.servers = {  # noqa: F821 (Jupyter defines c)
    "typst": {"command": ["/usr/local/bin/python3", "/opt/demo/demo.py", "{port}"], "timeout": 90},
}
