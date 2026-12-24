import sys

from bench import prune, run, save, why

verb = sys.argv[1] if len(sys.argv) > 1 else ""
of = {"prune": prune, "why": why, **dict.fromkeys(save.VERBS, save)}
sys.exit(of.get(verb, run).main())
