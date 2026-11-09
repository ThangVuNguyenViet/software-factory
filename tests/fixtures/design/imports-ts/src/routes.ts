import { readFileSync } from 'node:fs'

export const route = () => readFileSync
export const later = () => import('./lazy.js')
