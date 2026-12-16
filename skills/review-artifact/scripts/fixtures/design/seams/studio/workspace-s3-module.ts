import type { Shape } from './seams.js'
import { client } from './cloud.js'

export const settingsSchema = { parse: (value: unknown) => value }
export const workspaceSource = () => client()
export type Unused = Shape
