# -*- coding: utf-8 -*-
"""一键启动：python3 run.py [--port 8770]"""

import sys

from app.server import main

if __name__ == "__main__":
    sys.exit(main())
