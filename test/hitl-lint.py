#!/usr/bin/env python3
"""Lint: every agent prompt carries the human-in-the-loop module, word for word where it must be.

    python3 test/hitl-lint.py

For each user-facing agent (every agent file except the decisive agent's four analysts) it checks:
  - the "Human feedback checkpoints (mandatory)" section, with both marker lines and checkpoint 1's question;
  - checkpoint 2's question, exactly as the module fixes it;
  - the feedback record and its six top-level keys, plus the U id, kinds and statuses;
  - the rules: no work before checkpoint 1, silence is not approval, never claim an approval not given;
  - what to do when started as a delegated subagent.
The analysts must say they don't talk to the user and may read the lead's record. Every skill that starts an
agent must not call it autonomous or promise no back-and-forth. Standard library only.
"""
import glob
import os
import re
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "test"))
import hitl_check as H  # noqa: E402

ANALYSTS = {"criteria-analyst", "performance-analyst", "robustness-analyst", "operations-analyst"}
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + ("" if ok or not detail else f"  ({detail})"))


def main():
    agents = sorted(glob.glob(os.path.join(REPO, "plugins", "*", "agents", "*.md")))
    for p in agents:
        name = os.path.basename(p)[:-3]
        text = open(p).read()
        rel = os.path.relpath(p, REPO)
        print(rel)
        if name in ANALYSTS:
            check("says it doesn't talk to the user: the lead runs the checkpoints",
                  "You don't talk to the user" in text and "the lead runs the checkpoints" in text)
            check("may read the lead's human_feedback.json", "human_feedback.json" in text)
            continue
        flat = re.sub(r"\s+", " ", text)
        check("has the 'Human feedback checkpoints (mandatory)' section",
              re.search(r"^#{2,3} Human feedback checkpoints \(mandatory\)$", text, re.M))
        check("marks checkpoint 1 with its line", "**Checkpoint 1 of 2 · before I start**" in text)
        check("marks checkpoint 2 with its line", "**Checkpoint 2 of 2 · before I finalize**" in text)
        m = re.search(r"Checkpoint 1 of 2, before you start\.\*\*.*?\n\n> (.+?)\n", text, re.S)
        check("gives checkpoint 1 one question, as a quote", m and m.group(1).strip().endswith("?"), m and m.group(1)[:80])
        check("asks checkpoint 2's question exactly", H.CP2_QUESTION in flat)
        check("the record has its six top-level keys", all(f'"{k}"' in text for k in H.TOP))
        check("both checkpoints have their fields",
              all(f'"{k}"' in text for k in set(H.CP1_KEYS) | set(H.CP2_KEYS)))
        check("user input is kept verbatim, classified and numbered",
              '"verbatim"' in text and all(k in text for k in H.KINDS) and "U1, U2" in text)
        check("does no work before checkpoint 1", "Do no substantive work until the user replies" in text)
        check("silence is not approval", "Silence or an ambiguous reply is not approval" in text)
        check("never claims an approval that wasn't given", "Never write that the user approved something they didn't" in text)
        check("never drops a contribution", "Never discard a contribution" in text)
        check("says what to do as a delegated subagent", "If you were started as a delegated subagent" in text)
        check("the description mentions the two pauses",
              re.search(r"^description:.*(?:pauses for the (?:user|client) twice|two (?:human feedback )?checkpoints|checkpoint)",
                        text, re.M | re.I))

    skills = sorted(glob.glob(os.path.join(REPO, "plugins", "*", "skills", "*", "SKILL.md")))
    print("skills")
    for p in skills:
        text = open(p).read()
        bad = re.findall(r"(?i)\b(?:fully )?autonomous\b|no back-and-forth|without asking|asks? nothing|no questions", text)
        check(f"{os.path.relpath(p, REPO)} doesn't promise an agent that never asks", not bad, bad)

    print(f"\n{sum(results)}/{len(results)} passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
