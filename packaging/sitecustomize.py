"""Windows: makes a double-click on "Chess Review.exe" start the app.

That file is Python's own pythonw.exe with another name. It keeps the signature of the Python Software Foundation, so
Windows knows who made it (a program we build ourselves would be unsigned and unknown). Python imports this file when it
starts; without anything else on the command line, it runs launch.py.
"""
import os
import sys

if os.path.basename(sys.executable).lower() == "chess review.exe" and len(sys.orig_argv) == 1:
    sys.path.insert(0, os.path.dirname(sys.executable))
    code = 0
    try:
        import launch
        launch.main([])
    except SystemExit as e:
        code = e.code if isinstance(e.code, int) else 1
    os._exit(code)
