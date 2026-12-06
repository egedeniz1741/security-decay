"""CWE-489: the debugger left on. Parsed by Semgrep only; never imported or run."""

from flask import Flask

app = Flask(__name__)


def bad_run_debug():
    app.run(debug=True)


def bad_run_host_port_debug():
    app.run(host="0.0.0.0", port=5000, debug=True)


def bad_debug_attribute():
    app.debug = True


def bad_debug_config():
    app.config["DEBUG"] = True


def bad_debug_config_update():
    app.config.update(DEBUG=True)
