import sys

from bench import prune, run, save

verb = sys.argv[1] if len(sys.argv) > 1 else ""
sys.exit((prune if verb == "prune" else save if verb in save.VERBS else run).main())
