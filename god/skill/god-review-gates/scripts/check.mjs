#!/usr/bin/env node
// Checks that an artifact is the one assemble.mjs built from this approval, and that the approval still makes the PR
// merge-ready: live head and base match, evidence hashes match, the UI visual verdict passed at three widths, and the
// approval belongs to the PR's last counted review round with no round in flight.
//
//   check.mjs --approval <state>/approvals/<key>.json --artifact <artifact.md|html>
//
// Exit 0 always (advisory since 2026-12-03): problems are printed as an advisory, never refused. item-needs-you.mjs runs the same check (lib/approval.mjs checkArtifact) before any PR Decision card.
import { die, parseArgs, stateDir, warn } from './lib/io.mjs';
import { checkArtifact } from './lib/approval.mjs';

const a = parseArgs(process.argv.slice(2));
if (!a.approval || !a.artifact) die('check needs --approval --artifact', 2);
const p = checkArtifact(stateDir(), a.approval, a.artifact);
if (p.length) { warn(p); console.log('NOT OK (advisory): the approval does not cover the live PR head and this artifact; exit 0.'); process.exit(0); }
console.log('OK: the approval covers the live PR head and this artifact.');
