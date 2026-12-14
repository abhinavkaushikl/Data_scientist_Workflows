# hitl_lib.sh: drives a headless agent through its two human-feedback checkpoints, for the test harnesses.
#
# The caller defines agent_turn, which runs one `claude -p` turn in the run folder and prints the agent's
# reply: with "first" as its second argument it starts the session (--session-id), otherwise it resumes it
# (--resume). Then:
#
#   source "$REPO_DIR/test/hitl_lib.sh"
#   HITL_CP1="what the test's user says at checkpoint 1"
#   HITL_CP2=("reply to the first checkpoint 2 message" "reply if it asks again")
#   hitl_run "$RUN_DIR" "$PROMPT"
#
# A turn whose message contains "Checkpoint 1 of 2" gets HITL_CP1 (and "No additional input, proceed." if it
# asks again); one with "Checkpoint 2 of 2" gets the next HITL_CP2 reply, then HITL_FINAL. A turn with neither
# ends the run. Each turn leaves turn-NN.md (the agent's message), turn-NN.files (every file in the run folder
# after it) and user-NN.txt (the reply sent). The last message is also copied to agent-output.md, and the file
# list before the first turn to .hitl-before. test/hitl_check.py reads all of these.

HITL_FINAL="${HITL_FINAL:-No further changes. Please finalize.}"
HITL_MAX="${HITL_MAX:-7}"

hitl_snapshot() { (cd "$1" && find . -type f -not -path '*/.*' | sed 's|^\./||' | sort); }

hitl_run() {
  local run=$1 prompt=$2 n=1 reply answer cp1_sent=0 cp2_i=0 tag
  hitl_snapshot "$run" > "$run/.hitl-before"
  reply="$(agent_turn "$prompt" first)"
  while :; do
    tag=$(printf %02d "$n")
    printf '%s\n' "$reply" > "$run/turn-$tag.md"
    hitl_snapshot "$run" > "$run/turn-$tag.files"
    if printf '%s' "$reply" | grep -q "Checkpoint 1 of 2"; then
      if (( cp1_sent == 0 )); then answer="$HITL_CP1"; cp1_sent=1; else answer="No additional input, proceed."; fi
    elif printf '%s' "$reply" | grep -q "Checkpoint 2 of 2"; then
      answer="${HITL_CP2[$cp2_i]-$HITL_FINAL}"; cp2_i=$(( cp2_i + 1 ))
    else
      break
    fi
    (( n >= HITL_MAX )) && { echo "Stopped after $n turns without finishing." >&2; break; }
    printf '%s\n' "$answer" > "$run/user-$tag.txt"
    echo "Turn $n ended at a checkpoint; replying: $answer"
    n=$(( n + 1 ))
    reply="$(agent_turn "$answer")"
  done
  printf '%s\n' "$reply" > "$run/agent-output.md"
  echo "Finished after $n turns."
}
