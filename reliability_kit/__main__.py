import sys
if len(sys.argv)>1 and sys.argv[1]=="gui":
    from .gui import main
    raise SystemExit(main(sys.argv[2:]))
from .core import main
raise SystemExit(main())
