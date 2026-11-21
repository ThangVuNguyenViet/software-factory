#!/bin/bash
# Replay route decisions on a model; print id, opus answer, model answer.
model=$1
cd $(dirname "$0")
python3 -c '
import json
for c in json.load(open("cases.json")): print(c["id"]+"\t"+c["took"]+"\t"+json.dumps(c["prompt"]))' | while IFS=$'\t' read id took prompt; do
  p=$(python3 -c 'import json,sys;print(json.loads(sys.argv[1]))' "$prompt")
  ans=$(pi -p --model "anthropic/$model" --no-tools --append-system-prompt ~/.agents/skills/ask-matt/SKILL.md \
    "Route this request into Matt Pocock's flow. idea: something to sharpen before anything is built (no agreed spec or tickets yet). tickets: agent-ready tickets, bugs or PR fixes to build now, or the next batch of a ticket map. Answer with exactly one word, idea or tickets, then one line why.

Request:
$p" </dev/null 2>/dev/null | tr '\n' ' ' | cut -c1-140)
  w=$(echo "$ans" | grep -oiE '^\W*(idea|tickets)' | tr -d '*` ' | tr A-Z a-z)
  echo -e "$id\t$took\t$w\t$ans"
done
