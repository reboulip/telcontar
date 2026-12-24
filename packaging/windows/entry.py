"""PyInstaller entry point for the frozen ``tct`` build."""

import multiprocessing

from telcontar.cli.main import main

if __name__ == "__main__":
    # A frozen exe re-launches itself for any spawned child process: this call routes the child
    # to its own work instead of starting a second tct. It must run first.
    multiprocessing.freeze_support()
    main()
