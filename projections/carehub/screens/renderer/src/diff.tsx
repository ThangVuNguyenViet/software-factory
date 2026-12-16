import {useMemo} from 'react'
import {diffModel, fieldLine, formatValue, isChanged} from '@githubnext/projections-sdk/kit'
import {CardGrid, ContentView, EmptyDomain, EntityCard, Field, Fields, Group, Identifier, RelationshipItem, RelationshipList, ValueChange} from '@githubnext/projections-sdk/kit/react'
import type {DiffRelationship} from '@githubnext/projections-sdk/kit'
import type {RendererProps} from '@githubnext/projections-sdk/kit/react'
import type {SubjectIconName} from '@githubnext/projections-sdk/renderer'
import {Picture, isPicture} from './picture.js'

/**
 * The subject icon for each kind, so the eye lands on what kind of thing changed before reading the text: one of the
 * SDK's subjects (`subjectIconNames`: `route`, `command`, `package`, `table`, `schema`, `event`, `job`, `host` for a
 * service, and the rest), named for what your kinds are, such as `{endpoint: 'route', table: 'table'}`. Icons go in two
 * places only: before a group's title (`Group` `icon`, as here, where a group holds one kind) or before a card's kind
 * word (`EntityCard` `kind` and `icon`, when a group's cards are of several kinds). Never in rows, values, chips or
 * statuses, and never in place of the word. Leave a kind out when no subject fits.
 */
export const kindIcons: Record<string, SubjectIconName> = {screen: 'route'}

/**
 * Diff mode, the view a comparison opens in: one static picture of the union
 * of both revisions, with every change marked where it is. Build this first;
 * `view.tsx` adds side by side and animated from the same cards.
 *
 * - `diffModel(model)` gives every entity of either revision once (`entity`
 *   is After's version, or Before's for a removed one; `fields` lists what
 *   changed) and every relationship (one rewired between other entities is two
 *   parts: its old one removed, its new one added).
 * - `fieldLine(key, before, after)` writes a changed field for `ValueChange`:
 *   each side as extracted and, for a list, the members it gained and lost,
 *   which it draws by name rather than as the two lists whole.
 * - `EntityCard` and `RelationshipItem` with `mark={change}` fill and edge
 *   the item in its change's hue (the kit's `changeMark`), strike a removed
 *   one's name through, and say the change in words too (the card's footer,
 *   `changeText` for assistive technology), never by color alone, in space
 *   that is always reserved.
 * - Marks follow `props.emphasis(row)`, so the host's highlighting off draws
 *   the union plain.
 * - The host's summary bar counts each kind and its changes along the bottom
 *   (see `nouns` and `facts` in view.tsx's `options`), so the view draws no summary line.
 */
export function DiffView(props: RendererProps) {
  const {model, selectedId, onSelect} = props
  const diff = useMemo(() => diffModel(model), [model])

  const groups = useMemo(() => {
    const byKind = new Map<string, typeof diff.entities>()
    for (const item of diff.entities) byKind.set(item.entity.kind, [...(byKind.get(item.entity.kind) ?? []), item])
    return [...byKind].sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))
  }, [diff])
  // Each card lists its outgoing relationships, from either revision.
  const outgoing = useMemo(() => {
    const links = new Map<string, DiffRelationship[]>()
    for (const part of diff.relationships) links.set(part.from, [...(links.get(part.from) ?? []), part])
    return links
  }, [diff])

  if (!diff.entities.length) return <EmptyDomain>Neither revision has entities.</EmptyDomain>
  return (
    <ContentView>
      {groups.map(([kind, items]) => (
        <Group key={kind} title={kind} titleFont="code" icon={kindIcons[kind]}>
          <CardGrid>
            {items.map(item => {
              const emphasis = isChanged(item.row) ? props.emphasis(item.row) : 0
              // The entity's own label, apart from its `data` fields, which may have a field named `label` too.
              const label = item.fields.find(field => field.source === 'entity' && field.key === 'label')
              const changed = new Map(item.fields.filter(field => field.source === 'data').map(field => [field.key, field]))
              // The drawn version's fields, and any field only the other version had.
              const keys = [...new Set([...Object.keys(item.entity.data ?? {}), ...changed.keys()])].filter(key => !isPicture(key)).sort()
              const picture = changed.get('picture-desktop')
              const links = outgoing.get(item.id) ?? []
              return (
                <EntityCard
                  key={item.id}
                  id={item.id}
                  label={
                    label ? (
                      <ValueChange layout="inline" before={formatValue(label.before)} after={formatValue(label.after)} />
                    ) : (
                      item.entity.label
                    )
                  }
                  identifier={item.entity.id}
                  selected={selectedId === item.id}
                  onSelect={onSelect}
                  change={item.row}
                  emphasis={emphasis}
                  mark={item.change}
                >
                  <Picture
                    label={item.entity.label}
                    {...(picture ? {before: picture.before, after: picture.after} : {after: item.entity.data?.['picture-desktop']})}
                  />
                  {links.length > 0 && (
                    <RelationshipList>
                      {links.map(part => (
                        <RelationshipItem
                          key={part.key}
                          id={part.id}
                          selected={selectedId === part.id}
                          onSelect={onSelect}
                          mark={part.change}
                          emphasis={isChanged(part.row) ? props.emphasis(part.row) : 0}
                          {...(part.change !== 'unchanged' ? {changeText: part.change} : {})}
                        >
                          <Identifier>{part.relationship.kind}</Identifier> → {diff.entity(part.to)?.entity.label ?? part.to}
                          {Array.isArray(part.relationship.data?.via) ? ` (${(part.relationship.data.via as string[]).join(', ')})` : ''}
                        </RelationshipItem>
                      ))}
                    </RelationshipList>
                  )}
                  {keys.length > 0 && (
                    <Fields>
                      {keys.map(key => {
                        const field = changed.get(key)
                        const line = field && fieldLine(key, field.before, field.after)
                        return (
                          <Field key={key} name={key}>
                            {line ? (
                              <ValueChange variant="text" before={line.before} after={line.after} members={line.members} />
                            ) : (
                              formatValue(item.entity.data?.[key])
                            )}
                          </Field>
                        )
                      })}
                    </Fields>
                  )}
                </EntityCard>
              )
            })}
          </CardGrid>
        </Group>
      ))}
    </ContentView>
  )
}
