import sys

from bench import run, save

verb = sys.argv[1] if len(sys.argv) > 1 else ""
sys.exit((save if verb in save.VERBS else run).main())
