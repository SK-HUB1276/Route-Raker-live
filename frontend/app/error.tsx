'use client'

import { ErrorState } from '@/components/dashboard-states'

export default function Error({ reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return <ErrorState onRetry={reset} />
}
