import {useLayoutEffect, useMemo, useRef, useState} from 'react'
import {changeMark, diffModel, isChanged, token} from '@githubnext/projections-sdk/kit'
import {EmptyDomain, Text} from '@githubnext/projections-sdk/kit/react'
import type {DiffEntity, DiffRelationship} from '@githubnext/projections-sdk/kit'
import type {RendererProps} from '@githubnext/projections-sdk/kit/react'
import type {SubjectIconName} from '@githubnext/projections-sdk/renderer'
import {Picture} from './picture.js'

export const kindIcons: Record<string, SubjectIconName> = {screen: 'route'}

const COLUMNS = ['Comes from', 'Changed', 'Goes to'] as const

/**
 * Diff mode: the screen flow around what changed. The changed screens stand in the middle column, the screens that
 * open them on the left and the screens they open on the right, joined by arrows labelled with what a person presses,
 * so A -> B -> C reads left to right with B marked. A changed screen shows its Before and After pictures; the others
 * show their picture as it is. The comparison's Changes scope already holds only the changes and their neighbours.
 */
export function DiffView(props: RendererProps) {
  const {model, selectedId, onSelect} = props
  const diff = useMemo(() => diffModel(model), [model])

  const layout = useMemo(() => {
    const changedIds = new Set(diff.entities.filter(item => isChanged(item.row)).map(item => item.id))
    // A changed link between two unchanged screens counts as a change at its source.
    for (const part of diff.relationships) if (part.change !== 'unchanged' && !changedIds.size) changedIds.add(part.from)
    const up = new Set<string>()
    const down = new Set<string>()
    for (const part of diff.relationships) {
      if (changedIds.has(part.from) && !changedIds.has(part.to)) down.add(part.to)
      if (changedIds.has(part.to) && !changedIds.has(part.from)) up.add(part.from)
      if (part.change !== 'unchanged' && !changedIds.has(part.from) && !changedIds.has(part.to)) {
        up.add(part.from)
        down.add(part.to)
      }
    }
    for (const id of down) up.delete(id)
    const column = (id: string) => (changedIds.has(id) ? 1 : up.has(id) ? 0 : 2)
    const columns: DiffEntity[][] = [[], [], []]
    for (const item of diff.entities) columns[column(item.id)]!.push(item)
    const drawn = new Set(diff.entities.map(item => item.id))
    const edges = diff.relationships.filter(
      part => drawn.has(part.from) && drawn.has(part.to) && (changedIds.has(part.from) || changedIds.has(part.to) || part.change !== 'unchanged'),
    )
    // What each neighbour card says about its link: what a person presses there.
    const via = new Map<string, string[]>()
    const words = (part: DiffRelationship) =>
      Array.isArray(part.relationship.data?.via) ? (part.relationship.data.via as string[]).filter(Boolean).join(', ') : ''
    const labelOf = (id: string) => diff.entity(id)?.entity.label ?? id
    const note = (id: string, text: string) => via.set(id, [...(via.get(id) ?? []), text])
    const change = (part: DiffRelationship) => (part.change === 'unchanged' ? '' : ` (${part.change === 'added' ? 'new' : part.change})`)
    for (const part of edges) {
      const press = words(part) ? `“${words(part)}”` : ''
      if (!changedIds.has(part.from)) note(part.from, `To ${labelOf(part.to)}: ${press}${change(part)}`)
      if (!changedIds.has(part.to)) note(part.to, `From ${labelOf(part.from)}: ${press}${change(part)}`)
    }
    return {columns, edges, column, via}
  }, [diff])

  const frame = useRef<HTMLDivElement>(null)
  const [boxes, setBoxes] = useState<Map<string, DOMRect>>(new Map())
  const [origin, setOrigin] = useState<DOMRect | null>(null)
  useLayoutEffect(() => {
    const root = frame.current
    if (!root) return
    const measure = () => {
      const next = new Map<string, DOMRect>()
      for (const node of root.querySelectorAll<HTMLElement>('[data-node]')) next.set(node.dataset.node!, node.getBoundingClientRect())
      setOrigin(root.getBoundingClientRect())
      setBoxes(next)
    }
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(root)
    for (const image of root.querySelectorAll('img')) if (!image.complete) image.addEventListener('load', measure, {once: true})
    return () => observer.disconnect()
  }, [layout])

  if (!diff.entities.length) return <EmptyDomain>Neither revision has screens.</EmptyDomain>

  const edgePath = (part: DiffRelationship) => {
    const a = boxes.get(part.from)
    const b = boxes.get(part.to)
    if (!a || !b || !origin) return null
    const ca = layout.column(part.from)
    const cb = layout.column(part.to)
    const port = (box: DOMRect, id: string, end: 'from' | 'to') => {
      const mine = layout.edges.filter(other => other[end] === id && layout.column(other[end === 'from' ? 'to' : 'from']) === layout.column(end === 'from' ? part.to : part.from))
      const index = mine.indexOf(part)
      if (box.height < 120 || mine.length < 2) return box.top - origin.top + Math.min(box.height / 2, 40)
      return box.top - origin.top + 40 + ((box.height - 80) * index) / (mine.length - 1)
    }
    const y1 = port(a, part.from, 'from')
    const y2 = port(b, part.to, 'to')
    if (ca === cb) {
      // Same column: loop out on its right.
      const x = a.right - origin.left
      const bend = x + 40
      return {d: `M ${x} ${y1} C ${bend} ${y1}, ${bend} ${y2}, ${b.right - origin.left} ${y2}`, lx: bend, ly: (y1 + y2) / 2}
    }
    const forward = ca < cb
    const x1 = (forward ? a.right : a.left) - origin.left
    const x2 = (forward ? b.left : b.right) - origin.left
    const mid = (x1 + x2) / 2
    return {d: `M ${x1} ${y1} C ${mid} ${y1}, ${mid} ${y2}, ${x2} ${y2}`, lx: mid, ly: (y1 + y2) / 2}
  }

  const stroke = (part: DiffRelationship) =>
    part.change === 'added' ? token.color('added-border') : part.change === 'removed' ? token.color('removed-border') : token.color('border-emphasis')

  return (
    <div ref={frame} style={{position: 'relative', padding: token.space(4)}}>
      <div style={{display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) minmax(0, 1.7fr) minmax(0, 1fr)', columnGap: 'calc(' + token.space(8) + ' * 3)', alignItems: 'start'}}>
        {layout.columns.map((items, index) => (
          <div key={COLUMNS[index]} style={{display: 'flex', flexDirection: 'column', gap: token.space(5)}}>
            <Text variant="meta">{items.length ? COLUMNS[index] : ''}</Text>
            {items.map(item => {
              const changed = isChanged(item.row)
              const picture = item.fields.find(field => field.key === 'picture-desktop')
              return (
                <div
                  key={item.id}
                  data-node={item.id}
                  data-entity-id={item.id}
                  className="pk-region"
                  {...changeMark(item.change)}
                  onClick={() => onSelect?.(item.id)}
                  style={{
                    cursor: 'pointer',
                    borderRadius: token.radius('md'),
                    border: `${selectedId === item.id ? 2 : 1}px solid ${changed ? token.color('modified-border') : token.color('border')}`,
                    background: token.color('surface-raised'),
                    padding: token.space(2),
                    display: 'flex',
                    flexDirection: 'column',
                    gap: token.space(1),
                  }}
                >
                  <div style={{display: 'flex', justifyContent: 'space-between', gap: token.space(2)}}>
                    <Text>
                      <strong>{item.entity.label}</strong>
                    </Text>
                    {changed && <Text variant="meta">{item.change}</Text>}
                  </div>
                  {typeof item.entity.data?.route === 'string' && <Text variant="meta">{item.entity.data.route}</Text>}
                  {!changed && layout.via.has(item.id) && (
                    <>
                      {layout.via.get(item.id)!.map(text => (
                        <Text key={text} variant="meta">
                          {text.endsWith('(new)') || text.endsWith('(removed)') ? <strong>{text}</strong> : text}
                        </Text>
                      ))}
                    </>
                  )}
                  <Picture
                    label={item.entity.label}
                    {...(picture ? {before: picture.before, after: picture.after} : {after: item.entity.data?.['picture-desktop']})}
                  />
                </div>
              )
            })}
          </div>
        ))}
      </div>
      <svg style={{position: 'absolute', inset: 0, width: '100%', height: '100%', pointerEvents: 'none', overflow: 'visible'}}>
        <defs>
          {['border-emphasis', 'added-border', 'removed-border'].map(name => (
            <marker key={name} id={`head-${name}`} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
              <path d="M 0 0 L 10 5 L 0 10 z" fill={token.color(name as 'border-emphasis')} />
            </marker>
          ))}
        </defs>
        {layout.edges.map(part => {
          const path = edgePath(part)
          if (!path) return null
          const head = part.change === 'added' ? 'added-border' : part.change === 'removed' ? 'removed-border' : 'border-emphasis'
          return (
            <g key={part.key} data-entity-id={part.id} {...changeMark(part.change)}>
              <path
                d={path.d}
                fill="none"
                stroke={stroke(part)}
                strokeWidth={part.change === 'unchanged' ? 1.5 : 2.5}
                strokeDasharray={part.change === 'removed' ? '6 4' : undefined}
                markerEnd={`url(#head-${head})`}
              />
            </g>
          )
        })}
      </svg>
    </div>
  )
}
