import { useState } from 'react'

import { Button } from '@/components/ui/button'
import type { SearchTerm } from '@/lib/api'
import { numbers } from '@/lib/format'

const SHOWN = 10

/** The YouTube searches that brought viewers to a video, with the views each brought. */
export function SearchTerms({ terms }: { terms: SearchTerm[] }) {
  const [all, setAll] = useState(false)
  return (
    <div className="flex flex-col gap-2">
      <ol className="gap-x-8 text-sm tabular-nums sm:columns-2">
        {(all ? terms : terms.slice(0, SHOWN)).map((term) => (
          <li key={term.term} className="flex break-inside-avoid items-baseline gap-3 border-b py-1.5">
            <span className="min-w-0 flex-1 truncate" title={term.term}>
              {term.term}
            </span>
            <span>{numbers.format(term.views)}</span>
          </li>
        ))}
      </ol>
      {terms.length > SHOWN && (
        <Button variant="outline" size="sm" className="self-start" onClick={() => setAll((current) => !current)}>
          {all ? `Show top ${SHOWN}` : `Show all ${terms.length}`}
        </Button>
      )}
    </div>
  )
}
