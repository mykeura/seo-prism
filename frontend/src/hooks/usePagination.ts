// SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-SEO-Prism-Commercial
// SPDX-FileCopyrightText: 2026 Miguel Euraque (mykeura)

import { useEffect, useRef, useState } from 'react'

/**
 * `resetKey` restores `visible` to `initial` whenever it changes — e.g.
 * when the caller switches tab or a fresh result set arrives.
 */
export function usePagination(initial = 5, step = 10, resetKey?: unknown) {
  const [visible, setVisible] = useState(initial)
  const prevKey = useRef(resetKey)

  useEffect(() => {
    if (prevKey.current !== resetKey) {
      prevKey.current = resetKey
      setVisible(initial)
    }
  }, [resetKey, initial])

  const loadMore = () => setVisible(prev => prev + step)
  const reset = () => setVisible(initial)
  const hasMore = (total: number) => total > visible

  return { visible, hasMore, loadMore, reset }
}
