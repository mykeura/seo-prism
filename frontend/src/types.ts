// SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-SEO-Prism-Commercial
// SPDX-FileCopyrightText: 2026 Miguel Euraque (mykeura)

export interface Issue {
  id: number
  issue_type: string
  url: string
  source_page?: string
  description?: string
  severity: string
}

export interface SEOGrade {
  score: number
  grade: string
  breakdown: {
    high: number
    medium: number
    low: number
    total: number
  }
}

export interface CrawlStatus {
  complete: boolean
  stopped_reason: 'rate_limited' | null
  rate_limited_hosts: string[]
  unvisited_urls: number
}

export interface ScanResults {
  scan: {
    id: number
    url: string
    timestamp: string
    total_pages: number
    total_issues: number
    crawl_status?: CrawlStatus | null
  }
  issues: Issue[]
  pages: any[]
  seo_grade?: SEOGrade
}

export type SeverityVariant = 'destructive' | 'warning' | 'secondary' | 'outline' | 'default' | 'success'
