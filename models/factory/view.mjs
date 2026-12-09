// Reader's words for the factory core's chart (models/factory/Factory.tla).
export const title = 'A task in the simple factory (ADR 0046)';

const NAMES = {
  design: 'Design session',
  'waiting-spec': 'Waiting: Approve spec',
  build: 'Building',
  checks: 'CI running',
  'waiting-merge': 'Waiting: Merge',
  done: 'Merged',
  stopped: 'Stopped for the owner',
};

export const state = (v) => {
  const base = NAMES[v.st] || v.st;
  if ((v.st === 'design' || v.st === 'build') && v.live === 0) return `${base}, worker lost`;
  return base;
};

export const group = (v) =>
  v.st === 'done' ? 'done' : v.st === 'stopped' ? 'stopped' : v.st.startsWith('waiting') ? 'owner' : 'work';

export const colors = { done: 'teal', stopped: 'orange', owner: 'purple', work: 'blue' };

const STEPS = {
  DesignDone: 'the design worker is done',
  BuildDone: 'the build worker pushes the PR',
  ApproveSpec: 'you approve the spec',
  ApproveMerge: 'you press Merge',
  SendBack: 'you send it back',
  CIGreen: 'CI passes',
  CIRedRework: 'CI fails',
  CIRedStop: 'CI fails [at the rework cap]',
  HeadMoves: 'someone pushes to the PR',
  Merge: 'you press Merge and the head is green',
  MergedByHand: 'the PR is merged by hand',
  WorkerLost: 'the worker is lost',
  LeaseExpired: 'its lease expires: a new worker on the same branch',
  OwnerSends: 'your answer is saved',
  Ignore: 'an answer for another state is dropped',
  Rest: null,
};

export const step = (action) => {
  const name = String(action).replace(/\(.*$/, '');
  return name in STEPS ? STEPS[name] : name;
};

export const short = {
  'the design worker is done': 'design done',
  'the build worker pushes the PR': 'PR pushed',
  'you approve the spec': 'Approve spec',
  'you send it back': 'Send back',
  'CI passes': 'CI green',
  'CI fails': 'CI red',
  'CI fails [at the rework cap]': 'red at cap',
  'someone pushes to the PR': 'new head',
  'you press Merge and the head is green': 'Merge',
  'the PR is merged by hand': 'hand merge',
  'the worker is lost': 'lost',
  'its lease expires: a new worker on the same branch': 'restart',
};
