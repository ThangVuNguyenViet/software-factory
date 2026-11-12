// Messages that are waiting for the agent while one of its tool calls runs.
//
// Two queues hold them:
// - Pi's own queue. A steer (`ao send --steer` with AO patch 0002, or Pi's
//   steering in its own UI) waits there until the running tool calls end. It
//   passes Pi's `input` event with streamingBehavior "steer" on the way in
//   (noteSteer); Pi hands it to the model after the next turn_end (endTurn).
//   Follow-ups are left alone: they are meant for after the run.
// - AO's queue. A plain `ao send`, or any message to a Pi session without 0002,
//   is an AO turn queued behind the running one. Only AO knows about it, so it
//   is read with one local `ao session get` call, at most once per second.

const TRANSCRIPT_ENTRIES = '40';
const TEXT_CAP = '4000';

/** Queued AO turns and their message text from `ao session get <id> --transcript N --json`. */
export function queuedAoMessages(payload) {
  const transcript = payload?.transcript;
  if (!transcript || !Array.isArray(transcript.turns)) return [];
  const queued = new Set(transcript.turns.filter((turn) => turn?.state === 'queued').map((turn) => turn.id));
  if (queued.size === 0) return [];
  const entries = Array.isArray(transcript.entries) ? transcript.entries : [];
  return [...queued].map((turnId) => {
    const entry = entries.find((item) => item?.turnId === turnId && item.kind === 'message' && item.role === 'user');
    return {
      id: turnId,
      from: entry?.senderDisplayName ?? entry?.senderSessionId ?? (entry?.origin === 'human' ? 'the owner' : undefined),
      text: typeof entry?.text === 'string' ? entry.text : undefined,
      at: entry?.createdAt,
    };
  });
}

export class Inbox {
  /**
   * @param exec `pi.exec`-shaped: (cmd, args, { timeout }) => { code, stdout }
   * @param sessionId AO session id; without one only Pi's queue is checked
   */
  constructor({ exec, sessionId, now = Date.now, minIntervalMs = 1000 }) {
    this.exec = exec;
    this.sessionId = sessionId;
    this.now = now;
    this.minIntervalMs = minIntervalMs;
    this.lastCheck = -Infinity;
    this.lastResult = [];
    this.inFlight = undefined;
    this.calls = 0;
    /** AO turns already shown to the model in this session. */
    this.announced = new Set();
    this.steer = false;
  }

  /** Pi queued a steer for the running turn. */
  noteSteer() {
    this.steer = true;
  }

  /** Turn boundary: Pi now hands queued steers to the model. */
  endTurn() {
    this.steer = false;
  }

  async #aoQueue() {
    if (!this.sessionId || !this.exec) return [];
    if (this.inFlight) return this.inFlight;
    if (this.now() - this.lastCheck < this.minIntervalMs) return this.lastResult;
    this.lastCheck = this.now();
    this.calls++;
    this.inFlight = (async () => {
      try {
        const result = await this.exec('ao', ['session', 'get', this.sessionId, '--transcript', TRANSCRIPT_ENTRIES, '--cap', TEXT_CAP, '--json'], { timeout: 5000 });
        if (result?.code !== 0) return this.lastResult;
        this.lastResult = queuedAoMessages(JSON.parse(result.stdout));
      } catch {
        // AO unreachable: keep the last answer; the command just runs on.
      }
      return this.lastResult;
    })();
    try {
      return await this.inFlight;
    } finally {
      this.inFlight = undefined;
    }
  }

  /**
   * What is waiting that the model has not been told about yet.
   * @returns {Promise<{ steer: boolean, ao: Array<{id, from?, text?, at?}> } | undefined>}
   */
  async check() {
    const steer = this.steer;
    const ao = (await this.#aoQueue()).filter((message) => !this.announced.has(message.id));
    if (!steer && ao.length === 0) return undefined;
    return { steer, ao };
  }

  /** The model has seen these: do not interrupt again for them. */
  markAnnounced(waiting) {
    for (const message of waiting?.ao ?? []) this.announced.add(message.id);
  }
}

/** The text the model reads about waiting messages. */
export function describeWaiting(waiting) {
  const lines = [];
  if (waiting.steer) {
    lines.push('A message for you is queued in Pi. Pi hands it to you as soon as this tool call ends: finish this step now (end any codemode script) and read it.');
  }
  for (const message of waiting.ao) {
    const from = message.from ? ` from ${message.from}` : '';
    const at = message.at ? ` (sent ${message.at})` : '';
    lines.push(message.text
      ? `Message${from}${at}, queued in AO:\n${message.text}`
      : `A message${from}${at} is queued in AO; it arrives when your current turn ends.`);
  }
  if (waiting.ao.length > 0) {
    lines.push('Act on the AO message now. AO also delivers it as a new prompt when this turn ends; do not redo work you already did for it.');
  }
  return lines.join('\n\n');
}
