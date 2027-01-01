# The demo

[Back to the documentation index](../README.md)

The picture in the README opens a demo on [mybinder.org](https://mybinder.org), a free public service. Binder builds [`docker/demo/`](../../docker/demo) and starts one container per visitor. Nobody has to sign in, and we run no server.

## How it works

- Binder can only start Jupyter. Jupyter starts [`demo.py`](../../docker/demo/demo.py) and shows it below `/typst/` with `jupyter-server-proxy`.
- `demo.py` starts the editor, creates the account `demo` and imports the project in `docker/demo/sample/`. It signs every request in as `demo`.
- The editor expects to live at `/`. `demo.py` rewrites the addresses in its pages to the path that Binder assigns. If the editor gets a new kind of absolute address, `prefixed()` may have to learn it.

## How it follows the stable release

Binder builds again for every new commit, so the link must not point to `main`. It points to the branch `demo`, which holds only the files of `docker/demo/`, with the digest of the current `stable` image. The workflow `demo` writes this branch when a GitHub Release is published and when `docker/demo/` changes on `main`. Never edit the branch by hand.

Before that, the workflow builds the demo and uses it in a browser with [`check.py`](../../docker/demo/check.py). If the check fails, the demo stays on the previous release. Afterwards it asks Binder to build the new version, so that visitors rarely wait for a build.

## Try it locally

```bash
docker build -t typst-demo docker/demo
docker run --rm -p 127.0.0.1:8888:8888 typst-demo jupyter notebook --ip=0.0.0.0 --ServerApp.base_url=/user/test/ --ServerApp.token=test
```

Open <http://127.0.0.1:8888/user/test/typst/?token=test>, or run the check against it:

```bash
python docker/demo/check.py "http://127.0.0.1:8888/user/test/typst/?token=test"
```

## Limits

Binder ends a session after 10 minutes without activity, and after about six hours in any case. It allows 2 GB of memory per session and 100 sessions of one repository at a time, and it promises no availability. It also blocks most outgoing connections: paper search, citation lookup and `@preview` packages that go through the server fail in the demo. Files with `#` or `?` in their name do not work, because `jupyter-server-proxy` does not pass these characters on correctly. See its [usage guidelines](https://mybinder.readthedocs.io/en/latest/about/user-guidelines.html).
