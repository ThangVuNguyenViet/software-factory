import {Inline, Stack, Text} from '@githubnext/projections-sdk/kit/react'

/** Fields the pictures use, kept out of the card's field list. */
export const isPicture = (key: string) => key.startsWith('picture-')

const image = (src: unknown, alt: string) =>
  typeof src === 'string' && src.startsWith('data:image/') ? (
    <img src={src} alt={alt} style={{display: 'block', width: '100%', height: 'auto'}} />
  ) : null

/** A screen's desktop picture, or Before and After side by side when it changed. */
export function Picture(props: {label: string; before?: unknown; after?: unknown}) {
  const {label, before, after} = props
  if (before !== undefined && after !== undefined && before !== after) {
    return (
      <Inline>
        <Stack>
          <Text variant="meta">Before</Text>
          {image(before, `${label} before`)}
        </Stack>
        <Stack>
          <Text variant="meta">After</Text>
          {image(after, `${label} after`)}
        </Stack>
      </Inline>
    )
  }
  return image(after ?? before, label)
}
