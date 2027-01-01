# The demo

[Back to the documentation index](../README.md)

The picture in the README opens <https://fl-grtg.github.io/filigree/demo/>. That page starts a demo on [mybinder.org](https://mybinder.org), a free public service. Binder builds [`docker/demo/`](../../docker/demo) and starts one container per visitor. Nobody has to sign in, and we run no server.

## How it works

- Binder can only start Jupyter. Jupyter starts [`demo.py`](../../docker/demo/demo.py) and shows it below `/typst/` with `jupyter-server-proxy`.
- `demo.py` starts the editor, creates the account `demo` and imports the project in `docker/demo/sample/`. It signs every request in as `demo`.
- The editor expects to live at `/`. `demo.py` rewrites the addresses in its pages to the path that Binder assigns. If the editor gets a new kind of absolute address, `prefixed()` may have to learn it.

## The page that starts it

[`pages/demo/index.html`](../../pages/demo/index.html) asks Binder for a session, shows the progress and then opens the editor. The link works from anywhere, and every visit starts a session of its own.

- The workflow `pages` publishes the folder `pages/` on GitHub Pages when it changes on `main`. In the repository settings, the source of Pages must be "GitHub Actions".
- The browser of the visitor talks to the [API of Binder](https://binderhub.readthedocs.io/en/latest/api.html) directly. Binder allows each IP address about 10 such starts per hour, so a server of ours in between would soon reach the limit.
- Binder reports almost nothing while a session starts. The progress bar follows the usual duration.
- If the start fails, the page offers another try and the link to Binder's own page, which has no such limit: <https://mybinder.org/v2/gh/fl-grtg/filigree/demo?urlpath=typst/>.
- `icon.png` is a link to the icon of the editor, so the two stay the same.

To look at the page, run `python -m http.server -d pages` and open <http://localhost:8000/demo/>. It starts a real session.

## How it follows the stable release

Binder builds again for every new commit, so the link must not point to `main`. It points to the branch `demo`, which holds only the files of `docker/demo/`, with the digest of the current `stable` image. The workflow `demo` writes this branch when a GitHub Release is published and when `docker/demo/` changes on `main`. Never edit the branch by hand.

Before that, the workflow builds the demo and uses it in a browser with [`check.py`](../../docker/demo/check.py). If the check fails, the demo stays on the previous release. Afterwards it asks Binder to build the new version, so that visitors rarely wait for a build.

A release starts the workflow `demo` while `ci` is still publishing the image. The workflow therefore waits until `stable` is the image of the new release. If that takes longer than 15 minutes, it fails; run it again by hand once the image is published.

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
