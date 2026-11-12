#!/usr/bin/env node
// node references-check.mjs <references.json> [minimum]: the worker gate's check of one file, as JSON
// {"complete": <complete references>, "problems": [...]}. procedures/ui-research runs it, so the procedure cannot write a file the gate refuses.
import { MIN_REFERENCES, readReferences } from './references.mjs';

const [file, minimum] = process.argv.slice(2);
const { references, problems } = readReferences(file, Number(minimum) || MIN_REFERENCES);
console.log(JSON.stringify({ complete: references.length, problems }));
