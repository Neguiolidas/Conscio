import json
import sys

if not sys.platform.startswith("linux"):
    print(json.dumps({"ok": False, "error": {"code": "commons_unsupported",
          "message": f"Conscio Commons is Linux only (this platform: {sys.platform})",
          "retryable": False}}))
    raise SystemExit(1)

from .cli import main

raise SystemExit(main())
