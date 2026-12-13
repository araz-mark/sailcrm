import { StatusTag } from '@/components/ui/StatusTag'
import { useStageLookup } from '@/features/stages/hooks'

/**
 * A stage slug rendered as a tag, labelled from the pipeline itself.
 *
 * Built-in stages keep the colour `StatusTag` gives them; a stage staff added
 * shows its stored name instead of the raw slug.
 */
export function StageTag({ slug }: { slug: string }) {
  const { label } = useStageLookup()

  return <StatusTag status={slug} label={label(slug)} />
}
