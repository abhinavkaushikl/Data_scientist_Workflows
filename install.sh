#!/usr/bin/env bash
# Install every datascientist-agents plugin, with its agents, skills, guard hooks and MCP server, in one command.
#
#   curl -fsSL https://raw.githubusercontent.com/abhinavkaushikl/Data_scientist_Workflows/main/install.sh | bash
#   ./install.sh                          # from a clone: installs that checkout, so your edits load in place
#   ./install.sh --scope project          # only for the project in the current folder (.claude/settings.json)
#   bash -s -- --scope project            # the same, through curl: curl ... | bash -s -- --scope project
#
# Options: --scope user|project|local (default user), --source <owner/repo, git URL or path>.
# Safe to run again: it refreshes the marketplace, updates installed plugins, re-enables disabled ones and
# installs any plugin added since. The plugin list comes from the marketplace, so it never goes stale.
# Needs Claude Code (`claude`) and python3. It checks the Python packages the agents' scripts use, and installs none.
# It also writes the `ds-pipeline` command to ~/.local/bin (or $DS_BIN_DIR): one command that runs every stage in turn.
set -euo pipefail

# Wrapped in a function so that bash reads the whole script before running any of it (curl | bash).
main() {
  REPO="abhinavkaushikl/Data_scientist_Workflows"
  MARKETPLACE="datascientist-agents"
  SCOPE="user"
  SOURCE=""

  while [[ $# -gt 0 ]]; do
    case "$1" in
      --scope) SCOPE="${2:?--scope needs user, project or local}"; shift 2 ;;
      --source) SOURCE="${2:?--source needs owner/repo, a git URL or a path}"; shift 2 ;;
      -h|--help) sed -n '2,13p' "$0" 2>/dev/null | sed 's/^# \{0,1\}//'; exit 0 ;;
      *) echo "Unknown option: $1 (try --help)" >&2; exit 2 ;;
    esac
  done
  case "$SCOPE" in user|project|local) ;; *) echo "--scope must be user, project or local" >&2; exit 2 ;; esac

  for cmd in claude python3; do
    command -v "$cmd" >/dev/null 2>&1 || {
      echo "Missing '$cmd'. Install Claude Code (https://claude.com/claude-code) and Python 3, then run this again." >&2
      exit 1
    }
  done

  # Run from a clone: install that checkout. Run through curl: install from GitHub.
  if [[ -z "$SOURCE" ]]; then
    here="$(cd "$(dirname "${BASH_SOURCE[0]:-.}")" 2>/dev/null && pwd || true)"
    if [[ -n "$here" && -f "$here/.claude-plugin/marketplace.json" && -f "$here/install.sh" ]]; then
      SOURCE="$here"
    else
      SOURCE="$REPO"
    fi
  fi

  echo "==> Adding the $MARKETPLACE marketplace from $SOURCE ($SCOPE scope)"
  claude plugin marketplace add "$SOURCE" --scope "$SCOPE" </dev/null
  claude plugin marketplace update "$MARKETPLACE" </dev/null >/dev/null

  # Every plugin the marketplace lists, with its state: "new", "installed" or "disabled".
  plugins="$(claude plugin list --available --json </dev/null | python3 -c '
import json, sys
m = sys.argv[1]
d = json.load(sys.stdin)
for p in d.get("installed", []):
    if p["id"].endswith("@" + m):
        print(p["id"], "installed" if p.get("enabled") else "disabled")
for p in d.get("available", []):
    if p.get("marketplaceName") == m:
        print(p["pluginId"], "new")
' "$MARKETPLACE")"

  if [[ -z "$plugins" ]]; then
    echo "The $MARKETPLACE marketplace lists no plugins. Check the source: $SOURCE" >&2
    exit 1
  fi

  echo "==> Installing $(printf '%s\n' "$plugins" | wc -l | tr -d ' ') plugins"
  while read -r id state; do
    # A project or local install must be written to that scope's settings even if the user has the plugin already.
    [[ "$SCOPE" != user ]] && state=new
    case "$state" in
      new)      claude plugin install "$id" --scope "$SCOPE" </dev/null ;;
      disabled) claude plugin update "$id" </dev/null >/dev/null && claude plugin enable "$id" </dev/null ;;
      *)        claude plugin update "$id" </dev/null >/dev/null && echo "✔ $id was installed already; updated to the marketplace's version" ;;
    esac
  done <<< "$plugins"

  # The agents' own scripts run on the system python3. numpy is required; the rest are optional.
  echo "==> Checking Python packages"
  missing=""
  python3 -c 'import numpy' 2>/dev/null || missing="numpy"
  if [[ -n "$missing" ]]; then
    echo "    MISSING numpy: the EDA and decisive agents need it. Run: python3 -m pip install numpy"
  else
    echo "    numpy: ok"
  fi
  python3 -c 'import sqlalchemy' 2>/dev/null && echo "    sqlalchemy: ok" \
    || echo "    sqlalchemy: not installed (optional: the data connector needs it only for SQL databases beyond SQLite)"

  # ds-pipeline finds the installed orchestrator at run time, so a plugin update never leaves it on an old copy.
  BIN_DIR="${DS_BIN_DIR:-$HOME/.local/bin}"
  echo "==> Adding the ds-pipeline command to $BIN_DIR"
  mkdir -p "$BIN_DIR"
  cat > "$BIN_DIR/ds-pipeline" <<'LAUNCHER'
#!/usr/bin/env bash
# ds-pipeline: runs the datascientist-agents pipeline end to end. Written by install.sh; run install.sh to update.
dir="$(claude plugin list --json </dev/null 2>/dev/null | python3 -c '
import json, sys
d = json.load(sys.stdin)
for p in (d if isinstance(d, list) else d.get("installed", [])):
    if p["id"].startswith("pipeline-orchestrator@") and p.get("enabled"):
        print(p.get("readFromFolder") or p["installPath"])
        break
')"
if [[ -z "$dir" || ! -f "$dir/scripts/orchestrate.py" ]]; then
  echo "The pipeline-orchestrator plugin isn't installed or enabled. Run install.sh again." >&2
  exit 1
fi
exec python3 "$dir/scripts/orchestrate.py" "$@"
LAUNCHER
  chmod +x "$BIN_DIR/ds-pipeline"

  cat <<'DONE'

Done. Every agent, skill, guard hook and the db-catalog MCP server is active.
Go to your project folder and start the whole pipeline with one command:

  ds-pipeline "Describe your problem here"

It runs every stage in turn and asks you each agent's questions in the terminal. /quit pauses it;
ds-pipeline (with no problem) carries on where it stopped, and ds-pipeline --status shows where a run is.
DONE
  case ":$PATH:" in
    *":$BIN_DIR:"*) ;;
    *) echo
       echo "Note: $BIN_DIR isn't on your PATH. Add it to your shell profile, for example:"
       echo "  echo 'export PATH=\"$BIN_DIR:\$PATH\"' >> ~/.zshrc"
       echo "or run the command by its full path: $BIN_DIR/ds-pipeline" ;;
  esac
}

main "$@"
