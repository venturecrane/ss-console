# Sourced by the hooks. `need_tool vitest` puts the nearest installed packages
# that hold it on PATH, or refuses by name.
#
# It looks where Node itself looks for an import: this tree's node_modules, then
# each folder above. A worktree under .claude/worktrees/ that never ran an
# install so uses the primary checkout's packages, while the tests still run
# from, and read, this tree. A worktree kept anywhere else finds none and is
# refused, because its tests could not load their imports either.
need_tool() {
  dir=$PWD
  while [ ! -x "$dir/node_modules/.bin/$1" ]; do
    if [ -z "$dir" ]; then
      echo "${0##*/}: refused, $1 is not installed in $PWD or any folder above it, so this hook's checks cannot run. Run npm ci in this tree or in the primary checkout and try again." >&2
      exit 1
    fi
    dir=${dir%/*}
  done
  PATH="$dir/node_modules/.bin:$PATH"
  export PATH
}
