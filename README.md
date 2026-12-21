# JSON API

Install Python 3.14, its virtual environment support, and GNU Make. On Debian
or Ubuntu, if these packages are available from your configured repositories, run

```bash
sudo apt update
sudo apt install make python3.14 python3.14-venv
```

## VS Code

Open `toilet-test.code-workspace` in VS Code and install the recommended Python
extensions when prompted. Select **Run and Debug**, choose **Backend: debug**,
and press F5. The setup task creates `.venv` and installs the dependencies
before the debugger starts. Open http://127.0.0.1:8000/ to see the response.

The workspace configures new integrated terminals to activate `.venv`
automatically. The environment must exist first, so on a fresh checkout run
**Tasks: Run Task** and choose **Backend: install dependencies**, then open a
new terminal. If VS Code previously selected another interpreter for this
workspace, use **Python: Select Interpreter** and choose `.venv/bin/python`,
then open a new terminal. Reload the VS Code window if activation settings have
just changed. Verify activation with `which python`.

You can also choose **Backend: run** from **Tasks: Run Task** for a server that
reloads when code changes. The commands below and the workspace assume a
Unix-like environment, including Linux, macOS, or WSL.

## Terminal setup

From the repository root, create the virtual environment, install pip in it,
and install the pinned dependencies with

```bash
make venv
make pip
make install
```

Run the backend with

```bash
make run
```

The root endpoint returns the JSON stored as `data.json` in S3. For local
use, set `S3_BUCKET` to the bucket name and configure AWS credentials with
permission to read and write that object before starting the server. For example, use
`export S3_BUCKET=your-bucket-name` and an AWS profile in your terminal.
The VS Code debugger inherits environment variables from VS Code's process.

Open [the root endpoint](http://127.0.0.1:8000/) to read the object, or
[API documentation](http://127.0.0.1:8000/docs). The endpoint returns HTTP 503
if the bucket is not configured, the object cannot be read, or its contents are
not valid JSON. Press Ctrl+C to stop the server.

Run `make upgrade-pip` to update pip in the virtual environment. Run
`make install` after changing `backend/requirements.txt`. Dependency versions
are pinned for reproducible direct dependencies. To update them, change the
pins deliberately and run `make install` again. `make PYTHON=python3.14 run`
selects the Python executable used when creating a new environment.

See [AWS Lambda deployment](AWS.md) for cloud setup.

To save an utterance, initialize `data.json` with an empty JSON array (`[]`),
then send a request to the API.

```bash
curl -X POST http://127.0.0.1:8000/utterances \
  -H 'Content-Type: application/json' \
  -d '{"utterance":"Hello"}'
```

The file will contain `[ {"utterance": "Hello"} ]`. Existing JSON must be a
list of objects. A different shape returns HTTP 409 and is left unchanged.
The deployed endpoint is public, so anyone with its URL can add entries.
