"""
EMSO -- RF Transmitter Locator (pywebview dashboard).

Run from the ui/ folder, with the project venv active:
    python app.py
Add --debug to open the browser dev tools.
"""
import os
import sys

import webview

from api import Api

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    api = Api()
    window = webview.create_window(
        "EMSO — RF Transmitter Locator",
        url=os.path.join(HERE, "web", "index.html"),
        js_api=api, width=1440, height=900, min_size=(1100, 700),
        background_color="#0d141f")
    api._set_window(window)
    webview.start(debug="--debug" in sys.argv)


if __name__ == "__main__":
    main()
