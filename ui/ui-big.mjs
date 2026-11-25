#!/usr/bin/env node
// libexec/sdlc-check runs this to decide whether a PR is BIG UI work (see bigUiReason in references.mjs).
// stdin: {"ui": <ship.json ui>, "changes": [{"file", "status", "lines"}]}; stdout: {"big": "<why>" | null}.
import { readFileSync } from 'node:fs';
import { bigUiReason, uiConfigOf } from './references.mjs';

const { ui, changes } = JSON.parse(readFileSync(0, 'utf8'));
console.log(JSON.stringify({ big: bigUiReason(changes ?? [], uiConfigOf(ui ?? {})) ?? null }));
